from __future__ import annotations

import logging
import math
from datetime import datetime, timedelta
from typing import TypeVar

from django.conf import settings
from sentry_redis_tools.retrying_cluster import RetryingRedisCluster

from sentry import options
from sentry.constants import ObjectStatus
from sentry.incidents.models.alert_rule import AlertRuleDetectionType
from sentry.incidents.utils.process_update_helpers import (
    get_comparison_aggregation_value,
    get_crash_rate_alert_metrics_aggregation_value_helper,
)
from sentry.incidents.utils.subscription_limits import is_metric_subscription_allowed
from sentry.incidents.utils.types import (
    DATA_SOURCE_SNUBA_QUERY_SUBSCRIPTION,
    AnomalyDetectionUpdate,
    ProcessedSubscriptionUpdate,
    QuerySubscriptionUpdate,
)
from sentry.ingest_health.counts import ERRORS_STORED, SPANS_HANDED_OFF, Source
from sentry.ingest_health.readiness import get_incomplete_minutes
from sentry.ingest_health.scoring import VERDICT_TTL
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.snuba.dataset import Dataset
from sentry.snuba.models import QuerySubscription, SnubaQuery, SnubaQueryEventType
from sentry.utils import metrics, redis
from sentry.utils.dates import to_datetime
from sentry.utils.memory import track_memory_usage
from sentry.workflow_engine.generated_schema_types import MetricIssueDetectorConfig
from sentry.workflow_engine.models import DataPacket, Detector
from sentry.workflow_engine.processors import DetectorEvaluation
from sentry.workflow_engine.processors.data_packet import process_data_packet
from sentry.workflow_engine.types import DetectorGroupKey, DetectorPriorityLevel

logger = logging.getLogger(__name__)
REDIS_TTL = int(timedelta(days=7).total_seconds())
# Stores a minimum threshold that represents a session count under which we don't evaluate crash
# rate alert, and the update is just dropped. If it is set to None, then no minimum threshold
# check is applied
# ToDo(ahmed): This is still experimental. If we decide that it makes sense to keep this
#  functionality, then maybe we should move this to constants
CRASH_RATE_ALERT_MINIMUM_THRESHOLD: int | None = None

T = TypeVar("T")

_SPAN_EVENT_TYPES = {
    SnubaQueryEventType.EventType.TRACE_ITEM_SPAN,
    SnubaQueryEventType.EventType.TRANSACTION,
}


class SubscriptionProcessor:
    """
    Class for processing subscription updates for workflow engine.
    Use the `process` classmethod as the entry point.
    """

    def __init__(
        self,
        subscription: QuerySubscription,
        detector: Detector,
    ) -> None:
        """
        Initialize with pre-validated subscription and detector.
        Use the `process` classmethod rather than calling this directly.
        """
        self.subscription = subscription
        self.detector = detector
        self.last_update = get_detector_last_update(detector, subscription.project_id)

    @classmethod
    def process(
        cls,
        subscription: QuerySubscription,
        subscription_update: QuerySubscriptionUpdate,
    ) -> bool:
        """
        Entry point for processing a subscription update.
        Returns False if required objects don't exist or are invalid.
        """
        # Look up detector
        try:
            detector = Detector.objects.get(
                data_sources__source_id=str(subscription.id),
                data_sources__type=DATA_SOURCE_SNUBA_QUERY_SUBSCRIPTION,
            )
        except Detector.DoesNotExist:
            logger.info("Detector not found", extra={"subscription_id": subscription.id})
            metrics.incr(
                "incidents.subscription_processor.detector_lookup",
                tags={"found": "False"},
            )
            return False

        metrics.incr(
            "incidents.subscription_processor.detector_lookup",
            tags={"found": "True"},
        )

        # Fetch and cache Project
        try:
            project = Project.objects.get_from_cache(id=subscription.project_id)
            subscription.set_cached_field_value("project", project)
        except Project.DoesNotExist:
            metrics.incr("incidents.alert_rules.ignore_deleted_project")
            return False

        if project.status != ObjectStatus.ACTIVE:
            metrics.incr("incidents.alert_rules.ignore_deleted_project")
            return False

        # Fetch and cache Organization
        organization = Organization.objects.get_from_cache(id=project.organization_id)
        project.set_cached_field_value("organization", organization)

        # Create processor and run
        processor = cls(subscription, detector)
        return processor.process_update(subscription_update)

    def get_crash_rate_alert_metrics_aggregation_value(
        self, subscription_update: QuerySubscriptionUpdate
    ) -> float | None:
        """
        Handles validation and extraction of Crash Rate Alerts subscription updates values over
        metrics dataset.
        The subscription update looks like
        [
            {'project_id': 8, 'tags[5]': 6, 'count': 2.0, 'crashed': 1.0}
        ]
        - `count` represents sessions or users sessions that were started, hence to get the crash
        free percentage, we would need to divide number of crashed sessions by that number,
        and subtract that value from 1. This is also used when CRASH_RATE_ALERT_MINIMUM_THRESHOLD is
        set in the sense that if the minimum threshold is greater than the session count,
        then the update is dropped. If the minimum threshold is not set then the total sessions
        count is just ignored
        - `crashed` represents the total sessions or user counts that crashed.
        """
        aggregation_value = get_crash_rate_alert_metrics_aggregation_value_helper(
            subscription_update
        )
        return aggregation_value

    def get_aggregation_value(
        self, subscription_update: QuerySubscriptionUpdate, comparison_delta: int | None = None
    ) -> float | None:
        if self.subscription.snuba_query.dataset == Dataset.Metrics.value:
            aggregation_value = self.get_crash_rate_alert_metrics_aggregation_value(
                subscription_update
            )
        else:
            aggregation_value = get_comparison_aggregation_value(
                subscription_update=subscription_update,
                snuba_query=self.subscription.snuba_query,
                organization_id=self.subscription.project.organization.id,
                project_ids=[self.subscription.project_id],
                comparison_delta=comparison_delta,
                alert_rule_id=None,
            )

        return aggregation_value

    def get_comparison_delta(self, detector: Detector) -> int | None:
        detector_cfg: MetricIssueDetectorConfig = detector.config
        return detector_cfg.get("comparison_delta")

    def process_results_workflow_engine(
        self,
        detector: Detector,
        subscription_update: QuerySubscriptionUpdate,
        aggregation_value: float,
    ) -> list[tuple[Detector, dict[DetectorGroupKey, DetectorEvaluation]]]:
        detector_cfg: MetricIssueDetectorConfig = detector.config
        if detector_cfg["detection_type"] == AlertRuleDetectionType.DYNAMIC.value:
            anomaly_detection_packet = AnomalyDetectionUpdate(
                entity=subscription_update.get("entity", ""),
                subscription_id=subscription_update["subscription_id"],
                values={
                    "value": aggregation_value,
                    "source_id": str(self.subscription.id),
                    "subscription_id": subscription_update["subscription_id"],
                    "timestamp": self.last_update,
                },
                timestamp=self.last_update,
            )
            anomaly_detection_data_packet = DataPacket[AnomalyDetectionUpdate](
                source_id=str(self.subscription.id), packet=anomaly_detection_packet
            )
            results = process_data_packet(
                anomaly_detection_data_packet, DATA_SOURCE_SNUBA_QUERY_SUBSCRIPTION
            )
        else:
            metric_packet = ProcessedSubscriptionUpdate(
                entity=subscription_update.get("entity", ""),
                subscription_id=subscription_update["subscription_id"],
                values={"value": aggregation_value},
                timestamp=self.last_update,
            )
            metric_data_packet = DataPacket[ProcessedSubscriptionUpdate](
                source_id=str(self.subscription.id), packet=metric_packet
            )
            results = process_data_packet(metric_data_packet, DATA_SOURCE_SNUBA_QUERY_SUBSCRIPTION)

        return results

    def process_update(self, subscription_update: QuerySubscriptionUpdate) -> bool:
        """
        Core processing method. Assumes subscription has cached project/organization
        and detector exists (enforced by the `process` classmethod).
        """
        dataset = self.subscription.snuba_query.dataset
        organization = self.subscription.project.organization

        if not is_metric_subscription_allowed(dataset, organization):
            metrics.incr(
                "incidents.alert_rules.ignore_update_not_enabled",
                tags={"dataset": dataset},
            )
            return False

        if subscription_update["timestamp"] <= self.last_update:
            metrics.incr("incidents.alert_rules.skipping_already_processed_update")
            return False

        self.last_update = subscription_update["timestamp"]

        if (
            len(subscription_update["values"]["data"]) > 1
            and self.subscription.snuba_query.dataset != Dataset.Metrics.value
        ):
            logger.warning(
                "Subscription returned more than 1 row of data",
                extra={
                    "subscription_id": self.subscription.id,
                    "dataset": self.subscription.snuba_query.dataset,
                    "snuba_subscription_id": self.subscription.subscription_id,
                    "result": subscription_update,
                },
            )

        with (
            metrics.timer("incidents.alert_rules.process_update"),
            track_memory_usage("incidents.alert_rules.process_update_memory"),
        ):
            metrics.incr("incidents.alert_rules.process_update.start")
            comparison_delta = self.get_comparison_delta(self.detector)
            aggregation_value = self.get_aggregation_value(subscription_update, comparison_delta)

            # get_aggregation_value already normalizes Snuba values to float | None.
            if aggregation_value is None or math.isnan(aggregation_value):
                metrics.incr("incidents.alert_rules.skipping_update_invalid_aggregation_value")
                # We have an invalid aggregate, but we _did_ process the update, so we store
                # last_update to reflect that and avoid reprocessing.
                store_detector_last_update(
                    self.detector, self.subscription.project.id, self.last_update
                )
                return False

            results = self.process_results_workflow_engine(
                self.detector, subscription_update, aggregation_value
            )
            # Ensure that we have last_update stored for all Detector evaluations.
            store_detector_last_update(
                self.detector, self.subscription.project.id, self.last_update
            )
            if results and options.get("ingest_health.metric_monitors.report_enabled"):
                self.report_incomplete_window(results)
            return True

    def report_incomplete_window(
        self, results: list[tuple[Detector, dict[DetectorGroupKey, DetectorEvaluation]]]
    ) -> None:
        """Log monitors that just triggered or resolved on a window Sentry is missing data for.

        Nothing is held back. Results only hold changes of state, so this costs nothing for the
        updates that leave a monitor as it was.
        """
        snuba_query = self.subscription.snuba_query
        source = _get_ingest_source(snuba_query)
        if source is None:
            return
        end = self.last_update.replace(second=0, microsecond=0)
        # Verdicts older than this are gone, so a longer window is only checked this far back.
        window = min(timedelta(seconds=snuba_query.time_window), VERDICT_TTL)
        incomplete = get_incomplete_minutes([source], end - window, end)
        if not incomplete:
            return

        for detector, evaluations in results:
            for evaluation in evaluations.values():
                resolved = evaluation.priority == DetectorPriorityLevel.OK
                transition = "resolved" if resolved else "triggered"
                metrics.incr(
                    "incidents.alert_rules.would_pause",
                    tags={"source": source.name, "transition": transition},
                    sample_rate=1.0,
                )
                logger.info(
                    "incidents.alert_rules.would_pause",
                    extra={
                        "detector_id": detector.id,
                        "detection_type": detector.config.get("detection_type"),
                        "source": source.name,
                        "transition": transition,
                        "window_end": end.isoformat(),
                        "window_minutes": window // timedelta(minutes=1),
                        "incomplete_minutes": len(incomplete),
                        # A gap in only the newest minute may be a normal delay, not an incident.
                        "oldest_incomplete_minute": min(incomplete).isoformat(),
                    },
                )


def _get_ingest_source(snuba_query: SnubaQuery) -> Source | None:
    """Where ingest health counts the data this query reads, if it does."""
    if snuba_query.dataset == Dataset.Events.value:
        return ERRORS_STORED
    if snuba_query.dataset == Dataset.EventsAnalyticsPlatform.value and _SPAN_EVENT_TYPES & set(
        snuba_query.event_types
    ):
        return SPANS_HANDED_OFF
    return None


def build_detector_last_update_key(detector: Detector, project_id: int) -> str:
    return f"detector:{detector.id}:project:{project_id}:last_update"


def get_detector_last_update(detector: Detector, project_id: int) -> datetime:
    return to_datetime(
        int(get_redis_client().get(build_detector_last_update_key(detector, project_id)) or "0")
    )


def store_detector_last_update(detector: Detector, project_id: int, last_update: datetime) -> None:
    get_redis_client().set(
        build_detector_last_update_key(detector, project_id),
        int(last_update.timestamp()),
        ex=REDIS_TTL,
    )


def get_redis_client() -> RetryingRedisCluster:
    cluster_key = settings.SENTRY_INCIDENT_RULES_REDIS_CLUSTER
    return redis.redis_clusters.get(cluster_key)  # type: ignore[return-value]
