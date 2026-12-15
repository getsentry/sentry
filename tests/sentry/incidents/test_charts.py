import datetime
from collections.abc import Collection
from typing import Any
from unittest.mock import MagicMock, patch

from django.utils import timezone
from django.utils.dateparse import parse_datetime

from sentry.api.client import ApiError
from sentry.charts.types import ChartType
from sentry.constants import ObjectStatus
from sentry.incidents.charts import (
    CRASH_FREE_SESSIONS,
    LatestEvaluation,
    build_metric_alert_chart,
    fetch_metric_issue_open_periods,
    incident_date_range,
)
from sentry.incidents.grouptype import MetricIssue
from sentry.incidents.models.alert_rule import AlertRuleDetectionType, AlertRuleThresholdType
from sentry.incidents.typings.metric_detector import AlertContext, OpenPeriodContext
from sentry.incidents.utils.constants import INCIDENTS_SNUBA_SUBSCRIPTION_TYPE
from sentry.incidents.utils.process_update_helpers import calculate_event_date_from_update_date
from sentry.models.groupopenperiod import GroupOpenPeriod
from sentry.models.groupopenperiodactivity import GroupOpenPeriodActivity, OpenPeriodActivityType
from sentry.seer.anomaly_detection.types import AnomalyDetectionThresholdType
from sentry.snuba.dataset import Dataset
from sentry.snuba.models import ExtrapolationMode, SnubaQuery, SnubaQueryEventType
from sentry.snuba.subscriptions import create_snuba_query, create_snuba_subscription
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.datetime import freeze_time
from sentry.types.group import PriorityLevel
from sentry.viewer_context import (
    Actor,
    ActorType,
    ViewerContext,
    get_viewer_context,
    viewer_context_scope,
)
from sentry.workflow_engine.models import Detector, DetectorGroup
from tests.sentry.incidents.utils.test_metric_issue_base import BaseMetricIssueTest

now = "2022-05-16T20:00:00"
frozen_time = f"{now}Z"


def must_parse_datetime(s: str) -> datetime.datetime:
    ret = parse_datetime(s)
    assert ret is not None
    return ret


ALERT_CONTEXT = AlertContext(
    name="Test Alert",
    action_identifier_id=1,
    threshold_type=AlertRuleThresholdType.ABOVE,
    detection_type=AlertRuleDetectionType.STATIC,
    comparison_delta=None,
    sensitivity=None,
    alert_threshold=None,
    resolve_threshold=None,
)

PERCENT_CHANGE_ALERT_CONTEXT = AlertContext(
    name="Test Alert",
    action_identifier_id=1,
    threshold_type=AlertRuleThresholdType.ABOVE,
    detection_type=AlertRuleDetectionType.PERCENT,
    comparison_delta=86400,
    sensitivity=None,
    alert_threshold=None,
    resolve_threshold=None,
)

ANOMALY_DETECTION_ALERT_CONTEXT = AlertContext(
    name="Test Alert",
    action_identifier_id=1,
    threshold_type=AnomalyDetectionThresholdType.ABOVE,
    detection_type=AlertRuleDetectionType.DYNAMIC,
    comparison_delta=None,
    sensitivity="low",
    alert_threshold=None,
    resolve_threshold=None,
)


LATEST_EVALUATION = LatestEvaluation(
    window_end=datetime.datetime(2022, 5, 16, 20, 3, tzinfo=datetime.UTC),
    value=42.0,
)


class IncidentDateRangeTest(TestCase):
    @freeze_time(frozen_time)
    def test_use_current_date_for_active_incident(self) -> None:
        open_period_context = OpenPeriodContext(
            id=1, date_started=must_parse_datetime("2022-05-16T18:55:00Z"), date_closed=None
        )
        assert incident_date_range(
            60, open_period_context.date_started, open_period_context.date_closed
        ) == {
            "start": "2022-05-16T17:40:00",
            "end": now,
        }

    @freeze_time(frozen_time)
    def test_use_current_date_for_recently_closed_alert(self) -> None:
        open_period_context = OpenPeriodContext(
            id=1,
            date_started=must_parse_datetime("2022-05-16T18:55:00Z"),
            date_closed=must_parse_datetime("2022-05-16T18:57:00Z"),
        )
        assert incident_date_range(
            60, open_period_context.date_started, open_period_context.date_closed
        ) == {
            "start": "2022-05-16T17:40:00",
            "end": now,
        }

    @freeze_time(frozen_time)
    def test_use_a_past_date_for_an_older_alert(self) -> None:
        #  Incident is from over a week ago
        open_period_context = OpenPeriodContext(
            id=1,
            date_started=must_parse_datetime("2022-05-04T18:55:00Z"),
            date_closed=must_parse_datetime("2022-05-04T18:57:00Z"),
        )
        assert incident_date_range(
            60, open_period_context.date_started, open_period_context.date_closed
        ) == {
            "start": "2022-05-04T17:40:00",
            "end": "2022-05-04T20:12:00",
        }

    @freeze_time(frozen_time)
    def test_large_time_windows(self) -> None:
        open_period_context = OpenPeriodContext(
            id=1,
            date_started=must_parse_datetime("2022-04-20T20:28:00Z"),
            date_closed=None,
        )
        one_day = 1440 * 60
        assert incident_date_range(
            one_day, open_period_context.date_started, open_period_context.date_closed
        ) == {
            "start": "2022-02-04T20:28:00",
            "end": now,
        }


class BuildMetricAlertChartTest(TestCase):
    def create_eap_snuba_query(
        self,
        query: str,
        aggregate: str,
        event_types: Collection[SnubaQueryEventType.EventType] = (),
    ) -> SnubaQuery:
        snuba_query = create_snuba_query(
            query_type=SnubaQuery.Type.PERFORMANCE,
            dataset=Dataset.EventsAnalyticsPlatform,
            query=query,
            aggregate=aggregate,
            time_window=datetime.timedelta(minutes=10),
            resolution=datetime.timedelta(minutes=1),
            environment=None,
            event_types=event_types,
        )
        create_snuba_subscription(
            project=self.project,
            subscription_type=INCIDENTS_SNUBA_SUBSCRIPTION_TYPE,
            snuba_query=snuba_query,
        )
        return snuba_query

    def create_crash_free_snuba_query(self) -> SnubaQuery:
        snuba_query = create_snuba_query(
            query_type=SnubaQuery.Type.CRASH_RATE,
            dataset=Dataset.Metrics,
            query="",
            aggregate=CRASH_FREE_SESSIONS,
            time_window=datetime.timedelta(minutes=60),
            resolution=datetime.timedelta(minutes=1),
            environment=None,
        )

        create_snuba_subscription(
            project=self.project,
            subscription_type=INCIDENTS_SNUBA_SUBSCRIPTION_TYPE,
            snuba_query=snuba_query,
        )

        return snuba_query

    @patch("sentry.charts.backend.generate_chart", return_value="chart-url")
    @patch("sentry.incidents.charts.client.get")
    def test_eap_alert(self, mock_client_get: MagicMock, mock_generate_chart: MagicMock) -> None:
        mock_client_get.return_value.data = {"data": []}
        snuba_query = self.create_eap_snuba_query(
            query="span.op:pageload",
            aggregate="apdex(span.duration, 8000)",
        )
        open_period_context = OpenPeriodContext(
            id=1, date_started=timezone.now() - datetime.timedelta(minutes=2)
        )

        url = build_metric_alert_chart(
            self.organization,
            alert_context=ALERT_CONTEXT,
            snuba_query=snuba_query,
            open_period_context=open_period_context,
        )

        assert url == "chart-url"
        mock_client_get.assert_called()
        mock_generate_chart.assert_called()
        assert mock_client_get.call_args[1]["params"]["dataset"] == "spans"
        assert mock_client_get.call_args[1]["params"]["query"] == "span.op:pageload"

    @patch("sentry.charts.backend.generate_chart", return_value="chart-url")
    @patch("sentry.incidents.charts.client.get")
    def test_eap_log_alert(
        self, mock_client_get: MagicMock, mock_generate_chart: MagicMock
    ) -> None:
        from sentry.notifications.notification_action.metric_alert_registry.handlers.utils import (
            get_detector_serializer,
        )

        mock_client_get.return_value.data = {"data": []}
        snuba_query = self.create_eap_snuba_query(
            query="severity:error",
            aggregate="count()",
            event_types=[SnubaQueryEventType.EventType.TRACE_ITEM_LOG],
        )
        open_period_context = OpenPeriodContext(
            id=1, date_started=timezone.now() - datetime.timedelta(minutes=2)
        )

        detector = self.create_detector(project=self.project)

        url = build_metric_alert_chart(
            self.organization,
            alert_context=ALERT_CONTEXT,
            snuba_query=snuba_query,
            open_period_context=open_period_context,
            detector_serialized_response=get_detector_serializer(detector),
        )

        assert url == "chart-url"
        mock_client_get.assert_called()
        mock_generate_chart.assert_called()
        assert mock_client_get.call_args[1]["params"]["dataset"] == "logs"

    @patch("sentry.charts.backend.generate_chart", return_value="chart-url")
    @patch("sentry.incidents.charts.client.get")
    def test_eap_trace_metric_alert(
        self, mock_client_get: MagicMock, mock_generate_chart: MagicMock
    ) -> None:
        mock_client_get.return_value.data = {"data": []}
        snuba_query = self.create_eap_snuba_query(
            query="",
            aggregate="count(span.duration)",
            event_types=[SnubaQueryEventType.EventType.TRACE_ITEM_METRIC],
        )
        open_period_context = OpenPeriodContext(
            id=1, date_started=timezone.now() - datetime.timedelta(minutes=2)
        )

        url = build_metric_alert_chart(
            self.organization,
            alert_context=ALERT_CONTEXT,
            snuba_query=snuba_query,
            open_period_context=open_period_context,
        )

        assert url == "chart-url"
        mock_client_get.assert_called()
        mock_generate_chart.assert_called()
        assert mock_client_get.call_args[1]["params"]["dataset"] == "tracemetrics"

    @patch("sentry.charts.backend.generate_chart", return_value="chart-url")
    @patch("sentry.incidents.charts.client.get")
    def test_eap_trace_metric_equation_alert(
        self, mock_client_get: MagicMock, mock_generate_chart: MagicMock
    ) -> None:
        mock_client_get.return_value.data = {"data": []}
        equation = "equation|count(value,failures,counter,-) / count(value,queries,counter,-)"
        snuba_query = self.create_eap_snuba_query(
            query="",
            aggregate=equation,
            event_types=[SnubaQueryEventType.EventType.TRACE_ITEM_METRIC],
        )
        open_period_context = OpenPeriodContext(
            id=1, date_started=timezone.now() - datetime.timedelta(minutes=2)
        )

        url = build_metric_alert_chart(
            self.organization,
            alert_context=ALERT_CONTEXT,
            snuba_query=snuba_query,
            open_period_context=open_period_context,
        )

        assert url == "chart-url"
        mock_generate_chart.assert_called()
        assert mock_client_get.call_args[1]["params"]["yAxis"] == equation

    @patch("sentry.charts.backend.generate_chart", return_value="chart-url")
    @patch("sentry.incidents.charts.client.get")
    def test_renders_standard_chart_without_higher_resolution_flag(
        self, mock_client_get: MagicMock, mock_generate_chart: MagicMock
    ) -> None:
        mock_client_get.return_value.data = {"data": []}

        snuba_query = self.create_eap_snuba_query(
            query="span.op:pageload",
            aggregate="apdex(span.duration, 8000)",
        )

        build_metric_alert_chart(
            self.organization,
            alert_context=ALERT_CONTEXT,
            snuba_query=snuba_query,
        )

        assert mock_generate_chart.call_args.args[0] == ChartType.SLACK_METRIC_DETECTOR_EVENTS

    @patch("sentry.charts.backend.generate_chart", return_value="chart-url")
    @patch("sentry.incidents.charts.client.get")
    def test_renders_higher_resolution_chart_with_flag(
        self, mock_client_get: MagicMock, mock_generate_chart: MagicMock
    ) -> None:
        mock_client_get.return_value.data = {"data": []}

        snuba_query = self.create_eap_snuba_query(
            query="span.op:pageload",
            aggregate="apdex(span.duration, 8000)",
        )

        with self.feature("organizations:higher-resolution-metric-monitor-chart"):
            build_metric_alert_chart(
                self.organization,
                alert_context=ALERT_CONTEXT,
                snuba_query=snuba_query,
            )

        assert (
            mock_generate_chart.call_args.args[0]
            == ChartType.SLACK_METRIC_DETECTOR_HIGHER_RESOLUTION_EVENTS
        )

    @patch("sentry.charts.backend.generate_chart", return_value="chart-url")
    @patch("sentry.incidents.charts.client.get")
    def test_renders_higher_resolution_crash_free_chart_with_flag(
        self, mock_client_get: MagicMock, mock_generate_chart: MagicMock
    ) -> None:
        mock_client_get.return_value.data = {"groups": []}

        snuba_query = self.create_crash_free_snuba_query()

        with self.feature("organizations:higher-resolution-metric-monitor-chart"):
            build_metric_alert_chart(
                self.organization,
                alert_context=ALERT_CONTEXT,
                snuba_query=snuba_query,
            )

        assert (
            mock_generate_chart.call_args.args[0]
            == ChartType.SLACK_METRIC_DETECTOR_HIGHER_RESOLUTION_SESSIONS
        )

    @patch("sentry.charts.backend.generate_chart", return_value="chart-url")
    @patch("sentry.incidents.charts.client.get")
    def test_sends_comparison_series_for_percent_change_monitor_with_flag(
        self, mock_client_get: MagicMock, mock_generate_chart: MagicMock
    ) -> None:
        mock_client_get.return_value.data = {
            "data": [[1652731200, [{"count": 12, "comparisonCount": 8}]]]
        }

        snuba_query = self.create_eap_snuba_query(
            query="span.op:pageload",
            aggregate="count(span.duration)",
        )

        with self.feature("organizations:higher-resolution-metric-monitor-chart"):
            build_metric_alert_chart(
                self.organization,
                alert_context=PERCENT_CHANGE_ALERT_CONTEXT,
                snuba_query=snuba_query,
            )

        chart_data = mock_generate_chart.call_args.args[1]

        assert mock_client_get.call_args[1]["params"]["comparisonDelta"] == "86400"

        assert chart_data["timeseriesData"][0]["data"] == [{"name": 1652731200000, "value": 12.0}]

        assert chart_data["comparisonTimeseriesData"][0]["data"] == [
            {"name": 1652731200000, "value": 8.0}
        ]

    @patch("sentry.charts.backend.generate_chart", return_value="chart-url")
    @patch("sentry.incidents.charts.client.get")
    def test_sends_no_comparison_series_when_comparison_request_fails(
        self, mock_client_get: MagicMock, mock_generate_chart: MagicMock
    ) -> None:
        open_periods_response = MagicMock(data=[])

        rejected_comparison = ApiError(
            400, {"detail": "Comparison period is outside your retention window"}
        )

        events_stats_response = MagicMock(data={"data": [[1652731200, [{"count": 12}]]]})

        mock_client_get.side_effect = [
            open_periods_response,
            rejected_comparison,
            events_stats_response,
        ]

        snuba_query = self.create_eap_snuba_query(
            query="span.op:pageload",
            aggregate="count(span.duration)",
        )

        with self.feature("organizations:higher-resolution-metric-monitor-chart"):
            url = build_metric_alert_chart(
                self.organization,
                alert_context=PERCENT_CHANGE_ALERT_CONTEXT,
                snuba_query=snuba_query,
            )

        comparison_request, retried_request = mock_client_get.call_args_list[1:]

        chart_data = mock_generate_chart.call_args.args[1]

        assert url == "chart-url"

        assert comparison_request[1]["params"]["comparisonDelta"] == "86400"

        assert "comparisonDelta" not in retried_request[1]["params"]

        assert chart_data["timeseriesData"][0]["data"] == [{"name": 1652731200000, "value": 12.0}]

        assert "comparisonTimeseriesData" not in chart_data

    @patch("sentry.charts.backend.generate_chart", return_value="chart-url")
    @patch("sentry.incidents.charts.client.get")
    def test_sends_no_comparison_series_for_percent_change_monitor_without_flag(
        self, mock_client_get: MagicMock, mock_generate_chart: MagicMock
    ) -> None:
        mock_client_get.return_value.data = {"data": [[1652731200, [{"count": 12}]]]}

        snuba_query = self.create_eap_snuba_query(
            query="span.op:pageload",
            aggregate="count(span.duration)",
        )

        build_metric_alert_chart(
            self.organization,
            alert_context=PERCENT_CHANGE_ALERT_CONTEXT,
            snuba_query=snuba_query,
        )

        chart_data = mock_generate_chart.call_args.args[1]

        assert "comparisonDelta" not in mock_client_get.call_args[1]["params"]

        assert chart_data["timeseriesData"][0]["data"] == [{"name": 1652731200000, "value": 12.0}]

        assert "comparisonTimeseriesData" not in chart_data

    @patch("sentry.charts.backend.generate_chart", return_value="chart-url")
    @patch("sentry.incidents.charts.client.get")
    def test_sends_no_comparison_series_for_static_monitor_with_flag(
        self, mock_client_get: MagicMock, mock_generate_chart: MagicMock
    ) -> None:
        mock_client_get.return_value.data = {"data": [[1652731200, [{"count": 12}]]]}

        snuba_query = self.create_eap_snuba_query(
            query="span.op:pageload",
            aggregate="count(span.duration)",
        )

        with self.feature("organizations:higher-resolution-metric-monitor-chart"):
            build_metric_alert_chart(
                self.organization,
                alert_context=ALERT_CONTEXT,
                snuba_query=snuba_query,
            )

        chart_data = mock_generate_chart.call_args.args[1]

        assert "comparisonDelta" not in mock_client_get.call_args[1]["params"]

        assert "comparisonTimeseriesData" not in chart_data

    @patch("sentry.charts.backend.generate_chart", return_value="chart-url")
    @patch("sentry.incidents.charts.client.get")
    def test_drops_the_partial_last_bucket_with_flag(
        self, mock_client_get: MagicMock, mock_generate_chart: MagicMock
    ) -> None:
        mock_client_get.return_value.data = {
            "data": [
                [1652730600, [{"count": 12}]],
                [1652731200, [{"count": 3}]],
            ]
        }

        snuba_query = self.create_eap_snuba_query(
            query="span.op:pageload",
            aggregate="count(span.duration)",
        )

        with self.feature("organizations:higher-resolution-metric-monitor-chart"):
            build_metric_alert_chart(
                self.organization,
                alert_context=ALERT_CONTEXT,
                snuba_query=snuba_query,
                start="2022-05-16T10:00:00",
                end="2022-05-16T20:05:00",
            )

        chart_data = mock_generate_chart.call_args.args[1]

        assert chart_data["timeseriesData"][0]["data"] == [{"name": 1652730600000, "value": 12.0}]

    @patch("sentry.charts.backend.generate_chart", return_value="chart-url")
    @patch("sentry.incidents.charts.client.get")
    def test_keeps_a_bucket_that_ends_with_the_chart_with_flag(
        self, mock_client_get: MagicMock, mock_generate_chart: MagicMock
    ) -> None:
        mock_client_get.return_value.data = {
            "data": [
                [1652730600, [{"count": 12}]],
                [1652731200, [{"count": 3}]],
            ]
        }

        snuba_query = self.create_eap_snuba_query(
            query="span.op:pageload",
            aggregate="count(span.duration)",
        )

        with self.feature("organizations:higher-resolution-metric-monitor-chart"):
            build_metric_alert_chart(
                self.organization,
                alert_context=ALERT_CONTEXT,
                snuba_query=snuba_query,
                start="2022-05-16T10:00:00",
                end="2022-05-16T20:10:00",
            )

        chart_data = mock_generate_chart.call_args.args[1]

        assert chart_data["timeseriesData"][0]["data"] == [
            {"name": 1652730600000, "value": 12.0},
            {"name": 1652731200000, "value": 3.0},
        ]

    @patch("sentry.charts.backend.generate_chart", return_value="chart-url")
    @patch("sentry.incidents.charts.client.get")
    def test_drops_the_partial_last_bucket_from_the_comparison_series_with_flag(
        self, mock_client_get: MagicMock, mock_generate_chart: MagicMock
    ) -> None:
        mock_client_get.return_value.data = {
            "data": [
                [1652730600, [{"count": 12, "comparisonCount": 8}]],
                [1652731200, [{"count": 3, "comparisonCount": 2}]],
            ]
        }

        snuba_query = self.create_eap_snuba_query(
            query="span.op:pageload",
            aggregate="count(span.duration)",
        )

        with self.feature("organizations:higher-resolution-metric-monitor-chart"):
            build_metric_alert_chart(
                self.organization,
                alert_context=PERCENT_CHANGE_ALERT_CONTEXT,
                snuba_query=snuba_query,
                start="2022-05-16T10:00:00",
                end="2022-05-16T20:05:00",
            )

        chart_data = mock_generate_chart.call_args.args[1]

        assert chart_data["timeseriesData"][0]["data"] == [{"name": 1652730600000, "value": 12.0}]

        assert chart_data["comparisonTimeseriesData"][0]["data"] == [
            {"name": 1652730600000, "value": 8.0}
        ]

    @patch("sentry.charts.backend.generate_chart", return_value="chart-url")
    @patch("sentry.incidents.charts.client.get")
    def test_keeps_the_partial_last_bucket_without_flag(
        self, mock_client_get: MagicMock, mock_generate_chart: MagicMock
    ) -> None:
        mock_client_get.return_value.data = {
            "data": [
                [1652730600, [{"count": 12}]],
                [1652731200, [{"count": 3}]],
            ]
        }

        snuba_query = self.create_eap_snuba_query(
            query="span.op:pageload",
            aggregate="count(span.duration)",
        )

        build_metric_alert_chart(
            self.organization,
            alert_context=ALERT_CONTEXT,
            snuba_query=snuba_query,
            start="2022-05-16T10:00:00",
            end="2022-05-16T20:05:00",
        )

        chart_data = mock_generate_chart.call_args.args[1]

        assert chart_data["timeseriesData"][0]["data"] == [
            {"name": 1652730600000, "value": 12.0},
            {"name": 1652731200000, "value": 3.0},
        ]

    @patch("sentry.charts.backend.generate_chart", return_value="chart-url")
    @patch("sentry.incidents.charts.client.get")
    def test_sends_latest_evaluation_for_static_monitor_with_flag(
        self, mock_client_get: MagicMock, mock_generate_chart: MagicMock
    ) -> None:
        mock_client_get.return_value.data = {"data": [[1652731200, [{"count": 12}]]]}

        snuba_query = self.create_eap_snuba_query(
            query="span.op:pageload",
            aggregate="count(span.duration)",
        )

        with self.feature("organizations:higher-resolution-metric-monitor-chart"):
            build_metric_alert_chart(
                self.organization,
                alert_context=ALERT_CONTEXT,
                snuba_query=snuba_query,
                latest_evaluation=LATEST_EVALUATION,
            )

        chart_data = mock_generate_chart.call_args.args[1]

        assert chart_data["latestEvaluation"] == {"timestampMs": 1652731380000, "value": 42.0}

    @patch("sentry.charts.backend.generate_chart", return_value="chart-url")
    @patch("sentry.incidents.charts.client.get")
    def test_sends_no_latest_evaluation_when_none_is_given_with_flag(
        self, mock_client_get: MagicMock, mock_generate_chart: MagicMock
    ) -> None:
        mock_client_get.return_value.data = {"data": [[1652731200, [{"count": 12}]]]}

        snuba_query = self.create_eap_snuba_query(
            query="span.op:pageload",
            aggregate="count(span.duration)",
        )

        with self.feature("organizations:higher-resolution-metric-monitor-chart"):
            build_metric_alert_chart(
                self.organization,
                alert_context=ALERT_CONTEXT,
                snuba_query=snuba_query,
            )

        chart_data = mock_generate_chart.call_args.args[1]

        assert "latestEvaluation" not in chart_data

    @patch("sentry.charts.backend.generate_chart", return_value="chart-url")
    @patch("sentry.incidents.charts.client.get")
    def test_sends_no_latest_evaluation_for_percent_change_monitor_with_flag(
        self, mock_client_get: MagicMock, mock_generate_chart: MagicMock
    ) -> None:
        mock_client_get.return_value.data = {
            "data": [[1652731200, [{"count": 12, "comparisonCount": 8}]]]
        }

        snuba_query = self.create_eap_snuba_query(
            query="span.op:pageload",
            aggregate="count(span.duration)",
        )

        with self.feature("organizations:higher-resolution-metric-monitor-chart"):
            build_metric_alert_chart(
                self.organization,
                alert_context=PERCENT_CHANGE_ALERT_CONTEXT,
                snuba_query=snuba_query,
                latest_evaluation=LATEST_EVALUATION,
            )

        chart_data = mock_generate_chart.call_args.args[1]

        assert "latestEvaluation" not in chart_data

    @patch("sentry.charts.backend.generate_chart", return_value="chart-url")
    @patch("sentry.incidents.charts.get_anomaly_threshold_data_from_seer", return_value=[])
    @patch("sentry.incidents.charts.client.get")
    def test_sends_no_latest_evaluation_for_anomaly_detection_monitor_with_flag(
        self,
        mock_client_get: MagicMock,
        mock_get_anomaly_threshold_data_from_seer: MagicMock,
        mock_generate_chart: MagicMock,
    ) -> None:
        mock_client_get.return_value.data = {"data": [[1652731200, [{"count": 12}]]]}

        snuba_query = self.create_eap_snuba_query(
            query="span.op:pageload",
            aggregate="count(span.duration)",
        )

        with self.feature("organizations:higher-resolution-metric-monitor-chart"):
            build_metric_alert_chart(
                self.organization,
                alert_context=ANOMALY_DETECTION_ALERT_CONTEXT,
                snuba_query=snuba_query,
                latest_evaluation=LATEST_EVALUATION,
            )

        chart_data = mock_generate_chart.call_args.args[1]

        assert "latestEvaluation" not in chart_data

    @patch("sentry.charts.backend.generate_chart", return_value="chart-url")
    @patch("sentry.incidents.charts.client.get")
    def test_sends_no_latest_evaluation_for_server_weighted_monitor_with_flag(
        self, mock_client_get: MagicMock, mock_generate_chart: MagicMock
    ) -> None:
        mock_client_get.return_value.data = {"data": [[1652731200, [{"count": 12}]]]}

        snuba_query = self.create_eap_snuba_query(
            query="span.op:pageload",
            aggregate="count(span.duration)",
        )

        snuba_query.update(extrapolation_mode=ExtrapolationMode.SERVER_WEIGHTED.value)

        with self.feature("organizations:higher-resolution-metric-monitor-chart"):
            build_metric_alert_chart(
                self.organization,
                alert_context=ALERT_CONTEXT,
                snuba_query=snuba_query,
                latest_evaluation=LATEST_EVALUATION,
            )

        chart_data = mock_generate_chart.call_args.args[1]

        assert "latestEvaluation" not in chart_data

    @patch("sentry.charts.backend.generate_chart", return_value="chart-url")
    @patch("sentry.incidents.charts.client.get")
    def test_sends_no_latest_evaluation_for_crash_free_monitor_with_flag(
        self, mock_client_get: MagicMock, mock_generate_chart: MagicMock
    ) -> None:
        mock_client_get.return_value.data = {"groups": []}

        snuba_query = self.create_crash_free_snuba_query()

        with self.feature("organizations:higher-resolution-metric-monitor-chart"):
            build_metric_alert_chart(
                self.organization,
                alert_context=ALERT_CONTEXT,
                snuba_query=snuba_query,
                latest_evaluation=LATEST_EVALUATION,
            )

        chart_data = mock_generate_chart.call_args.args[1]

        assert "latestEvaluation" not in chart_data

    @patch("sentry.charts.backend.generate_chart", return_value="chart-url")
    @patch("sentry.incidents.charts.client.get")
    def test_sends_no_latest_evaluation_without_flag(
        self, mock_client_get: MagicMock, mock_generate_chart: MagicMock
    ) -> None:
        mock_client_get.return_value.data = {"data": [[1652731200, [{"count": 12}]]]}

        snuba_query = self.create_eap_snuba_query(
            query="span.op:pageload",
            aggregate="count(span.duration)",
        )

        build_metric_alert_chart(
            self.organization,
            alert_context=ALERT_CONTEXT,
            snuba_query=snuba_query,
            latest_evaluation=LATEST_EVALUATION,
        )

        chart_data = mock_generate_chart.call_args.args[1]

        assert "latestEvaluation" not in chart_data

    @patch("sentry.charts.backend.generate_chart", return_value="chart-url")
    @patch("sentry.incidents.charts.get_anomaly_threshold_data_from_seer")
    @patch("sentry.incidents.charts.client.get")
    def test_sends_anomaly_thresholds_for_anomaly_detection_monitor_with_flag(
        self,
        mock_client_get: MagicMock,
        mock_get_anomaly_threshold_data_from_seer: MagicMock,
        mock_generate_chart: MagicMock,
    ) -> None:
        anomaly_thresholds = [
            {
                "external_alert_id": 1,
                "timestamp": 1652731200.0,
                "value": 12.0,
                "yhat_lower": 4.0,
                "yhat_upper": 20.0,
            }
        ]

        mock_client_get.return_value.data = {"data": [[1652731200, [{"count": 12}]]]}

        mock_get_anomaly_threshold_data_from_seer.return_value = anomaly_thresholds

        snuba_query = self.create_eap_snuba_query(
            query="span.op:pageload",
            aggregate="count(span.duration)",
        )

        with self.feature("organizations:higher-resolution-metric-monitor-chart"):
            build_metric_alert_chart(
                self.organization,
                alert_context=ANOMALY_DETECTION_ALERT_CONTEXT,
                snuba_query=snuba_query,
                start="2022-05-16T18:00:00",
                end="2022-05-16T20:00:00",
            )

        chart_data = mock_generate_chart.call_args.args[1]

        assert chart_data["anomalyThresholds"] == anomaly_thresholds

        mock_get_anomaly_threshold_data_from_seer.assert_called_once_with(
            subscription=snuba_query.subscriptions.get(),
            start=1652724000.0,
            end=1652731200.0,
            timeout=1,
            retries=0,
        )

    @patch("sentry.charts.backend.generate_chart", return_value="chart-url")
    @patch("sentry.incidents.charts.get_anomaly_threshold_data_from_seer")
    @patch("sentry.incidents.charts.client.get")
    def test_fetches_anomaly_thresholds_in_system_viewer_context_when_none_is_set(
        self,
        mock_client_get: MagicMock,
        mock_get_anomaly_threshold_data_from_seer: MagicMock,
        mock_generate_chart: MagicMock,
    ) -> None:
        observed_viewer_contexts: list[ViewerContext | None] = []

        def record_viewer_context(**kwargs: Any) -> list[Any]:
            observed_viewer_contexts.append(get_viewer_context())

            return []

        mock_client_get.return_value.data = {"data": [[1652731200, [{"count": 12}]]]}

        mock_get_anomaly_threshold_data_from_seer.side_effect = record_viewer_context

        snuba_query = self.create_eap_snuba_query(
            query="span.op:pageload",
            aggregate="count(span.duration)",
        )

        with self.feature("organizations:higher-resolution-metric-monitor-chart"):
            build_metric_alert_chart(
                self.organization,
                alert_context=ANOMALY_DETECTION_ALERT_CONTEXT,
                snuba_query=snuba_query,
            )

        assert observed_viewer_contexts == [
            ViewerContext(
                actor=Actor(type=ActorType.SYSTEM),
                organization_id=self.organization.id,
                project_id=self.project.id,
            )
        ]

    @patch("sentry.charts.backend.generate_chart", return_value="chart-url")
    @patch("sentry.incidents.charts.get_anomaly_threshold_data_from_seer")
    @patch("sentry.incidents.charts.client.get")
    def test_fetches_anomaly_thresholds_in_the_viewer_context_already_set(
        self,
        mock_client_get: MagicMock,
        mock_get_anomaly_threshold_data_from_seer: MagicMock,
        mock_generate_chart: MagicMock,
    ) -> None:
        user_viewer_context = ViewerContext(
            actor=Actor(type=ActorType.USER, actor_id=self.user.id),
            organization_id=self.organization.id,
        )

        observed_viewer_contexts: list[ViewerContext | None] = []

        def record_viewer_context(**kwargs: Any) -> list[Any]:
            observed_viewer_contexts.append(get_viewer_context())

            return []

        mock_client_get.return_value.data = {"data": [[1652731200, [{"count": 12}]]]}

        mock_get_anomaly_threshold_data_from_seer.side_effect = record_viewer_context

        snuba_query = self.create_eap_snuba_query(
            query="span.op:pageload",
            aggregate="count(span.duration)",
        )

        with (
            self.feature("organizations:higher-resolution-metric-monitor-chart"),
            viewer_context_scope(user_viewer_context),
        ):
            build_metric_alert_chart(
                self.organization,
                alert_context=ANOMALY_DETECTION_ALERT_CONTEXT,
                snuba_query=snuba_query,
            )

        assert observed_viewer_contexts == [user_viewer_context]

    @patch("sentry.charts.backend.generate_chart", return_value="chart-url")
    @patch(
        "sentry.incidents.charts.get_anomaly_threshold_data_from_seer",
        side_effect=ConnectionError("Seer is down"),
    )
    @patch("sentry.incidents.charts.client.get")
    def test_renders_anomaly_detection_chart_when_seer_raises(
        self,
        mock_client_get: MagicMock,
        mock_get_anomaly_threshold_data_from_seer: MagicMock,
        mock_generate_chart: MagicMock,
    ) -> None:
        mock_client_get.return_value.data = {"data": [[1652731200, [{"count": 12}]]]}

        snuba_query = self.create_eap_snuba_query(
            query="span.op:pageload",
            aggregate="count(span.duration)",
        )

        with self.feature("organizations:higher-resolution-metric-monitor-chart"):
            url = build_metric_alert_chart(
                self.organization,
                alert_context=ANOMALY_DETECTION_ALERT_CONTEXT,
                snuba_query=snuba_query,
            )

        chart_data = mock_generate_chart.call_args.args[1]

        assert url == "chart-url"

        assert chart_data["anomalyThresholds"] == []

    @patch("sentry.charts.backend.generate_chart", return_value="chart-url")
    @patch("sentry.incidents.charts.get_anomaly_threshold_data_from_seer", return_value=None)
    @patch("sentry.incidents.charts.client.get")
    def test_sends_empty_anomaly_thresholds_when_seer_returns_none(
        self,
        mock_client_get: MagicMock,
        mock_get_anomaly_threshold_data_from_seer: MagicMock,
        mock_generate_chart: MagicMock,
    ) -> None:
        mock_client_get.return_value.data = {"data": [[1652731200, [{"count": 12}]]]}

        snuba_query = self.create_eap_snuba_query(
            query="span.op:pageload",
            aggregate="count(span.duration)",
        )

        with self.feature("organizations:higher-resolution-metric-monitor-chart"):
            build_metric_alert_chart(
                self.organization,
                alert_context=ANOMALY_DETECTION_ALERT_CONTEXT,
                snuba_query=snuba_query,
            )

        chart_data = mock_generate_chart.call_args.args[1]

        assert chart_data["anomalyThresholds"] == []

    @patch("sentry.charts.backend.generate_chart", return_value="chart-url")
    @patch("sentry.incidents.charts.get_anomaly_threshold_data_from_seer")
    @patch("sentry.incidents.charts.client.get")
    def test_never_calls_seer_for_anomaly_detection_monitor_without_flag(
        self,
        mock_client_get: MagicMock,
        mock_get_anomaly_threshold_data_from_seer: MagicMock,
        mock_generate_chart: MagicMock,
    ) -> None:
        mock_client_get.return_value.data = {"data": [[1652731200, [{"count": 12}]]]}

        snuba_query = self.create_eap_snuba_query(
            query="span.op:pageload",
            aggregate="count(span.duration)",
        )

        build_metric_alert_chart(
            self.organization,
            alert_context=ANOMALY_DETECTION_ALERT_CONTEXT,
            snuba_query=snuba_query,
        )

        chart_data = mock_generate_chart.call_args.args[1]

        mock_get_anomaly_threshold_data_from_seer.assert_not_called()

        assert "anomalyThresholds" not in chart_data


class FetchOpenPeriodsTest(BaseMetricIssueTest):
    @freeze_time(frozen_time)
    def test_get_open_periods_from_detector(self) -> None:
        group = self.create_group(
            project=self.project, type=MetricIssue.type_id, priority=PriorityLevel.HIGH
        )
        DetectorGroup.objects.create(detector=self.detector, group=group)
        group_open_period = GroupOpenPeriod.objects.get(group=group)

        opened_gopa = GroupOpenPeriodActivity.objects.create(
            date_added=group_open_period.date_added,
            group_open_period=group_open_period,
            type=OpenPeriodActivityType.OPENED,
            value=group.priority,
        )
        closed_gopa = GroupOpenPeriodActivity.objects.create(
            date_added=group_open_period.date_added + datetime.timedelta(minutes=5),
            group_open_period=group_open_period,
            type=OpenPeriodActivityType.CLOSED,
        )

        time_period = incident_date_range(
            60, group_open_period.date_started, group_open_period.date_ended
        )

        chart_data = fetch_metric_issue_open_periods(
            self.organization, self.detector.id, time_period
        )
        assert chart_data[0]["id"] == str(group_open_period.id)
        assert chart_data[0]["start"] == group_open_period.date_started

        assert len(chart_data[0]["activities"]) == 2
        opened_activity_resp = chart_data[0]["activities"][0]
        closed_activity_resp = chart_data[0]["activities"][1]

        assert opened_activity_resp["id"] == str(opened_gopa.id)
        assert opened_activity_resp["type"] == OpenPeriodActivityType(opened_gopa.type).to_str()
        assert group.priority is not None
        assert opened_activity_resp["value"] == PriorityLevel(group.priority).to_str()
        assert opened_activity_resp["dateCreated"] == opened_gopa.date_added

        assert closed_activity_resp["id"] == str(closed_gopa.id)
        assert closed_activity_resp["type"] == OpenPeriodActivityType(closed_gopa.type).to_str()
        assert closed_activity_resp["dateCreated"] == closed_gopa.date_added

    @freeze_time(frozen_time)
    def test_pending_deletion_detector_not_resolved_to_alert_rule(self) -> None:
        self.create_detector()  # dummy so detector ID != alert rule ID
        detector = self.create_detector(project=self.project)
        alert_rule = self.create_alert_rule(organization=self.organization, projects=[self.project])
        self.create_alert_rule_detector(detector=detector, alert_rule_id=alert_rule.id)
        group = self.create_group(type=MetricIssue.type_id, priority=PriorityLevel.HIGH)
        self.create_detector_group(detector=detector, group=group)
        open_period = GroupOpenPeriod.objects.get(group=group)
        open_period.update(date_started=must_parse_datetime("2022-05-16T18:55:00Z"))
        open_period_context = OpenPeriodContext.from_group(group)
        time_period = incident_date_range(
            60, open_period_context.date_started, open_period_context.date_closed
        )

        # Mark the detector as pending deletion (bypass custom manager)
        Detector.objects_for_deletion.filter(id=detector.id).update(
            status=ObjectStatus.PENDING_DELETION
        )

        # The AlertRuleDetector lookup should skip the deleted detector,
        # so the detector ID won't be mapped to the alert rule ID and
        # no incidents will be found
        chart_data = fetch_metric_issue_open_periods(self.organization, detector.id, time_period)
        assert len(chart_data) == 0

    @freeze_time(frozen_time)
    def test_use_open_period_serializer(self) -> None:
        detector = self.create_detector(project=self.project)
        group = self.create_group(type=MetricIssue.type_id, priority=PriorityLevel.HIGH)

        # Link detector to group
        DetectorGroup.objects.create(detector=detector, group=group)

        group_open_period = GroupOpenPeriod.objects.get(group=group)

        opened_gopa = GroupOpenPeriodActivity.objects.create(
            date_added=group_open_period.date_added,
            group_open_period=group_open_period,
            type=OpenPeriodActivityType.OPENED,
            value=group.priority,
        )

        time_period = incident_date_range(
            60, group_open_period.date_started, group_open_period.date_ended
        )

        chart_data = fetch_metric_issue_open_periods(self.organization, detector.id, time_period)

        assert chart_data[0]["id"] == str(group_open_period.id)
        assert chart_data[0]["start"] == group_open_period.date_started

        activities = chart_data[0]["activities"]
        assert activities[0]["id"] == str(opened_gopa.id)
        assert activities[0]["type"] == OpenPeriodActivityType(opened_gopa.type).to_str()
        assert group.priority is not None
        assert activities[0]["value"] == PriorityLevel(group.priority).to_str()

    @freeze_time(frozen_time)
    def test_use_open_period_serializer_with_offset(self) -> None:
        group = self.create_group(type=MetricIssue.type_id, priority=PriorityLevel.HIGH)

        # Link detector to group
        DetectorGroup.objects.create(detector=self.detector, group=group)

        group_open_period = GroupOpenPeriod.objects.get(group=group)

        opened_gopa = GroupOpenPeriodActivity.objects.create(
            date_added=group_open_period.date_added,
            group_open_period=group_open_period,
            type=OpenPeriodActivityType.OPENED,
            value=group.priority,
        )

        time_period = incident_date_range(
            60, group_open_period.date_started, group_open_period.date_ended
        )

        chart_data = fetch_metric_issue_open_periods(
            self.organization,
            self.detector.id,
            time_period,
            time_window=self.snuba_query.time_window,
        )

        assert chart_data[0]["id"] == str(group_open_period.id)
        assert chart_data[0]["start"] == calculate_event_date_from_update_date(
            group_open_period.date_started, self.snuba_query.time_window
        )

        activities = chart_data[0]["activities"]
        assert activities[0]["id"] == str(opened_gopa.id)
        assert activities[0]["type"] == OpenPeriodActivityType(opened_gopa.type).to_str()
        assert group.priority is not None
        assert activities[0]["value"] == PriorityLevel(group.priority).to_str()
