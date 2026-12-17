from __future__ import annotations

import contextlib
import logging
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
    QuerySubscriptionDataSourceHandler,
    SnubaQuery,
    SnubaQueryEventType,
)
from sentry.snuba.subscriptions import create_snuba_query, create_snuba_subscription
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


# Each monitor as (query, aggregate, name, description).
DEFAULT_AGENT_MONITORS: tuple[tuple[str, str, str, str], ...] = (
    (
        "gen_ai.operation.type:ai_client",
        "sum(gen_ai.cost.total_tokens)",
        "High AI Cost (Default)",
        "Automatically monitors for anomalous spikes in AI cost",
    ),
    (
        "gen_ai.operation.type:tool",
        "failure_rate()",
        "High Tool Call Failure Rate (Default)",
        "Automatically monitors for anomalous spikes in failed tool calls",
    ),
    (
        "gen_ai.operation.type:ai_client",
        "failure_rate()",
        "High AI Call Failure Rate (Default)",
        "Automatically monitors for anomalous spikes in failed AI calls",
    ),
)
_WINDOW = timedelta(minutes=15)


def _span_monitor_queries(project: Project) -> set[tuple[str, str]]:
    """The (query, aggregate) of every span monitor the project already has."""
    monitors = Detector.objects.filter(project=project, type=DetectorType.METRIC_ISSUE)
    subscription_ids = DataSource.objects.filter(
        type=DATA_SOURCE_SNUBA_QUERY_SUBSCRIPTION, detectors__in=monitors
    ).values_list("source_id", flat=True)
    return set(
        SnubaQuery.objects.filter(
            subscriptions__id__in=[int(id) for id in subscription_ids],
            dataset=Dataset.EventsAnalyticsPlatform.value,
        ).values_list("query", "aggregate")
    )


def _create_span_anomaly_monitor(
    project: Project,
    query: str,
    aggregate: str,
    name: str,
    description: str,
    owner_team_id: int | None,
) -> Detector:
    """Create a metric monitor that watches a span query with anomaly detection."""
    with transaction.atomic(router.db_for_write(Detector)):
        condition_group = DataConditionGroup.objects.create(
            logic_type=DataConditionGroup.Type.ANY,
            organization_id=project.organization_id,
        )
        DataCondition.objects.create(
            comparison={
                "sensitivity": AnomalyDetectionSensitivity.MEDIUM,
                "seasonality": AnomalyDetectionSeasonality.AUTO,
                "threshold_type": AnomalyDetectionThresholdType.ABOVE,
            },
            condition_result=DetectorPriorityLevel.HIGH,
            type=Condition.ANOMALY_DETECTION,
            condition_group=condition_group,
        )
        detector = Detector.objects.create(
            project=project,
            name=name,
            description=description,
            workflow_condition_group=condition_group,
            type=DetectorType.METRIC_ISSUE,
            config={"detection_type": AlertRuleDetectionType.DYNAMIC.value},
            owner_team_id=owner_team_id,
        )
        snuba_query = create_snuba_query(
            query_type=SnubaQuery.Type.PERFORMANCE,
            dataset=Dataset.EventsAnalyticsPlatform,
            query=query,
            aggregate=aggregate,
            time_window=_WINDOW,
            # Anomaly detection evaluates one point per window.
            resolution=_WINDOW,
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
    if not is_metric_subscription_allowed(
        Dataset.EventsAnalyticsPlatform.value, organization
    ) or not features.has("organizations:anomaly-detection-alerts", organization):
        return []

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
        existing = _span_monitor_queries(project)
        missing = [monitor for monitor in DEFAULT_AGENT_MONITORS if monitor[:2] not in existing]
        if not missing:
            return []
        subscriptions = QuerySubscriptionDataSourceHandler.get_current_instance_count(organization)
        if not can_enable_metric_detectors(
            get_metric_detector_quota(organization), len(missing)
        ) or subscriptions + len(missing) > get_max_metric_alert_subscriptions(organization):
            return []

        for query, aggregate, name, description in missing:
            try:
                created.append(
                    _create_span_anomaly_monitor(
                        project, query, aggregate, name, description, owner_team_id
                    )
                )
            except Exception:
                logger.exception(
                    "ai_monitoring.default_agent_monitors.failed",
                    extra={"project_id": project.id, "monitor": name},
                )
                failed.append(name)

    if failed:
        raise AgentMonitorCreationError(f"Failed to create agent monitors: {failed}")
    return created
