from __future__ import annotations

import contextlib
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta

import sentry_sdk
from django.db import router, transaction

from sentry import features
from sentry.incidents.metric_detector_quota import (
    can_enable_metric_detectors,
    get_metric_detector_quota,
)
from sentry.incidents.models.alert_rule import AlertRuleDetectionType
from sentry.incidents.utils.constants import INCIDENTS_SNUBA_SUBSCRIPTION_TYPE
from sentry.incidents.utils.subscription_limits import is_metric_subscription_allowed
from sentry.incidents.utils.types import DATA_SOURCE_SNUBA_QUERY_SUBSCRIPTION
from sentry.locks import locks
from sentry.models.project import Project
from sentry.seer.anomaly_detection.store_data_workflow_engine import send_new_detector_data
from sentry.seer.anomaly_detection.types import (
    AnomalyDetectionSeasonality,
    AnomalyDetectionSensitivity,
    AnomalyDetectionThresholdType,
)
from sentry.snuba.dataset import Dataset
from sentry.snuba.models import QuerySubscription, SnubaQuery, SnubaQueryEventType
from sentry.snuba.subscriptions import create_snuba_query, create_snuba_subscription
from sentry.utils.locking import UnableToAcquireLock
from sentry.viewer_context import (
    Actor,
    ActorType,
    ViewerContext,
    get_viewer_context,
    viewer_context_scope,
)
from sentry.workflow_engine.models import (
    DataCondition,
    DataConditionGroup,
    DataSource,
    DataSourceDetector,
    Detector,
)
from sentry.workflow_engine.models.data_condition import Condition
from sentry.workflow_engine.types import DetectorPriorityLevel, DetectorType

logger = logging.getLogger(__name__)


class AgentMonitorCreationError(Exception):
    pass


@dataclass(frozen=True)
class AgentMonitorConfig:
    """What an agent monitor measures and how it detects a problem."""

    name: str
    description: str
    query: str
    aggregate: str
    time_window: timedelta = timedelta(minutes=15)
    sensitivity: AnomalyDetectionSensitivity = AnomalyDetectionSensitivity.MEDIUM
    threshold_type: AnomalyDetectionThresholdType = AnomalyDetectionThresholdType.ABOVE


DEFAULT_AGENT_MONITORS: tuple[AgentMonitorConfig, ...] = (
    AgentMonitorConfig(
        name="High AI Cost (Default)",
        description="Automatically monitors for anomalous spikes in AI cost",
        query="gen_ai.operation.type:ai_client",
        aggregate="sum(gen_ai.cost.total_tokens)",
    ),
    AgentMonitorConfig(
        name="High Tool Call Failure Rate (Default)",
        description="Automatically monitors for anomalous spikes in failed tool calls",
        query="gen_ai.operation.type:tool",
        aggregate="failure_rate()",
    ),
    AgentMonitorConfig(
        name="High AI Call Failure Rate (Default)",
        description="Automatically monitors for anomalous spikes in failed AI calls",
        query="gen_ai.operation.type:ai_client",
        aggregate="failure_rate()",
    ),
)


def _existing_span_queries(project: Project) -> set[tuple[str, str]]:
    """The (query, aggregate) pairs of the project's span monitors."""
    detector_ids = Detector.objects.filter(
        project=project, type=DetectorType.METRIC_ISSUE
    ).values_list("id", flat=True)
    source_ids = DataSource.objects.filter(
        type=DATA_SOURCE_SNUBA_QUERY_SUBSCRIPTION, detectors__in=list(detector_ids)
    ).values_list("source_id", flat=True)
    return set(
        QuerySubscription.objects.filter(
            id__in=[int(source_id) for source_id in source_ids],
            project=project,
            snuba_query__dataset=Dataset.EventsAnalyticsPlatform.value,
        ).values_list("snuba_query__query", "snuba_query__aggregate")
    )


def _create_agent_detector(
    project: Project, monitor: AgentMonitorConfig, owner_team_id: int | None, enabled: bool
) -> Detector:
    with transaction.atomic(router.db_for_write(Detector)):
        condition_group = DataConditionGroup.objects.create(
            logic_type=DataConditionGroup.Type.ANY,
            organization_id=project.organization_id,
        )
        DataCondition.objects.create(
            comparison={
                "sensitivity": monitor.sensitivity,
                "seasonality": AnomalyDetectionSeasonality.AUTO,
                "threshold_type": monitor.threshold_type,
            },
            condition_result=DetectorPriorityLevel.HIGH,
            type=Condition.ANOMALY_DETECTION,
            condition_group=condition_group,
        )
        detector = Detector.objects.create(
            project=project,
            name=monitor.name,
            description=monitor.description,
            workflow_condition_group=condition_group,
            type=DetectorType.METRIC_ISSUE,
            config={"detection_type": AlertRuleDetectionType.DYNAMIC.value},
            owner_team_id=owner_team_id,
            enabled=enabled,
        )
        snuba_query = create_snuba_query(
            query_type=SnubaQuery.Type.PERFORMANCE,
            dataset=Dataset.EventsAnalyticsPlatform,
            query=monitor.query,
            aggregate=monitor.aggregate,
            time_window=monitor.time_window,
            # Anomaly detection evaluates one point per window.
            resolution=monitor.time_window,
            environment=None,
            event_types=[SnubaQueryEventType.EventType.TRACE_ITEM_SPAN],
        )
        query_subscription = create_snuba_subscription(
            project=project,
            subscription_type=INCIDENTS_SNUBA_SUBSCRIPTION_TYPE,
            snuba_query=snuba_query,
        )
        data_source = DataSource.objects.create(
            organization_id=project.organization_id,
            source_id=str(query_subscription.id),
            type=DATA_SOURCE_SNUBA_QUERY_SUBSCRIPTION,
        )
        DataSourceDetector.objects.create(data_source=data_source, detector=detector)

        # Seer needs the history before the detector can evaluate. If it fails, nothing is kept.
        send_new_detector_data(detector)
    return detector


def ensure_default_agent_detectors(
    project: Project, monitors: Sequence[AgentMonitorConfig] = DEFAULT_AGENT_MONITORS
) -> list[Detector]:
    """
    Create the project's agent monitors that don't exist yet.

    A monitor exists when the project already has a span monitor with the same
    query and aggregate, including one a user created. Monitors are created disabled
    when the org lacks anomaly detection or they would exceed its monitor limit.
    Returns the created detectors. A monitor that fails is reported to Sentry, the others
    are still created, and AgentMonitorCreationError is raised at the end so the caller
    can retry.
    """
    organization = project.organization
    log_extra = {"project_id": project.id, "organization_id": organization.id}
    if not is_metric_subscription_allowed(Dataset.EventsAnalyticsPlatform.value, organization):
        logger.info("ai_monitoring.default_agent_detectors.not_allowed", extra=log_extra)
        return []

    has_anomaly_detection = features.has("organizations:anomaly-detection-alerts", organization)
    quota = get_metric_detector_quota(organization)
    owner_team = project.teams.first()
    owner_team_id = owner_team.id if owner_team else None

    # Seer requests need a viewer context. Tasks started from ingestion have none.
    scope: contextlib.AbstractContextManager[None] = contextlib.nullcontext()
    if get_viewer_context() is None:
        scope = viewer_context_scope(
            ViewerContext(
                actor=Actor(type=ActorType.SYSTEM),
                organization_id=organization.id,
                project_id=project.id,
            )
        )

    lock = locks.get(
        f"ai-monitoring-default-agent-detectors:{project.id}",
        duration=180,
        name="ai_monitoring_default_agent_detectors",
    )
    try:
        acquired = lock.acquire()
    except UnableToAcquireLock:
        # Another run is creating this project's monitors and retries its own failures.
        logger.info("ai_monitoring.default_agent_detectors.locked", extra=log_extra)
        return []

    created: list[Detector] = []
    failed: list[str] = []
    with scope, acquired:
        existing = _existing_span_queries(project)
        for monitor in monitors:
            if (monitor.query, monitor.aggregate) in existing:
                continue
            enabled = has_anomaly_detection and can_enable_metric_detectors(
                quota, sum(d.enabled for d in created) + 1
            )
            try:
                detector = _create_agent_detector(project, monitor, owner_team_id, enabled)
            except Exception as e:
                logger.exception(
                    "ai_monitoring.default_agent_detector.failed",
                    extra={**log_extra, "monitor": monitor.name},
                )
                with sentry_sdk.new_scope() as sentry_scope:
                    sentry_scope.set_tag("monitor", monitor.name)
                    sentry_scope.set_tag("project_id", project.id)
                    sentry_scope.set_tag("organization_id", organization.id)
                    sentry_sdk.capture_exception(e)
                failed.append(monitor.name)
                continue
            created.append(detector)
            logger.info(
                "ai_monitoring.default_agent_detector.created",
                extra={**log_extra, "detector_id": detector.id, "enabled": enabled},
            )

    if failed:
        raise AgentMonitorCreationError(f"Failed to create agent monitors: {failed}")
    return created
