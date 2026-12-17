import copy
import math
from collections.abc import Iterator
from datetime import timedelta
from functools import cached_property
from typing import cast
from unittest.mock import MagicMock, call, patch
from uuid import uuid4

import meteorjson as orjson
import pytest
from django.test import override_settings
from django.utils import timezone
from urllib3.response import HTTPResponse

from sentry.constants import ObjectStatus
from sentry.incidents.models.alert_rule import AlertRuleDetectionType
from sentry.incidents.subscription_processor import SubscriptionProcessor
from sentry.incidents.utils.types import (
    MetricDetectorProcessedSubscriptionUpdate,
    PercentDetectorDataPacket,
    PercentDetectorProcessedSubscriptionUpdate,
    QuerySubscriptionUpdate,
    StaticDetectorDataPacket,
    StaticDetectorProcessedSubscriptionUpdate,
)
from sentry.seer.anomaly_detection.types import (
    AnomalyDetectionSeasonality,
    AnomalyDetectionSensitivity,
    AnomalyDetectionThresholdType,
    AnomalyType,
    DetectAnomaliesResponse,
)
from sentry.sentry_metrics.configuration import UseCaseKey
from sentry.sentry_metrics.utils import resolve_tag_key
from sentry.snuba.dataset import Dataset, EntityKey
from sentry.snuba.models import QuerySubscription, SnubaQuery
from sentry.snuba.referrer import Referrer
from sentry.testutils.cases import BaseMetricsTestCase
from sentry.testutils.factories import DEFAULT_EVENT_DATA
from sentry.testutils.helpers.features import with_feature
from sentry.workflow_engine.models.data_condition import Condition, DataCondition
from sentry.workflow_engine.models.detector import Detector
from sentry.workflow_engine.processors.data_packet import process_data_packet
from sentry.workflow_engine.types import DetectorPriorityLevel
from tests.sentry.incidents.subscription_processor.test_subscription_processor_base import (
    ProcessUpdateBaseClass,
)

EMPTY = object()
pytestmark = [pytest.mark.sentry_metrics]


class ProcessUpdateTest(ProcessUpdateBaseClass):
    """
    Test early return scenarios and simple cases.
    """

    def test_simple(self) -> None:
        """
        Verify that an alert can trigger.
        """
        self.send_update(self.critical_threshold + 1)
        assert self.get_detector_state(self.metric_detector) == DetectorPriorityLevel.HIGH

    def test_static_packet(self) -> None:
        with patch(
            "sentry.incidents.subscription_processor.process_data_packet",
            wraps=process_data_packet,
        ) as mock_process_data_packet:
            self.send_update(self.critical_threshold + 1)

        data_packet: StaticDetectorDataPacket = mock_process_data_packet.call_args.args[0]
        assert type(data_packet.packet) is StaticDetectorProcessedSubscriptionUpdate
        assert data_packet.packet.values == {"value": self.critical_threshold + 1}

    @patch("sentry.incidents.subscription_processor.metrics")
    def test_missing_project(self, mock_metrics: MagicMock) -> None:
        metrics_call = "incidents.alert_rules.ignore_deleted_project"

        self.sub.project.update(status=ObjectStatus.PENDING_DELETION)
        self.sub.project.save()

        assert self.send_update(self.critical_threshold + 1) is False
        mock_metrics.incr.assert_any_call(metrics_call)

        self.sub.project.delete()
        assert self.send_update(self.critical_threshold + 1) is False

    @patch(
        "sentry.incidents.subscription_processor.is_metric_subscription_allowed",
        return_value=False,
    )
    def test_process_update_returns_false_when_downgraded(self, mock_is_enabled: MagicMock) -> None:
        message = self.build_subscription_update(
            self.sub, value=self.critical_threshold + 1, time_delta=timedelta()
        )

        with self.capture_on_commit_callbacks(execute=True):
            assert (
                SubscriptionProcessor.process(self.sub, cast(QuerySubscriptionUpdate, message))
                is False
            )
        mock_is_enabled.assert_called_once()

    @patch("sentry.incidents.subscription_processor.metrics")
    def test_invalid_aggregation_value(self, mock_metrics: MagicMock) -> None:
        self.send_update(math.nan)
        assert self.get_detector_state(self.detector) == DetectorPriorityLevel.OK
        mock_metrics.incr.assert_has_calls(
            [
                call("incidents.alert_rules.skipping_update_invalid_aggregation_value"),
            ]
        )

    @patch("sentry.incidents.subscription_processor.metrics")
    def test_skip_already_processed_update(self, mock_metrics: MagicMock) -> None:
        assert self.send_update(value=self.critical_threshold + 1) is True
        mock_metrics.incr.reset_mock()
        assert self.send_update(value=self.critical_threshold + 1) is False

        mock_metrics.incr.assert_any_call("incidents.alert_rules.skipping_already_processed_update")
        mock_metrics.incr.reset_mock()
        assert (
            self.send_update(value=self.critical_threshold + 1, time_delta=timedelta(hours=1))
            is True
        )

        mock_metrics.incr.assert_any_call("incidents.alert_rules.process_update.start")

    def test_resolve(self) -> None:
        self.send_update(self.critical_threshold + 1, timedelta(minutes=-2))
        assert self.get_detector_state(self.detector) == DetectorPriorityLevel.HIGH

        self.send_update(self.resolve_threshold - 1, timedelta(minutes=-1))
        assert self.get_detector_state(self.detector) == DetectorPriorityLevel.OK

    def test_resolve_percent_boundary(self) -> None:
        self.update_threshold(self.detector, DetectorPriorityLevel.HIGH, 0.5)
        self.update_threshold(self.detector, DetectorPriorityLevel.OK, 0.5)
        self.send_update(self.critical_threshold + 0.1, timedelta(minutes=-2))
        assert self.get_detector_state(self.detector) == DetectorPriorityLevel.HIGH

        self.send_update(self.resolve_threshold, timedelta(minutes=-1))
        assert self.get_detector_state(self.detector) == DetectorPriorityLevel.OK

    def test_reversed(self) -> None:
        """
        Test that resolutions work when the threshold is reversed.
        """
        DataCondition.objects.filter(
            condition_group=self.detector.workflow_condition_group
        ).delete()
        self.set_up_data_conditions(self.detector, Condition.LESS, 100, None, 100)
        self.send_update(self.critical_threshold - 1, timedelta(minutes=-2))
        assert self.get_detector_state(self.detector) == DetectorPriorityLevel.HIGH

        self.send_update(self.resolve_threshold, timedelta(minutes=-1))
        assert self.get_detector_state(self.detector) == DetectorPriorityLevel.OK

    def test_multiple_triggers(self) -> None:
        DataCondition.objects.filter(
            condition_group=self.detector.workflow_condition_group
        ).delete()
        self.set_up_data_conditions(self.detector, Condition.GREATER, 100, 50, 50)

        self.send_update(self.warning_threshold + 1, timedelta(minutes=-5))
        assert self.get_detector_state(self.detector) == DetectorPriorityLevel.MEDIUM

        self.send_update(self.critical_threshold + 1, timedelta(minutes=-4))
        assert self.get_detector_state(self.detector) == DetectorPriorityLevel.HIGH

        self.send_update(self.critical_threshold - 1, timedelta(minutes=-3))
        assert self.get_detector_state(self.detector) == DetectorPriorityLevel.MEDIUM

        self.send_update(self.warning_threshold - 1, timedelta(minutes=-2))
        assert self.get_detector_state(self.detector) == DetectorPriorityLevel.OK

    def test_multiple_triggers_reversed(self) -> None:
        DataCondition.objects.filter(
            condition_group=self.detector.workflow_condition_group
        ).delete()
        self.set_up_data_conditions(self.detector, Condition.LESS, 50, 100, 100)

        self.send_update(self.warning_threshold - 1, timedelta(minutes=-5))
        assert self.get_detector_state(self.detector) == DetectorPriorityLevel.MEDIUM

        self.send_update(self.critical_threshold - 1, timedelta(minutes=-4))
        assert self.get_detector_state(self.detector) == DetectorPriorityLevel.HIGH

        self.send_update(self.critical_threshold + 1, timedelta(minutes=-3))
        assert self.get_detector_state(self.detector) == DetectorPriorityLevel.MEDIUM

        self.send_update(self.warning_threshold + 1, timedelta(minutes=-2))
        assert self.get_detector_state(self.detector) == DetectorPriorityLevel.OK

    # TODO: the subscription processor has a 10 minute cooldown period for creating new incidents
    # We probably need similar logic within workflow engine.


class PercentDetectorProcessUpdateTest(ProcessUpdateBaseClass):
    @cached_property
    def increase_detector(self) -> Detector:
        self.detector.config.update({"detection_type": "percent", "comparison_delta": 60 * 60})
        self.detector.save()
        self.update_threshold(self.detector, DetectorPriorityLevel.HIGH, 150)
        self.update_threshold(self.detector, DetectorPriorityLevel.OK, 150)
        self.snuba_query = self.get_snuba_query(self.detector)
        self.snuba_query.update(time_window=60 * 60)
        return self.detector

    @cached_property
    def decrease_detector(self) -> Detector:
        self.detector.config.update({"detection_type": "percent", "comparison_delta": 60 * 60})
        self.detector.save()
        DataCondition.objects.filter(
            condition_group=self.detector.workflow_condition_group
        ).delete()
        self.set_up_data_conditions(self.detector, Condition.LESS, 50, None, 50)
        snuba_query = self.get_snuba_query(self.detector)
        snuba_query.update(time_window=60 * 60)
        return self.detector

    def test_increase_detector(self) -> None:
        detector = self.increase_detector
        comparison_delta = timedelta(seconds=detector.config["comparison_delta"])
        self.send_update(self.critical_threshold + 1, timedelta(minutes=-10))

        # Shouldn't trigger, since the baseline is 0
        assert self.get_detector_state(detector) == DetectorPriorityLevel.OK
        self.metrics.incr.assert_has_calls(
            [
                call("incidents.alert_rules.skipping_update_comparison_value_invalid"),
                call("incidents.alert_rules.skipping_update_invalid_aggregation_value"),
            ]
        )
        baseline_window_end = timezone.now() - comparison_delta

        for i in range(4):
            self.store_event(
                data={
                    "timestamp": (baseline_window_end - timedelta(minutes=30 + i)).isoformat(),
                    "environment": self.environment.name,
                },
                project_id=self.project.id,
            )
        self.metrics.incr.reset_mock()
        self.send_update(2, timedelta(minutes=-9))
        # Shouldn't trigger, since the baseline is 4, and 2/4 == 50%
        assert self.get_detector_state(detector) == DetectorPriorityLevel.OK

        self.send_update(4, timedelta(minutes=-8))
        # Shouldn't trigger, since the baseline is 4, and 4/4 == 100%
        assert self.get_detector_state(detector) == DetectorPriorityLevel.OK

        self.send_update(6, timedelta(minutes=-7))
        # Shouldn't trigger: 6/4 == 150%, but we want > 150%
        assert self.get_detector_state(detector) == DetectorPriorityLevel.OK

        self.send_update(7, timedelta(minutes=-6))
        # Should trigger: 7/4 == 175% > 150%
        assert self.get_detector_state(detector) == DetectorPriorityLevel.HIGH

        # Check that we successfully resolve
        self.send_update(6, timedelta(minutes=-5))
        assert self.get_detector_state(detector) == DetectorPriorityLevel.OK

    def test_decrease_detector(self) -> None:
        detector = self.decrease_detector
        comparison_delta = timedelta(seconds=detector.config["comparison_delta"])
        self.send_update(self.critical_threshold - 1, timedelta(minutes=-10))

        # Shouldn't trigger, since the baseline is 0
        assert self.get_detector_state(detector) == DetectorPriorityLevel.OK
        self.metrics.incr.assert_has_calls(
            [
                call("incidents.alert_rules.skipping_update_comparison_value_invalid"),
                call("incidents.alert_rules.skipping_update_invalid_aggregation_value"),
            ]
        )
        baseline_window_end = timezone.now() - comparison_delta

        for i in range(4):
            self.store_event(
                data={
                    "timestamp": (baseline_window_end - timedelta(minutes=30 + i)).isoformat(),
                    "environment": self.environment.name,
                },
                project_id=self.project.id,
            )

        self.metrics.incr.reset_mock()
        self.send_update(6, timedelta(minutes=-9))
        # Shouldn't trigger, since the baseline is 4, and 6/4 == 150%
        assert self.get_detector_state(detector) == DetectorPriorityLevel.OK

        self.send_update(4, timedelta(minutes=-8))
        # Shouldn't trigger, since the baseline is 4, and 4/4 == 100%
        assert self.get_detector_state(detector) == DetectorPriorityLevel.OK

        self.send_update(2, timedelta(minutes=-7))
        # Shouldn't trigger: 2/4 == 50%, but we want < 50%
        assert self.get_detector_state(detector) == DetectorPriorityLevel.OK

        self.send_update(1, timedelta(minutes=-6))
        # Should trigger: 1/4 == 25% < 50%
        assert self.get_detector_state(detector) == DetectorPriorityLevel.HIGH

        # Check that we successfully resolve
        self.send_update(2, timedelta(minutes=-5))
        assert self.get_detector_state(detector) == DetectorPriorityLevel.OK

    def test_eap_increase_detector(self) -> None:
        detector = self.increase_detector
        self.snuba_query.update(
            aggregate="count(span.duration)",
            dataset=Dataset.EventsAnalyticsPlatform.value,
            type=SnubaQuery.Type.PERFORMANCE.value,
        )
        self.send_update(self.critical_threshold + 1, timedelta(minutes=-10))

        # Shouldn't trigger, since the baseline is 0
        assert self.get_detector_state(detector) == DetectorPriorityLevel.OK
        self.metrics.incr.assert_has_calls(
            [
                call("incidents.alert_rules.skipping_update_comparison_value_invalid"),
                call("incidents.alert_rules.skipping_update_invalid_aggregation_value"),
            ]
        )
        comparison_delta = timedelta(seconds=detector.config["comparison_delta"])
        baseline_window_end = timezone.now() - comparison_delta

        spans = []
        for i in range(4):
            spans.append(
                self.create_span(
                    {
                        "description": "foo",
                        "sentry_tags": {"status": "success", "environment": self.environment.name},
                        "tags": {"foo": "five"},
                    },
                    measurements={"foo": {"value": 5}},
                    start_ts=(baseline_window_end - timedelta(minutes=30 + i)),
                    project=self.project,
                )
            )

        self.store_spans(spans)

        self.metrics.incr.reset_mock()
        self.send_update(2, timedelta(minutes=-9))
        # Shouldn't trigger, since the baseline is 4, and 2/4 == 50%
        assert self.get_detector_state(detector) == DetectorPriorityLevel.OK

        self.send_update(4, timedelta(minutes=-8))
        # Shouldn't trigger, since the baseline is 4, and 4/4 == 100%
        assert self.get_detector_state(detector) == DetectorPriorityLevel.OK

        self.send_update(6, timedelta(minutes=-7))
        # Shouldn't trigger: 6/4 == 150%, but we want > 150%
        assert self.get_detector_state(detector) == DetectorPriorityLevel.OK

        self.send_update(7, timedelta(minutes=-6))
        # Should trigger: 7/4 == 175% > 150%
        assert self.get_detector_state(detector) == DetectorPriorityLevel.HIGH

        # Check that we successfully resolve
        self.send_update(6, timedelta(minutes=-5))
        assert self.get_detector_state(detector) == DetectorPriorityLevel.OK

    def test_is_unresolved_query(self) -> None:
        """
        Test that uses the ErrorsQueryBuilder (because of the specific query)
        """
        detector = self.increase_detector
        comparison_delta = timedelta(seconds=detector.config["comparison_delta"])
        snuba_query = self.get_snuba_query(detector)
        snuba_query.update(query="(event.type:error) AND (is:unresolved)")

        self.send_update(self.critical_threshold + 1, timedelta(minutes=-10))
        self.metrics.incr.assert_has_calls(
            [
                call("incidents.alert_rules.skipping_update_comparison_value_invalid"),
                call("incidents.alert_rules.skipping_update_invalid_aggregation_value"),
            ]
        )
        baseline_window_end = timezone.now() - comparison_delta

        for i in range(4):
            data = {
                "timestamp": (baseline_window_end - timedelta(minutes=30 + i)).isoformat(),
                "environment": self.environment.name,
                "stacktrace": copy.deepcopy(DEFAULT_EVENT_DATA["stacktrace"]),
                "fingerprint": ["group2"],
                "level": "error",
                "exception": {
                    "values": [
                        {
                            "type": "IntegrationError",
                            "value": "Identity not found.",
                        }
                    ]
                },
            }
            self.store_event(
                data=data,
                project_id=self.project.id,
            )

        self.metrics.incr.reset_mock()
        self.send_update(2, timedelta(minutes=-9))
        # Shouldn't trigger, since the baseline is 4, and 2/4 == 50%
        assert self.get_detector_state(detector) == DetectorPriorityLevel.OK

        self.send_update(4, timedelta(minutes=-8))
        # Shouldn't trigger, since the baseline is 4, and 4/4 == 100%
        assert self.get_detector_state(detector) == DetectorPriorityLevel.OK

        self.send_update(6, timedelta(minutes=-7))
        # Shouldn't trigger: 6/4 == 150%, but we want > 150%
        assert self.get_detector_state(detector) == DetectorPriorityLevel.OK

        self.send_update(7, timedelta(minutes=-6))
        # Should trigger: 7/4 == 175% > 150%
        assert self.get_detector_state(detector) == DetectorPriorityLevel.HIGH

        # Check that we successfully resolve
        self.send_update(6, timedelta(minutes=-5))
        assert self.get_detector_state(detector) == DetectorPriorityLevel.OK

    def test_unique_users_query(self) -> None:
        detector = self.increase_detector
        comparison_delta = timedelta(seconds=detector.config["comparison_delta"])
        snuba_query = self.get_snuba_query(detector)
        snuba_query.update(aggregate="count_unique(tags[sentry:user])")

        self.send_update(self.critical_threshold + 1, timedelta(minutes=-10))
        self.metrics.incr.assert_has_calls(
            [
                call("incidents.alert_rules.skipping_update_comparison_value_invalid"),
                call("incidents.alert_rules.skipping_update_invalid_aggregation_value"),
            ]
        )
        baseline_window_end = timezone.now() - comparison_delta

        for i in range(4):
            self.store_event(
                data={
                    "timestamp": (baseline_window_end - timedelta(minutes=30 + i)).isoformat(),
                    "environment": self.environment.name,
                    "tags": {"sentry:user": i},
                },
                project_id=self.project.id,
            )

        self.metrics.incr.reset_mock()
        self.send_update(2, timedelta(minutes=-9))
        # Shouldn't trigger, since the baseline is 4, and 2/4 == 50%
        assert self.get_detector_state(detector) == DetectorPriorityLevel.OK

        self.send_update(4, timedelta(minutes=-8))
        # Shouldn't trigger, since the baseline is 4, and 4/4 == 100%
        assert self.get_detector_state(detector) == DetectorPriorityLevel.OK

        self.send_update(6, timedelta(minutes=-7))
        # Shouldn't trigger: 6/4 == 150%, but we want > 150%
        assert self.get_detector_state(detector) == DetectorPriorityLevel.OK

        self.send_update(7, timedelta(minutes=-6))
        # Should trigger: 7/4 == 175% > 150%
        assert self.get_detector_state(detector) == DetectorPriorityLevel.HIGH

        # Check that we successfully resolve
        self.send_update(6, timedelta(minutes=-5))
        assert self.get_detector_state(detector) == DetectorPriorityLevel.OK

    def test_percent_packet(self) -> None:
        detector = self.increase_detector
        baseline_window_end = timezone.now() - timedelta(
            seconds=detector.config["comparison_delta"]
        )
        for i in range(4):
            self.store_event(
                data={
                    "timestamp": (baseline_window_end - timedelta(minutes=30 + i)).isoformat(),
                    "environment": self.environment.name,
                },
                project_id=self.project.id,
            )

        with patch(
            "sentry.incidents.subscription_processor.process_data_packet",
            wraps=process_data_packet,
        ) as mock_process_data_packet:
            self.send_update(7, timedelta(minutes=-6))

        data_packet: PercentDetectorDataPacket = mock_process_data_packet.call_args.args[0]
        assert type(data_packet.packet) is PercentDetectorProcessedSubscriptionUpdate
        assert data_packet.packet.values == {"value": 175.0, "current": 7.0, "baseline": 4.0}
        # Conditions still see the percentage: 7/4 == 175% > 150%
        assert self.get_detector_state(detector) == DetectorPriorityLevel.HIGH


class FloorComparisonValueTest(ProcessUpdateBaseClass):
    """
    Tests for `SubscriptionProcessor._maybe_add_floor_comparison_value`, called directly with
    hand-built processed updates so that each path can be checked without real Snuba data.

    The floor is set on the in-memory detector without saving it, so that the tests aren't limited
    to floors the detector config schema accepts.
    """

    def setUp(self) -> None:
        super().setUp()
        self.detector.config = {
            "detection_type": AlertRuleDetectionType.PERCENT.value,
            "comparison_delta": 60 * 60,
            "floor": {"type": "error_count", "value": 10},
        }
        self.subscription_update = cast(
            QuerySubscriptionUpdate, self.build_subscription_update(self.sub, value=7)
        )
        self.timestamp = self.subscription_update["timestamp"]
        # The detector's query has a 1-minute time window
        self.time_window = timedelta(minutes=1)
        self.comparison_delta = timedelta(hours=1)

    def build_percent_update(
        self, baseline: float, current: float
    ) -> PercentDetectorProcessedSubscriptionUpdate:
        return PercentDetectorProcessedSubscriptionUpdate(
            entity="events",
            subscription_id="some-subscription-id",
            values={"value": (current / baseline) * 100, "current": current, "baseline": baseline},
            timestamp=self.timestamp,
        )

    def build_static_update(self, value: float) -> StaticDetectorProcessedSubscriptionUpdate:
        return StaticDetectorProcessedSubscriptionUpdate(
            entity="events",
            subscription_id="some-subscription-id",
            values={"value": value},
            timestamp=self.timestamp,
        )

    def add_floor_comparison_value(
        self,
        processed_update: MetricDetectorProcessedSubscriptionUpdate,
        flag_on: bool = True,
    ) -> None:
        processor = SubscriptionProcessor(self.sub, self.detector)
        with self.feature({"organizations:metric-detector-volume-floor": flag_on}):
            processor._maybe_add_floor_comparison_value(self.subscription_update, processed_update)

    @patch("sentry.incidents.subscription_processor.run_query_for_window")
    def test_increase_uses_current_value(self, mock_run_query: MagicMock) -> None:
        processed_update = self.build_percent_update(baseline=4, current=7)

        self.add_floor_comparison_value(processed_update)

        assert processed_update.values["floor_comparison_value"] == 7
        # The floor and the detector both use the `count()` aggregate, so no query is needed
        mock_run_query.assert_not_called()

    @patch("sentry.incidents.subscription_processor.run_query_for_window")
    def test_decrease_uses_baseline_value(self, mock_run_query: MagicMock) -> None:
        processed_update = self.build_percent_update(baseline=8, current=2)

        self.add_floor_comparison_value(processed_update)

        assert processed_update.values["floor_comparison_value"] == 8
        # The floor and the detector both use the `count()` aggregate, so no query is needed
        mock_run_query.assert_not_called()

    def test_no_change_uses_current_value(self) -> None:
        processed_update = self.build_percent_update(baseline=5, current=5)

        self.add_floor_comparison_value(processed_update)

        assert processed_update.values["floor_comparison_value"] == 5

    def test_no_floor(self) -> None:
        del self.detector.config["floor"]
        processed_update = self.build_percent_update(baseline=4, current=7)

        self.add_floor_comparison_value(processed_update)

        assert "floor_comparison_value" not in processed_update.values

    def test_flag_off(self) -> None:
        processed_update = self.build_percent_update(baseline=4, current=7)

        self.add_floor_comparison_value(processed_update, flag_on=False)

        assert "floor_comparison_value" not in processed_update.values

    @patch("sentry.incidents.subscription_processor.logger")
    def test_unrecognized_floor_type(self, mock_logger: MagicMock) -> None:
        self.detector.config["floor"]["type"] = "not_a_floor_type"
        processed_update = self.build_percent_update(baseline=4, current=7)

        self.add_floor_comparison_value(processed_update)

        assert "floor_comparison_value" not in processed_update.values
        mock_logger.warning.assert_called_once_with(
            "metric_detector.floor.unsupported",
            extra={
                "detector_id": self.detector.id,
                "floor_type": "not_a_floor_type",
                "dataset": Dataset.Events.value,
                "detection_type": AlertRuleDetectionType.PERCENT.value,
            },
        )

    @patch("sentry.incidents.subscription_processor.logger")
    def test_floor_type_unsupported_for_detector(self, mock_logger: MagicMock) -> None:
        # `error_count` floors are currently only supported on percent detectors
        self.detector.config = {
            "detection_type": AlertRuleDetectionType.STATIC.value,
            "floor": {"type": "error_count", "value": 10},
        }
        processed_update = self.build_static_update(7)

        self.add_floor_comparison_value(processed_update)

        assert "floor_comparison_value" not in processed_update.values
        mock_logger.warning.assert_called_once_with(
            "metric_detector.floor.unsupported",
            extra={
                "detector_id": self.detector.id,
                "floor_type": "error_count",
                "dataset": Dataset.Events.value,
                "detection_type": AlertRuleDetectionType.STATIC.value,
            },
        )

    @patch("sentry.incidents.subscription_processor.run_query_for_window", return_value=12.0)
    def test_floor_with_different_aggregate_queries_current_window_for_increase(
        self, mock_run_query: MagicMock
    ) -> None:
        self.get_snuba_query(self.detector).update(aggregate="count_unique(user)")
        processed_update = self.build_percent_update(baseline=4, current=7)

        self.add_floor_comparison_value(processed_update)

        assert processed_update.values["floor_comparison_value"] == 12.0
        mock_run_query.assert_called_once()
        call_kwargs = mock_run_query.call_args.kwargs
        assert call_kwargs["aggregate"] == "count()"
        assert call_kwargs["referrer"] == Referrer.SUBSCRIPTION_PROCESSOR_FLOOR_QUERY
        assert call_kwargs["window_start"] == self.timestamp - self.time_window
        assert call_kwargs["window_end"] == self.timestamp

    @patch("sentry.incidents.subscription_processor.run_query_for_window", return_value=12.0)
    def test_floor_with_different_aggregate_queries_baseline_window_for_decrease(
        self, mock_run_query: MagicMock
    ) -> None:
        self.get_snuba_query(self.detector).update(aggregate="count_unique(user)")
        processed_update = self.build_percent_update(baseline=8, current=2)

        self.add_floor_comparison_value(processed_update)

        assert processed_update.values["floor_comparison_value"] == 12.0
        mock_run_query.assert_called_once()
        call_kwargs = mock_run_query.call_args.kwargs
        assert call_kwargs["aggregate"] == "count()"
        assert call_kwargs["referrer"] == Referrer.SUBSCRIPTION_PROCESSOR_FLOOR_QUERY
        baseline_window_end = self.timestamp - self.comparison_delta
        assert call_kwargs["window_start"] == baseline_window_end - self.time_window
        assert call_kwargs["window_end"] == baseline_window_end

    @patch("sentry.incidents.subscription_processor.run_query_for_window", return_value=None)
    def test_failed_floor_query(self, mock_run_query: MagicMock) -> None:
        self.get_snuba_query(self.detector).update(aggregate="count_unique(user)")
        processed_update = self.build_percent_update(baseline=4, current=7)

        self.add_floor_comparison_value(processed_update)

        assert "floor_comparison_value" not in processed_update.values
        self.metrics.incr.assert_any_call("incidents.subscription_processor.floor_query_failed")


class ProcessUpdateUpsampledCountTest(ProcessUpdateBaseClass):
    """Test that upsampled_count() aggregate works correctly with sample weight data"""

    @cached_property
    def upsampled_detector(self) -> Detector:
        """Create a detector that uses upsampled_count() aggregate function"""
        detector = self.metric_detector
        snuba_query = self.get_snuba_query(detector)
        snuba_query.update(
            time_window=3600,
            aggregate="upsampled_count()",
            resolution=60,
        )
        snuba_query.save()

        DataCondition.objects.filter(condition_group=detector.workflow_condition_group).delete()
        self.set_up_data_conditions(
            detector=detector,
            threshold_type=Condition.GREATER,
            critical_threshold=20,
            resolve_threshold=10,
        )
        return detector

    def setUp(self) -> None:
        super().setUp()
        self.detector = self.upsampled_detector

    def build_upsampled_subscription_update(
        self,
        subscription: QuerySubscription,
        upsampled_count: float = 1.0,
        time_delta: timedelta | None = None,
    ) -> QuerySubscriptionUpdate:
        """Build a subscription update that simulates upsampled_count() query results"""
        if time_delta is not None:
            timestamp = timezone.now() + time_delta
        else:
            timestamp = timezone.now()
        timestamp = timestamp.replace(microsecond=0)

        # Create subscription update with the aggregation value
        subscription_update: QuerySubscriptionUpdate = {
            "subscription_id": (
                str(subscription.subscription_id) if subscription else str(uuid4().hex)
            ),
            "values": {"data": [{"upsampled_count": upsampled_count}]},
            "timestamp": timestamp,
            "entity": EntityKey.Events.value,
        }
        return subscription_update

    def send_upsampled_update(
        self, upsampled_count: float, time_delta: timedelta | None = None
    ) -> None:
        """Send a subscription update simulating upsampled_count() query results"""
        if time_delta is None:
            time_delta = timedelta()

        message = self.build_upsampled_subscription_update(
            self.sub, upsampled_count=upsampled_count, time_delta=time_delta
        )
        with (
            self.feature("organizations:performance-view"),
        ):
            SubscriptionProcessor.process(self.sub, message)

    def test_upsampled_count_no_detector_below_threshold(self) -> None:
        """Test that the detector is not triggered when upsampled count is below threshold"""
        # Send update with upsampled_count below threshold (1 < 20)
        self.send_upsampled_update(upsampled_count=1.0)

        # Verify detector was not triggered (1 < 20 threshold)
        assert self.get_detector_state(self.upsampled_detector) == DetectorPriorityLevel.OK

    def test_upsampled_count_detector_above_threshold(self) -> None:
        """Test that detector is triggered when upsampled count exceeds threshold"""
        # Send update with upsampled_count above threshold (30 > 20)
        self.send_upsampled_update(upsampled_count=30.0)

        # Verify detector was triggered (30 > 20 threshold)
        assert self.get_detector_state(self.upsampled_detector) == DetectorPriorityLevel.HIGH

    def test_upsampled_count_detector_and_resolve(self) -> None:
        """Test detector triggering and resolving with upsampled count"""
        # First, trigger the detector with high upsampled_count
        self.send_upsampled_update(upsampled_count=30.0)
        assert self.get_detector_state(self.upsampled_detector) == DetectorPriorityLevel.HIGH

        # Then resolve it with low upsampled_count (below resolve threshold of 10)
        self.send_upsampled_update(upsampled_count=5.0, time_delta=timedelta(minutes=1))
        assert self.get_detector_state(self.upsampled_detector) == DetectorPriorityLevel.OK


class MetricsCrashRateDetectorProcessUpdateTest(ProcessUpdateBaseClass, BaseMetricsTestCase):
    @pytest.fixture(autouse=True)
    def _setup_metrics_patcher(self) -> Iterator[None]:
        with patch("sentry.snuba.entity_subscription.metrics") as self.entity_subscription_metrics:
            yield

    @cached_property
    def crash_rate_detector(self) -> Detector:
        detector = self.metric_detector
        DataCondition.objects.filter(condition_group=detector.workflow_condition_group).delete()
        self.set_up_data_conditions(
            detector=detector,
            threshold_type=Condition.LESS,
            critical_threshold=80,
            warning_threshold=90,
        )
        snuba_query = self.get_snuba_query(detector)
        snuba_query.update(
            type=SnubaQuery.Type.CRASH_RATE.value,
            time_window=3600,
            dataset=Dataset.Metrics.value,
            aggregate="percentage(sessions_crashed, sessions) AS _crash_rate_alert_aggregate",
            resolution=60,
        )
        snuba_query.save()
        return detector

    def setUp(self) -> None:
        super().setUp()
        self.detector = self.crash_rate_detector

        for status in ["exited", "crashed"]:
            self.store_session(
                self.build_session(
                    status=status,
                )
            )

    def send_crash_rate_detector_update(
        self,
        value: float | None,
        subscription: QuerySubscription,
        time_delta: timedelta | None = None,
        count: object = EMPTY,
    ) -> None:
        if time_delta is None:
            time_delta = timedelta()

        timestamp = timezone.now() + time_delta
        timestamp = timestamp.replace(microsecond=0)

        with (
            self.feature("organizations:performance-view"),
            self.capture_on_commit_callbacks(execute=True),
        ):
            if value is None:
                numerator, denominator = 0, 0
            else:
                if count is EMPTY:
                    numerator, denominator = value.as_integer_ratio()
                else:
                    denominator = cast(int, count)
                    numerator = int(value * denominator)
            SubscriptionProcessor.process(
                subscription,
                {
                    "entity": "entity",
                    "subscription_id": (
                        cast(str, subscription.subscription_id) if subscription else uuid4().hex
                    ),
                    "values": {
                        "data": [
                            {
                                "project_id": 8,
                                "count": denominator,
                                "crashed": numerator,
                            },
                        ]
                    },
                    "timestamp": timestamp,
                },
            )

    def test_crash_rate_detector_for_sessions_with_auto_resolve_critical(self) -> None:
        """
        Test that ensures that a detector is triggered when `crash_free_percentage` falls
        below the critical threshold and then is resolved once `crash_free_percentage` goes above
        the threshold (when no resolve_threshold is set)
        """

        # Send critical Update
        update_value = (1 - self.critical_threshold / 100) + 0.05
        self.send_crash_rate_detector_update(
            value=update_value,
            time_delta=timedelta(minutes=-2),
            subscription=self.sub,
        )
        assert self.get_detector_state(self.detector) == DetectorPriorityLevel.HIGH

        # Send resolve update
        update_value = (1 - self.warning_threshold / 100) - 0.05
        self.send_crash_rate_detector_update(
            value=update_value,
            time_delta=timedelta(minutes=-1),
            subscription=self.sub,
        )
        assert self.get_detector_state(self.detector) == DetectorPriorityLevel.OK

    def test_percent_crash_rate_detector(self) -> None:
        # Crash-rate detectors stored as percent are evaluated as static, but get dummy `current`
        # and `baseline` values (see `_create_data_packet`)
        self.detector.update(
            config={
                "detection_type": AlertRuleDetectionType.PERCENT.value,
                "comparison_delta": 3600,
            }
        )

        with patch(
            "sentry.incidents.subscription_processor.process_data_packet",
            wraps=process_data_packet,
        ) as mock_process_data_packet:
            # 1 crash in 4 sessions, so a crash-free rate of 75%
            self.send_crash_rate_detector_update(
                value=0.25, time_delta=timedelta(minutes=-2), subscription=self.sub
            )

        data_packet: PercentDetectorDataPacket = mock_process_data_packet.call_args.args[0]
        assert type(data_packet.packet) is PercentDetectorProcessedSubscriptionUpdate
        assert data_packet.packet.values == {"value": 75.0, "current": -1, "baseline": -1}
        # The crash-free rate is compared to the thresholds directly: 75 < 80
        assert self.get_detector_state(self.detector) == DetectorPriorityLevel.HIGH

    @with_feature("organizations:anomaly-detection-alerts")
    @override_settings(SEER_API_SHARED_SECRET="viewer-context-test-secret")
    @patch(
        "sentry.seer.anomaly_detection.get_anomaly_data.SEER_ANOMALY_DETECTION_CONNECTION_POOL.urlopen"
    )
    def test_dynamic_crash_rate_detector_for_sessions_with_auto_resolve_critical(
        self, mock_seer_request: MagicMock
    ) -> None:
        """
        Test that ensures that a dynamic critical monitor is triggered when `crash_free_percentage` falls
        below the critical threshold and then is resolved once `crash_free_percentage` goes above
        the threshold (when no resolve_threshold is set)
        """

        # update the detector to be dynamic
        detector = self.crash_rate_detector
        detector.update(config={"detection_type": "dynamic"})
        detector.save()

        critical_detector_trigger = DataCondition.objects.get(
            condition_group=detector.workflow_condition_group,
            condition_result=DetectorPriorityLevel.HIGH,
        )
        critical_detector_trigger.update(
            type=Condition.ANOMALY_DETECTION,
            comparison={
                "sensitivity": AnomalyDetectionSensitivity.MEDIUM,
                "seasonality": AnomalyDetectionSeasonality.AUTO,
                "threshold_type": AnomalyDetectionThresholdType.ABOVE_AND_BELOW,
            },
        )
        critical_detector_trigger.save()
        snuba_query = self.get_snuba_query(detector)
        snuba_query.update(time_window=15 * 60)
        snuba_query.save()

        update_value = 1 - 10 / 100
        # send critical update
        seer_return_value: DetectAnomaliesResponse = {
            "success": True,
            "timeseries": [
                {
                    "anomaly": {
                        "anomaly_score": 0.7,
                        "anomaly_type": AnomalyType.HIGH_CONFIDENCE.value,
                    },
                    "timestamp": 1,
                    "value": update_value,
                }
            ],
        }

        mock_seer_request.return_value = HTTPResponse(orjson.dumps(seer_return_value), status=200)
        self.send_crash_rate_detector_update(
            value=update_value,
            time_delta=timedelta(minutes=-2),
            subscription=self.sub,
        )
        assert mock_seer_request.call_count == 1
        assert self.get_detector_state(detector) == DetectorPriorityLevel.HIGH

        # resolve the detector
        seer_return_value2: DetectAnomaliesResponse = {
            "success": True,
            "timeseries": [
                {
                    "anomaly": {
                        "anomaly_score": 0.2,
                        "anomaly_type": AnomalyType.NONE.value,
                    },
                    "timestamp": 1,
                    "value": 5,
                }
            ],
        }
        mock_seer_request.return_value = HTTPResponse(orjson.dumps(seer_return_value2), status=200)
        update_value = (1 - 0 / 100) - 0.05
        self.send_crash_rate_detector_update(
            value=update_value,
            time_delta=timedelta(minutes=-1),
            subscription=self.sub,
        )
        assert mock_seer_request.call_count == 2
        assert self.get_detector_state(detector) == DetectorPriorityLevel.OK

    def test_crash_rate_detector_for_sessions_with_auto_resolve_warning(self) -> None:
        """
        Test that ensures that a detector is triggered when `crash_free_percentage` falls
        below the warning data condition threshold and then is resolved once `crash_free_percentage` goes above
        the threshold (when no resolve_threshold is set)
        """

        # Send warning update
        update_value = (1 - self.warning_threshold / 100) + 0.05
        self.send_crash_rate_detector_update(
            value=update_value,
            time_delta=timedelta(minutes=-3),
            subscription=self.sub,
        )

        assert self.get_detector_state(self.detector) == DetectorPriorityLevel.MEDIUM

        update_value = (1 - self.warning_threshold / 100) - 0.05
        self.send_crash_rate_detector_update(
            value=update_value,
            time_delta=timedelta(minutes=-1),
            subscription=self.sub,
        )
        assert self.get_detector_state(self.detector) == DetectorPriorityLevel.OK

    def test_crash_rate_detector_for_sessions_with_critical_warning_then_resolved(self) -> None:
        """
        Test the behavior going from critical status to warning status to resolved
        for crash rate monitors
        """

        # Send Critical Update
        update_value = (1 - self.critical_threshold / 100) + 0.05
        self.send_crash_rate_detector_update(
            value=update_value,
            time_delta=timedelta(minutes=-10),
            subscription=self.sub,
        )
        assert self.get_detector_state(self.detector) == DetectorPriorityLevel.HIGH

        # Send Warning Update
        update_value = (1 - self.warning_threshold / 100) + 0.05
        self.send_crash_rate_detector_update(
            value=update_value,
            time_delta=timedelta(minutes=-3),
            subscription=self.sub,
        )
        assert self.get_detector_state(self.detector) == DetectorPriorityLevel.MEDIUM

        # Send update higher than warning threshold
        update_value = (1 - self.warning_threshold / 100) - 0.05
        self.send_crash_rate_detector_update(
            value=update_value,
            time_delta=timedelta(minutes=-1),
            subscription=self.sub,
        )
        assert self.get_detector_state(self.detector) == DetectorPriorityLevel.OK

    def test_crash_rate_detector_for_sessions_with_triggers_lower_than_resolve_threshold(
        self,
    ) -> None:
        """
        Test that ensures that when `crash_rate_percentage` goes above the warning threshold but
        lower than the resolve threshold, detector is not resolved
        """
        self.update_threshold(self.detector, DetectorPriorityLevel.OK, 95)

        # Send Critical Update
        update_value = (1 - self.critical_threshold / 100) + 0.05
        self.send_crash_rate_detector_update(
            value=update_value,
            time_delta=timedelta(minutes=-10),
            subscription=self.sub,
        )
        assert self.get_detector_state(self.detector) == DetectorPriorityLevel.HIGH

        # Send Warning Update
        update_value = (1 - self.warning_threshold / 100) + 0.05
        self.send_crash_rate_detector_update(
            value=update_value,
            time_delta=timedelta(minutes=-3),
            subscription=self.sub,
        )
        assert self.get_detector_state(self.detector) == DetectorPriorityLevel.MEDIUM

        # Send update higher than warning threshold but lower than resolve threshold
        update_value = (1 - self.warning_threshold / 100) - 0.04

        self.send_crash_rate_detector_update(
            value=update_value,
            time_delta=timedelta(minutes=-1),
            subscription=self.sub,
        )
        assert self.get_detector_state(self.detector) == DetectorPriorityLevel.MEDIUM

    def test_crash_rate_detector_for_sessions_with_no_sessions_data(self) -> None:
        """
        Test that ensures we skip the crash rate detector processing if we have no sessions data
        """

        self.send_crash_rate_detector_update(
            value=None,
            subscription=self.sub,
        )
        self.metrics.incr.assert_has_calls(
            [
                call("incidents.alert_rules.ignore_update_no_session_data"),
                call("incidents.alert_rules.skipping_update_invalid_aggregation_value"),
            ]
        )

    @patch("sentry.incidents.subscription_processor.CRASH_RATE_ALERT_MINIMUM_THRESHOLD", 30)
    def test_crash_rate_detector_when_session_count_is_lower_than_minimum_threshold(self) -> None:
        # Send Critical Update
        update_value = (1 - self.critical_threshold / 100) + 0.05
        self.send_crash_rate_detector_update(
            value=update_value,
            count=10,
            time_delta=timedelta(minutes=-10),
            subscription=self.sub,
        )
        assert self.get_detector_state(self.detector) == DetectorPriorityLevel.OK
        self.metrics.incr.assert_has_calls(
            [
                call("incidents.alert_rules.ignore_update_count_lower_than_min_threshold"),
                call("incidents.alert_rules.skipping_update_invalid_aggregation_value"),
            ]
        )

    @patch("sentry.incidents.subscription_processor.CRASH_RATE_ALERT_MINIMUM_THRESHOLD", 30)
    def test_crash_rate_detector_when_session_count_is_higher_than_minimum_threshold(self) -> None:
        # Send Critical Update
        update_value = (1 - self.critical_threshold / 100) + 0.05
        self.send_crash_rate_detector_update(
            value=update_value,
            count=31,
            time_delta=timedelta(minutes=-10),
            subscription=self.sub,
        )
        assert self.get_detector_state(self.detector) == DetectorPriorityLevel.HIGH

    def test_multiple_threshold_trigger_is_reset_when_no_sessions_data(self) -> None:
        update_value = (1 - self.critical_threshold / 100) + 0.05
        self.send_crash_rate_detector_update(
            value=update_value,
            time_delta=timedelta(minutes=-2),
            subscription=self.sub,
        )
        assert self.get_detector_state(self.detector) == DetectorPriorityLevel.HIGH

        self.send_crash_rate_detector_update(
            value=None,
            time_delta=timedelta(minutes=-1),
            subscription=self.sub,
        )
        self.metrics.incr.assert_has_calls(
            [
                call("incidents.alert_rules.ignore_update_no_session_data"),
                call("incidents.alert_rules.skipping_update_invalid_aggregation_value"),
            ]
        )
        assert self.get_detector_state(self.detector) == DetectorPriorityLevel.HIGH

    @patch("sentry.incidents.subscription_processor.CRASH_RATE_ALERT_MINIMUM_THRESHOLD", 30)
    def test_multiple_threshold_trigger_is_reset_when_count_is_lower_than_min_threshold(
        self,
    ) -> None:
        update_value = (1 - self.critical_threshold / 100) + 0.05
        subscription = self.sub

        self.send_crash_rate_detector_update(
            value=update_value,
            time_delta=timedelta(minutes=-2),
            subscription=subscription,
        )
        assert self.get_detector_state(self.detector) == DetectorPriorityLevel.HIGH

        self.send_crash_rate_detector_update(
            value=update_value,
            count=1,
            time_delta=timedelta(minutes=-1),
            subscription=subscription,
        )
        self.metrics.incr.assert_has_calls(
            [
                call("incidents.alert_rules.ignore_update_count_lower_than_min_threshold"),
                call("incidents.alert_rules.skipping_update_invalid_aggregation_value"),
            ]
        )
        assert self.get_detector_state(self.detector) == DetectorPriorityLevel.HIGH

    def test_ensure_case_when_no_metrics_index_not_found_is_handled_gracefully(self) -> None:
        SubscriptionProcessor.process(
            self.sub,
            {
                "entity": "entity",
                "subscription_id": cast(str, self.sub.subscription_id),
                "values": {
                    # 1001 is a random int that doesn't map to anything in the indexer
                    "data": [
                        {
                            resolve_tag_key(
                                UseCaseKey.RELEASE_HEALTH,
                                self.organization.id,
                                "session.status",
                            ): 1001
                        }
                    ]
                },
                "timestamp": timezone.now(),
            },
        )
        assert self.get_detector_state(self.detector) == DetectorPriorityLevel.OK
        self.metrics.incr.assert_has_calls(
            [
                call("incidents.alert_rules.ignore_update_no_session_data"),
                call("incidents.alert_rules.skipping_update_invalid_aggregation_value"),
            ]
        )
