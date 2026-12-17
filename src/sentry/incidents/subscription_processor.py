from __future__ import annotations

import logging
from datetime import datetime, timedelta

from django.conf import settings
from sentry_redis_tools.retrying_cluster import RetryingRedisCluster

from sentry import features
from sentry.constants import ObjectStatus
from sentry.incidents.models.alert_rule import AlertRuleDetectionType
from sentry.incidents.utils.constants import DATA_SOURCE_SNUBA_QUERY_SUBSCRIPTION
from sentry.incidents.utils.floors import (
    METRIC_DETECTOR_FLOOR_REGISTRY,
    MetricDetectorFloorType,
    floor_type_is_valid_for_detector,
)
from sentry.incidents.utils.query_helpers import (
    get_window_for_query,
    normalize_snuba_query_result,
    run_query_for_window,
)
from sentry.incidents.utils.subscription_limits import is_metric_subscription_allowed
from sentry.incidents.utils.types import (
    AnomalyDetectionProcessedSubscriptionUpdate,
    MetricDetectorDataPacket,
    MetricDetectorProcessedSubscriptionUpdate,
    PercentDetectorEvaluationValues,
    PercentDetectorProcessedSubscriptionUpdate,
    QuerySubscriptionUpdate,
    StaticDetectorProcessedSubscriptionUpdate,
)
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.snuba.dataset import Dataset
from sentry.snuba.models import QuerySubscription
from sentry.snuba.referrer import Referrer
from sentry.utils import metrics, redis
from sentry.utils.dates import to_datetime
from sentry.utils.memory import track_memory_usage
from sentry.workflow_engine.caches.detector import get_detectors_by_data_source
from sentry.workflow_engine.models import Detector
from sentry.workflow_engine.processors.data_packet import process_data_packet

logger = logging.getLogger(__name__)

REDIS_TTL = int(timedelta(days=7).total_seconds())
# Minimum sessions/users needed before crash rate detection will apply. Setting it to `None`
# disables it.
CRASH_RATE_ALERT_MINIMUM_THRESHOLD: int | None = None


class SubscriptionProcessor:
    """
    Class for processing subscription updates for workflow engine.
    Use the `process` classmethod as the entry point.
    """

    def __init__(self, subscription: QuerySubscription, detector: Detector) -> None:
        """
        Initialize with pre-validated subscription and detector.
        Use the `process` classmethod rather than calling this directly.
        """
        self.subscription = subscription
        self.subscription_id = str(subscription.id)
        self.detector = detector
        self.snuba_query = self.subscription.snuba_query
        self.dataset = self.snuba_query.dataset
        self.project = self.subscription.project
        self.organization = self.project.organization

        # The subscription's `subscription_id` field is nullable (since it's only set once Snuba
        # accepts the subscription), but we wouldn't get here if it weren't set, as the subscription
        # update consumer only calls this processor once it's used the id to found the subscription
        # record.
        assert self.subscription.subscription_id is not None
        self.snuba_subscription_id = self.subscription.subscription_id

    @classmethod
    def process(
        cls, subscription: QuerySubscription, subscription_update: QuerySubscriptionUpdate
    ) -> bool:
        """
        Entry point for processing a subscription update.
        Returns False if required objects don't exist or are invalid.
        """
        detectors = get_detectors_by_data_source(
            str(subscription.id), DATA_SOURCE_SNUBA_QUERY_SUBSCRIPTION
        )

        if len(detectors) == 0:
            logger.info("Detector not found", extra={"subscription_id": subscription.id})
            metrics.incr(
                "incidents.subscription_processor.detector_lookup", tags={"found": "False"}
            )
            return False
        elif len(detectors) > 1:
            logger.warning("Multiple detectors found", extra={"subscription_id": subscription.id})
            metrics.incr(
                "incidents.subscription_processor.detector_lookup", tags={"found": "Mulitiple"}
            )
            return False

        detector = detectors[0]
        metrics.incr("incidents.subscription_processor.detector_lookup", tags={"found": "True"})

        if not detector.enabled:
            logger.info("Detector disabled", extra={"subscription_id": subscription.id})
            return False

        try:
            project = Project.objects.get_from_cache(id=subscription.project_id)
            subscription.set_cached_field_value("project", project)
        except Project.DoesNotExist:
            metrics.incr("incidents.alert_rules.ignore_deleted_project")
            return False

        if project.status != ObjectStatus.ACTIVE:
            metrics.incr("incidents.alert_rules.ignore_deleted_project")
            return False

        organization = Organization.objects.get_from_cache(id=project.organization_id)
        project.set_cached_field_value("organization", organization)

        processor = cls(subscription, detector)
        return processor.process_update(subscription_update)

    def _extract_value_from_update(
        self, subscription_update: QuerySubscriptionUpdate
    ) -> float | None:
        """
        Extract and normalize the query subscription update's value. Returns None if the value is
        unusable.
        """
        raw_data = subscription_update["values"]["data"][0]

        # The only queries on the metric dataset are crash-rate queries, which measure either
        # crashed sessions directly or users experiencing at least one crashed session. Either way,
        # snuba returns the counts, not the rate, so we have to do the percentage calculation
        # ourselves.
        if self.dataset == Dataset.Metrics.value:
            total_count = raw_data.get("count", 0)
            crash_count = raw_data.get("crashed", 0)

            if total_count == 0:
                metrics.incr("incidents.alert_rules.ignore_update_no_session_data")
                return None

            if (
                CRASH_RATE_ALERT_MINIMUM_THRESHOLD is not None
                and total_count < CRASH_RATE_ALERT_MINIMUM_THRESHOLD
            ):
                metrics.incr("incidents.alert_rules.ignore_update_count_lower_than_min_threshold")
                return None

            return round((1 - crash_count / total_count) * 100, 3)
        else:
            raw_value = list(raw_data.values())[0]
            return normalize_snuba_query_result(raw_value, none_defaults_to_zero=True)

    def _run_query_for_window(
        self,
        window: tuple[datetime, datetime],
        referrer: str,
        aggregate: str | None = None,
    ) -> float | None:
        window_start, window_end = window
        return run_query_for_window(
            snuba_query=self.snuba_query,
            subscription_id=self.snuba_subscription_id,
            org_id=self.organization.id,
            project_ids=[self.project.id],
            window_start=window_start,
            window_end=window_end,
            referrer=referrer,
            aggregate=aggregate,
        )

    def _maybe_add_floor_comparison_value(
        self,
        subscription_update: QuerySubscriptionUpdate,
        processed_update: MetricDetectorProcessedSubscriptionUpdate,
    ) -> None:
        """
        If the detector has a valid floor configured, and its org has the feature flag on, add a
        `floor_comparison_value` entry to the processed update's `values` dict, for use by the
        detector handler when comparing against the floor value set in the detector's config.

        For floors whose aggregate matches that of the detector itself, this requires no new
        querying. If there's a mismatch, a snuba query is run to get the value.
        """
        floor_config = self.detector.config.get("floor")
        if not floor_config:
            return

        if not features.has("organizations:metric-detector-volume-floor", self.organization):
            return

        floor_type = floor_config.get("type")
        detection_type = self.detector.config["detection_type"]

        # The API only allows supported floor types, but anything which skips the validator could
        # store an unsupported one
        if not floor_type_is_valid_for_detector(floor_type, detection_type, self.dataset):
            logger.warning(
                "metric_detector.floor.unsupported",
                extra={
                    "detector_id": self.detector.id,
                    "floor_type": floor_type,
                    "dataset": self.dataset,
                    "detection_type": detection_type,
                },
            )
            return

        floor_aggregate = METRIC_DETECTOR_FLOOR_REGISTRY[
            MetricDetectorFloorType(floor_type)
        ].aggregate

        # For percent detectors, the floor applies to whichever time window has a larger value. For
        # increase detectors, we care if the current value is big enough, whereas for decrease
        # detectors, the baseline value is what matters. Rather than check the detector's conditions
        # to determine its direction, we instead check the values themselves, which we already have.
        # This works because the larger value tells us which way things are moving, and a detector
        # can only fire on a change in its own direction. So if the larger window isn't the one the
        # detector cares about, the detector can't fire on this update anyway, and it doesn't matter
        # which value we use.
        if isinstance(processed_update, PercentDetectorProcessedSubscriptionUpdate):
            current_value = processed_update.values["current"]
            baseline_value = processed_update.values["baseline"]
            use_baseline = baseline_value > current_value
            existing_value = baseline_value if use_baseline else current_value
            query_offset = self.detector.config["comparison_delta"] if use_baseline else 0
        else:
            existing_value = processed_update.values["value"]
            query_offset = 0

        floor_comparison_value: float | None

        # If the floor measures the same thing as the detector, we already have the value
        if floor_aggregate == self.snuba_query.aggregate:
            floor_comparison_value = existing_value
        # Otherwise, we have to run another query
        # TODO: This branch is currently inactive, since the validator only allows floors on detectors
        # whose aggregate matches the floor's. It will remain that way until we relax that
        # restriction or add a floor type with a different aggregate.
        else:
            query_window = get_window_for_query(
                self.snuba_query, subscription_update, offset_seconds=query_offset
            )
            floor_comparison_value = self._run_query_for_window(
                query_window,
                referrer=Referrer.SUBSCRIPTION_PROCESSOR_FLOOR_QUERY,
                aggregate=floor_aggregate,
            )
            if floor_comparison_value is None:
                metrics.incr("incidents.subscription_processor.floor_query_failed")
                return

        processed_update.values["floor_comparison_value"] = floor_comparison_value

    def _create_data_packet(
        self, subscription_update: QuerySubscriptionUpdate
    ) -> MetricDetectorDataPacket | None:
        extracted_value = self._extract_value_from_update(subscription_update)

        if extracted_value is None:
            return None

        entity = subscription_update.get("entity", "")
        timestamp = subscription_update["timestamp"]
        detection_type = self.detector.config["detection_type"]
        processed_subscription_update: MetricDetectorProcessedSubscriptionUpdate

        if detection_type == AlertRuleDetectionType.STATIC.value:
            processed_subscription_update = StaticDetectorProcessedSubscriptionUpdate(
                entity=entity,
                subscription_id=self.snuba_subscription_id,
                values={"value": extracted_value},
                timestamp=timestamp,
            )

        elif detection_type == AlertRuleDetectionType.PERCENT.value:
            percent_values: PercentDetectorEvaluationValues

            # TODO: We have a handful of (broken) crash rate detectors which are wrongly stored with
            # `detection_type: 'percent'`. Historically that's been fine (they don't work but they
            # also don't crash), since they've just been evaluated against the crash-free rate like
            # static detectors, but now percent detectors also get the raw `current` and `baseline`
            # values, so we have to include some dummy values for those fields. Once we fix those
            # bad detectors (and add validation to make sure no such detectors ever reappear), we
            # can remove this branch in the logic.
            if self.dataset == Dataset.Metrics.value:
                percent_values = {"value": extracted_value, "current": -1, "baseline": -1}
            else:
                # Only the current value is included in the subscription update, so we have to query
                # snuba for the baseline value
                baseline_query_window = get_window_for_query(
                    self.snuba_query,
                    subscription_update,
                    offset_seconds=self.detector.config["comparison_delta"],
                )
                baseline_value = self._run_query_for_window(
                    baseline_query_window, referrer=Referrer.SUBSCRIPTION_PROCESSOR_COMPARISON_QUERY
                )

                if not baseline_value:
                    metrics.incr("incidents.alert_rules.skipping_update_comparison_value_invalid")
                    return None

                # Expressed as a percentage, so a 200% increase gives a `value` of 300, while a 75%
                # decrease gives a `value` of 25
                percent_values = {
                    "value": (extracted_value / baseline_value) * 100,
                    "current": extracted_value,
                    "baseline": baseline_value,
                }

            processed_subscription_update = PercentDetectorProcessedSubscriptionUpdate(
                entity=entity,
                subscription_id=self.snuba_subscription_id,
                values=percent_values,
                timestamp=timestamp,
            )

        elif detection_type == AlertRuleDetectionType.DYNAMIC.value:
            processed_subscription_update = AnomalyDetectionProcessedSubscriptionUpdate(
                entity=entity,
                subscription_id=self.snuba_subscription_id,
                values={
                    "value": extracted_value,
                    "source_id": self.subscription_id,
                    "subscription_id": self.snuba_subscription_id,
                    "timestamp": timestamp,
                },
                timestamp=timestamp,
            )

        else:
            logger.error(
                f"Unknown detection type: '{detection_type}'",
                extra={"subscription_id": self.subscription_id, "detector_id": self.detector.id},
            )
            return None

        # If the detector has a floor configured, add a `floor_comparison_value` entry to the
        # processed update's `values` dict, so it can be considered alongside the main evaluation
        # value.
        self._maybe_add_floor_comparison_value(subscription_update, processed_subscription_update)

        return MetricDetectorDataPacket(
            source_id=self.subscription_id, packet=processed_subscription_update
        )

    def process_update(self, subscription_update: QuerySubscriptionUpdate) -> bool:
        """
        Core processing method. Assumes subscription has cached project/organization and detector
        exists (enforced by the `process` classmethod).
        """
        if not is_metric_subscription_allowed(self.dataset, self.organization):
            metrics.incr(
                "incidents.alert_rules.ignore_update_not_enabled",
                tags={"dataset": self.dataset},
            )
            return False

        # Subscriptions updates are delivered via Kafka, which can lead to them arriving out of
        # order and/or multiple times. To prevent processing out-of-date/duplicate data, we store
        # the timestamp of the latest update we processed, and check it against incoming updates.
        last_update_date = get_detector_last_update(self.detector, self.project.id)
        if subscription_update["timestamp"] <= last_update_date:
            metrics.incr("incidents.alert_rules.skipping_already_processed_update")
            return False

        if len(subscription_update["values"]["data"]) > 1 and self.dataset != Dataset.Metrics.value:
            logger.warning(
                "Subscription returned more than 1 row of data",
                extra={
                    "subscription_id": self.subscription_id,
                    "dataset": self.dataset,
                    "snuba_subscription_id": self.snuba_subscription_id,
                    "result": subscription_update,
                },
            )

        with (
            metrics.timer("incidents.alert_rules.process_update"),
            track_memory_usage("incidents.alert_rules.process_update_memory"),
        ):
            metrics.incr("incidents.alert_rules.process_update.start")
            data_packet = self._create_data_packet(subscription_update)

            # `_create_data_packet` will return None if there's no usable value for the detector to
            # evaluate
            if data_packet is None:
                metrics.incr("incidents.alert_rules.skipping_update_invalid_aggregation_value")
            else:
                process_data_packet(data_packet, DATA_SOURCE_SNUBA_QUERY_SUBSCRIPTION)

        # Whether or not the value was valid, we processed the update, so bump the stored last
        # update time to avoid reprocessing it. This happens after processing, not before, so an
        # update interrupted partway through can still be redelivered and reprocessed.
        store_detector_last_update(self.detector, self.project.id, subscription_update["timestamp"])

        return data_packet is not None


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
