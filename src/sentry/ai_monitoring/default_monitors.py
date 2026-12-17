from __future__ import annotations

import contextlib
import logging
from dataclasses import dataclass
from datetime import timedelta

from django.db import router, transaction

from sentry import features
from sentry.incidents.metric_detector_quota import (
    can_enable_metric_detectors,
    get_metric_detector_quota,
)
from sentry.incidents.models.alert_rule import AlertRuleDetectionType
from sentry.incidents.utils.constants import INCIDENTS_SNUBA_SUBSCRIPTION_TYPE
from sentry.incidents.utils.subscription_limits import (
    get_max_metric_alert_subscriptions,
    is_metric_subscription_allowed,
)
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
from sentry.snuba.models import (
    QuerySubscription,
    QuerySubscriptionDataSourceHandler,
    SnubaQuery,
    SnubaQueryEventType,
)
from sentry.snuba.subscriptions import create_snuba_query, create_snuba_subscription
from sentry.utils import metrics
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


# Longer than the task's processing deadline, so a lock never expires during a run.
LOCK_DURATION_SECONDS = 300


class AgentMonitorCreationError(Exception):
    pass


@dataclass(frozen=True)
class AgentMonitorConfig:
    """What an agent monitor measures and how it detects a problem."""

    key: str  # Short identifier for metrics and logs.
    name: str
    description: str
    query: str
    aggregate: str
    time_window: timedelta = timedelta(minutes=15)
    sensitivity: AnomalyDetectionSensitivity = AnomalyDetectionSensitivity.MEDIUM
    threshold_type: AnomalyDetectionThresholdType = AnomalyDetectionThresholdType.ABOVE


DEFAULT_AGENT_MONITORS: tuple[AgentMonitorConfig, ...] = (
    AgentMonitorConfig(
        key="cost",
        name="High AI Cost (Default)",
        description="Automatically monitors for anomalous spikes in AI cost",
        query="gen_ai.operation.type:ai_client",
        aggregate="sum(gen_ai.cost.total_tokens)",
    ),
    AgentMonitorConfig(
        key="tool_failure_rate",
        name="High Tool Call Failure Rate (Default)",
        description="Automatically monitors for anomalous spikes in failed tool calls",
        query="gen_ai.operation.type:tool",
        aggregate="failure_rate()",
    ),
    AgentMonitorConfig(
        key="ai_call_failure_rate",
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
    project: Project, monitor: AgentMonitorConfig, owner_team_id: int | None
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


def _skip(reason: str, log_extra: dict[str, int]) -> list[Detector]:
    logger.info(
        "ai_monitoring.default_agent_monitors.skipped", extra={**log_extra, "reason": reason}
    )
    metrics.incr("ai_monitoring.default_agent_monitors.skipped", tags={"reason": reason})
    return []


def ensure_default_agent_detectors(project: Project) -> list[Detector]:
    """
    Create the project's agent monitors that don't exist yet, and return them.

    A monitor exists when the project already has a span monitor with the same query and
    aggregate, including one a user created. Nothing is created when the org can't run
    anomaly detection on spans, or when the missing monitors don't fit its monitor or
    subscription limits.

    Raises UnableToAcquireLock while another run holds the org's lock. If a monitor fails,
    the others are still created and AgentMonitorCreationError is raised at the end. In
    both cases a retry creates only what's missing.
    """
    organization = project.organization
    log_extra = {"project_id": project.id, "organization_id": organization.id}
    if not is_metric_subscription_allowed(Dataset.EventsAnalyticsPlatform.value, organization):
        return _skip("spans_not_allowed", log_extra)
    if not features.has("organizations:anomaly-detection-alerts", organization):
        return _skip("no_anomaly_detection", log_extra)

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

    # The limits are per org, so projects of one org are handled one at a time.
    lock = locks.get(
        f"ai-monitoring-default-agent-monitors:{organization.id}",
        duration=LOCK_DURATION_SECONDS,
        name="ai_monitoring_default_agent_monitors",
    )
    created: list[Detector] = []
    failed: list[str] = []
    with lock.acquire(), scope:
        existing = _existing_span_queries(project)
        missing = [m for m in DEFAULT_AGENT_MONITORS if (m.query, m.aggregate) not in existing]
        if not missing:
            return []
        if not can_enable_metric_detectors(get_metric_detector_quota(organization), len(missing)):
            return _skip("monitor_limit", log_extra)
        subscriptions = QuerySubscriptionDataSourceHandler.get_current_instance_count(organization)
        if subscriptions + len(missing) > get_max_metric_alert_subscriptions(organization):
            return _skip("subscription_limit", log_extra)

        for monitor in missing:
            try:
                detector = _create_agent_detector(project, monitor, owner_team_id)
            except Exception:
                logger.exception(
                    "ai_monitoring.default_agent_monitors.failed",
                    extra={**log_extra, "monitor": monitor.key},
                )
                metrics.incr(
                    "ai_monitoring.default_agent_monitors.failed", tags={"monitor": monitor.key}
                )
                failed.append(monitor.key)
                continue
            created.append(detector)
            logger.info(
                "ai_monitoring.default_agent_monitors.created",
                extra={**log_extra, "monitor": monitor.key, "detector_id": detector.id},
            )
            metrics.incr(
                "ai_monitoring.default_agent_monitors.created", tags={"monitor": monitor.key}
            )

    if failed:
        raise AgentMonitorCreationError(f"Failed to create agent monitors: {failed}")
    return created
