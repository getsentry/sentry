import logging
from dataclasses import dataclass
from datetime import timedelta

from django.db import router, transaction

from sentry.incidents.models.alert_rule import AlertRuleDetectionType
from sentry.incidents.utils.constants import INCIDENTS_SNUBA_SUBSCRIPTION_TYPE
from sentry.incidents.utils.subscription_limits import is_metric_subscription_allowed
from sentry.incidents.utils.types import DATA_SOURCE_SNUBA_QUERY_SUBSCRIPTION
from sentry.models.project import Project
from sentry.seer.anomaly_detection.store_data_workflow_engine import send_new_detector_data
from sentry.seer.anomaly_detection.types import (
    AnomalyDetectionSeasonality,
    AnomalyDetectionSensitivity,
    AnomalyDetectionThresholdType,
)
from sentry.snuba.dataset import Dataset
from sentry.snuba.models import SnubaQuery, SnubaQueryEventType
from sentry.snuba.subscriptions import create_snuba_query, create_snuba_subscription
from sentry.utils import metrics
from sentry.viewer_context import Actor, ActorType, ViewerContext, viewer_context_scope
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


@dataclass(frozen=True)
class AgentMonitor:
    query: str
    aggregate: str
    name: str
    description: str

    @property
    def key(self) -> tuple[str, str]:
        return (self.query, self.aggregate)


DEFAULT_AGENT_MONITORS: tuple[AgentMonitor, ...] = (
    AgentMonitor(
        query="gen_ai.operation.type:ai_client",
        aggregate="sum(gen_ai.cost.total_tokens)",
        name="High AI Cost (Default)",
        description="Automatically monitors for anomalous spikes in AI cost",
    ),
    AgentMonitor(
        query="gen_ai.operation.type:tool",
        aggregate="failure_rate()",
        name="High Tool Call Failure Rate (Default)",
        description="Automatically monitors for anomalous spikes in failed tool calls",
    ),
    AgentMonitor(
        query="gen_ai.operation.type:ai_client",
        aggregate="failure_rate()",
        name="High AI Call Failure Rate (Default)",
        description="Automatically monitors for anomalous spikes in failed AI calls",
    ),
)
_WINDOW = timedelta(minutes=15)

# Project option set when a project sends its first agent span and removed once its monitors are
# created. The value is the time it was set, in epoch seconds.
PENDING_AGENT_MONITORS_OPTION = "sentry:default_agent_monitors_pending"
# Seer only ignores the empty history before a project's first data if at least 7 days of history
# follow it. Any earlier, and normal traffic is flagged as anomalous. The extra day is a margin.
AGENT_MONITORS_DELAY = timedelta(days=8)


def _span_monitor_queries(project: Project) -> set[tuple[str, str]]:
    """The (query, aggregate) of every metric monitor the project already has."""
    return set(
        SnubaQuery.objects.filter(subscriptions__project=project).values_list("query", "aggregate")
    )


def _create_span_anomaly_monitor(project: Project, monitor: AgentMonitor) -> None:
    with transaction.atomic(router.db_for_write(Detector)):
        condition_group = DataConditionGroup.objects.create(organization_id=project.organization_id)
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
            name=monitor.name,
            description=monitor.description,
            workflow_condition_group=condition_group,
            type=DetectorType.METRIC_ISSUE,
            config={"detection_type": AlertRuleDetectionType.DYNAMIC.value},
        )
        snuba_query = create_snuba_query(
            query_type=SnubaQuery.Type.PERFORMANCE,
            dataset=Dataset.EventsAnalyticsPlatform,
            query=monitor.query,
            aggregate=monitor.aggregate,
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
        with viewer_context_scope(
            ViewerContext(
                actor=Actor(type=ActorType.SYSTEM),
                organization_id=project.organization_id,
                project_id=project.id,
            )
        ):
            send_new_detector_data(detector)


def ensure_default_agent_detectors(project: Project) -> None:
    """
    Create the project's missing agent monitors. If one fails, the others are still
    created and an error is raised, so a retry creates only what's missing.
    """
    organization = project.organization
    # Span monitors need `organizations:visibility-explore-view`, which only am1-am3 plans have.
    if not is_metric_subscription_allowed(Dataset.EventsAnalyticsPlatform.value, organization):
        metrics.incr(
            "ai_monitoring.default_agent_monitors.skip", tags={"reason": "spans_not_allowed"}
        )
        return

    existing = _span_monitor_queries(project)
    missing = [monitor for monitor in DEFAULT_AGENT_MONITORS if monitor.key not in existing]

    failed = False
    for monitor in missing:
        try:
            _create_span_anomaly_monitor(project, monitor)
            metrics.incr("ai_monitoring.default_agent_monitors.monitor", tags={"result": "created"})
        except Exception:
            metrics.incr("ai_monitoring.default_agent_monitors.monitor", tags={"result": "failed"})
            logger.exception(
                "ai_monitoring.default_agent_monitors.failed",
                extra={"project_id": project.id, "monitor": monitor.name},
            )
            failed = True

    if failed:
        raise Exception("Failed to create some default agent monitors")
