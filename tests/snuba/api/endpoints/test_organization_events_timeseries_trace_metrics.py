from datetime import timedelta
from typing import Any

import pytest
from django.urls import reverse
from rest_framework.response import Response
from sentry_protos.snuba.v1.trace_item_pb2 import TraceItem

from sentry.testutils.helpers.datetime import before_now
from tests.snuba.api.endpoints.test_organization_events import (
    OrganizationEventsEndpointTestBase,
)
from tests.snuba.api.endpoints.test_organization_events_timeseries_spans import (
    AnyConfidence,
    build_expected_timeseries,
)

any_confidence = AnyConfidence()


class OrganizationEventsStatsTraceMetricsEndpointTest(OrganizationEventsEndpointTestBase):
    endpoint = "sentry-api-0-organization-events-timeseries"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)
        self.start = self.day_ago = before_now(days=1).replace(
            hour=10, minute=0, second=0, microsecond=0
        )
        self.end = self.start + timedelta(hours=6)
        self.two_days_ago = self.day_ago - timedelta(days=1)

        self.url = reverse(
            self.endpoint,
            kwargs={"organization_id_or_slug": self.project.organization.slug},
        )

    def _do_request(
        self, data: dict[str, Any], url: str | None = None, features: dict[str, bool] | None = None
    ) -> Response:
        return self.client_get(data=data, url=self.url if url is None else url)

    def test_simple(self) -> None:
        metric_values = [6, 0, 6, 3, 0, 3]

        trace_metrics = []
        for hour, value in enumerate(metric_values):
            trace_metrics.extend(
                [
                    self.create_trace_metric(
                        "foo",
                        value,
                        "counter",
                        timestamp=self.start + timedelta(hours=hour),
                    )
                ]
            )
        self.store_eap_items(trace_metrics)

        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1h",
                "yAxis": "sum(value)",
                "query": "metric.name:foo",
                "project": self.project.id,
                "dataset": "tracemetrics",
            },
        )
        assert response.status_code == 200, response.content
        assert response.data["meta"] == {
            "dataset": "tracemetrics",
            "start": self.start.timestamp() * 1000,
            "end": self.end.timestamp() * 1000,
        }
        assert len(response.data["timeSeries"]) == 1
        timeseries = response.data["timeSeries"][0]
        assert len(timeseries["values"]) == 6
        assert timeseries["yAxis"] == "sum(value)"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 3_600_000, metric_values, ignore_accuracy=True
        )
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "number",
            "valueUnit": None,
            "interval": 3_600_000,
        }

    def test_top_events(self) -> None:
        self.store_eap_items(
            [
                self.create_trace_metric(
                    "foo",
                    2,
                    "counter",
                    timestamp=self.start + timedelta(minutes=1),
                    attributes={"environment": {"string_value": "prod"}},
                ),
                self.create_trace_metric(
                    "foo",
                    1,
                    "counter",
                    timestamp=self.start + timedelta(minutes=1),
                    attributes={"environment": {"string_value": "dev"}},
                ),
                self.create_trace_metric(
                    "foo",
                    1,
                    "counter",
                    timestamp=self.start + timedelta(minutes=1),
                    attributes={"environment": {"string_value": "prod"}},
                ),
                self.create_trace_metric(
                    "foo",
                    1,
                    "counter",
                    timestamp=self.start + timedelta(minutes=1),
                    attributes={"environment": {"string_value": "dev"}},
                ),
            ]
        )

        self.end = self.start + timedelta(minutes=6)

        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1m",
                "yAxis": "sum(value)",
                "groupBy": ["environment"],
                "project": self.project.id,
                "dataset": "tracemetrics",
                "excludeOther": 0,
                "topEvents": 2,
                "orderby": "-sum(value)",
            }
        )

        assert response.status_code == 200, response.content

        assert response.data["meta"] == {
            "dataset": "tracemetrics",
            "start": self.start.timestamp() * 1000,
            "end": self.end.timestamp() * 1000,
        }
        assert len(response.data["timeSeries"]) == 2

        timeseries = response.data["timeSeries"][0]
        assert len(timeseries["values"]) == 6
        assert timeseries["yAxis"] == "sum(value)"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 60_000, [0, 3, 0, 0, 0, 0], ignore_accuracy=True
        )
        assert timeseries["groupBy"] == [{"key": "environment", "value": "prod"}]
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "number",
            "valueUnit": None,
            "interval": 60_000,
            "isOther": False,
            "order": 0,
        }

        timeseries = response.data["timeSeries"][1]
        assert len(timeseries["values"]) == 6
        assert timeseries["yAxis"] == "sum(value)"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 60_000, [0, 2, 0, 0, 0, 0], ignore_accuracy=True
        )
        assert timeseries["groupBy"] == [{"key": "environment", "value": "dev"}]
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "number",
            "valueUnit": None,
            "interval": 60_000,
            "isOther": False,
            "order": 1,
        }

    def test_last(self) -> None:
        readings = [
            # (value, minutes after start); the latest reading in each hour wins
            (10, 5),
            (1, 50),
            (20, 30),
            (2, 100),
            (9, 70),
        ]
        self.store_eap_items(
            [
                self.create_trace_metric(
                    "queue_depth",
                    value,
                    "gauge",
                    timestamp=self.start + timedelta(minutes=minutes),
                )
                for value, minutes in readings
            ]
        )

        response = self._do_request(
            data={
                "start": self.start,
                "end": self.start + timedelta(hours=2),
                "interval": "1h",
                "yAxis": "last(value,queue_depth,gauge,-)",
                "project": self.project.id,
                "dataset": "tracemetrics",
            },
        )
        assert response.status_code == 200, response.content
        timeseries = response.data["timeSeries"][0]
        assert [row["value"] for row in timeseries["values"]] == [1, 2]

    def test_timeseries_with_unit_returns_unit_in_meta(self) -> None:
        """Test that when a unit is specified in the aggregate, valueUnit is populated in the timeseries meta."""
        metric_values = [100, 0, 200, 150, 0, 50]

        trace_metrics = []
        for hour, value in enumerate(metric_values):
            if value > 0:
                trace_metrics.append(
                    self.create_trace_metric(
                        "request_duration",
                        value,
                        "distribution",
                        metric_unit="millisecond",
                        timestamp=self.start + timedelta(hours=hour),
                    )
                )
        self.store_eap_items(trace_metrics)

        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1h",
                "yAxis": "count(value,request_duration,distribution,millisecond)",
                "project": self.project.id,
                "dataset": "tracemetrics",
            },
        )
        assert response.status_code == 200, response.content

        assert len(response.data["timeSeries"]) == 1
        timeseries = response.data["timeSeries"][0]

        assert timeseries["yAxis"] == "count(value,request_duration,distribution,millisecond)"

        # The valueType should be "integer" since count aggregates return integer
        assert timeseries["meta"]["valueType"] == "integer"
        assert timeseries["meta"]["valueUnit"] is None

    def test_timeseries_attribute_aggregates_keep_the_attribute_type(self) -> None:
        """The metric unit belongs to `value`; aggregates of other attributes keep their own type."""
        self.store_eap_items(
            [
                self.create_trace_metric(
                    "browser.web_vital.lcp",
                    100.0,
                    "distribution",
                    metric_unit="millisecond",
                    timestamp=self.start + timedelta(hours=1),
                    attributes={"score.ratio.lcp": 0.5},
                )
            ]
        )

        y_axis = (
            "avg(tags[score.ratio.lcp,percentage],browser.web_vital.lcp,distribution,millisecond)"
        )
        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1h",
                "yAxis": y_axis,
                "project": self.project.id,
                "dataset": "tracemetrics",
            },
        )
        assert response.status_code == 200, response.content

        timeseries = response.data["timeSeries"][0]
        assert timeseries["yAxis"] == y_axis
        assert timeseries["meta"]["valueType"] == "percentage"
        assert timeseries["meta"]["valueUnit"] is None

    def test_timeseries_count_aggregates_return_integer_in_meta(self) -> None:
        """Test that count aggregates return integer in the timeseries meta."""
        metric_values = [100, 0, 200, 150, 0, 50]

        trace_metrics = []
        for hour, value in enumerate(metric_values):
            if value > 0:
                trace_metrics.append(
                    self.create_trace_metric(
                        "request_duration",
                        value,
                        "distribution",
                        metric_unit="millisecond",
                        timestamp=self.start + timedelta(hours=hour),
                    )
                )
        self.store_eap_items(trace_metrics)

        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1h",
                "yAxis": "avg(value,request_duration,distribution,millisecond)",
                "project": self.project.id,
                "dataset": "tracemetrics",
            },
        )
        assert response.status_code == 200, response.content

        assert len(response.data["timeSeries"]) == 1
        timeseries = response.data["timeSeries"][0]

        assert timeseries["yAxis"] == "avg(value,request_duration,distribution,millisecond)"

        # The valueUnit should be "millisecond" since we specified it in the aggregate
        assert timeseries["meta"]["valueType"] == "duration"
        assert timeseries["meta"]["valueUnit"] == "millisecond"

    def test_timeseries_without_unit_returns_null_unit_in_meta(self) -> None:
        """Test that when no unit is specified (using '-'), valueUnit is null in the timeseries meta."""
        metric_values = [6, 0, 6, 3, 0, 3]

        trace_metrics = []
        for hour, value in enumerate(metric_values):
            trace_metrics.append(
                self.create_trace_metric(
                    "request_count",
                    value,
                    "counter",
                    timestamp=self.start + timedelta(hours=hour),
                )
            )
        self.store_eap_items(trace_metrics)

        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1h",
                "yAxis": "sum(value,request_count,counter,-)",
                "project": self.project.id,
                "dataset": "tracemetrics",
            },
        )
        assert response.status_code == 200, response.content

        assert len(response.data["timeSeries"]) == 1
        timeseries = response.data["timeSeries"][0]

        assert timeseries["yAxis"] == "sum(value,request_count,counter,-)"

        # The valueUnit should be null since we used "-" for unit
        assert timeseries["meta"]["valueType"] == "number"
        assert timeseries["meta"]["valueUnit"] is None

    def test_timeseries_with_per_second_formula_returns_unit_in_meta(self) -> None:
        """Test that when a per_second formula is used, valueUnit is populated in the timeseries meta."""
        metric_values = [6, 0, 6, 3, 0, 3]

        trace_metrics = []
        for hour, value in enumerate(metric_values):
            trace_metrics.append(
                self.create_trace_metric(
                    "request_count",
                    value,
                    "counter",
                    timestamp=self.start + timedelta(hours=hour),
                )
            )
        self.store_eap_items(trace_metrics)

        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1h",
                "yAxis": "per_second(value,request_count,counter,-)",
                "project": self.project.id,
                "dataset": "tracemetrics",
            },
        )
        assert response.status_code == 200, response.content

        assert len(response.data["timeSeries"]) == 1
        timeseries = response.data["timeSeries"][0]

        assert timeseries["yAxis"] == "per_second(value,request_count,counter,-)"

        # The valueUnit should be '1/second' since per_second formula implies per second rate
        assert timeseries["meta"]["valueType"] == "rate"
        assert timeseries["meta"]["valueUnit"] == "1/second"

    def test_timeseries_with_per_minute_formula_returns_unit_in_meta(self) -> None:
        """Test that when a per_minute formula is used, valueUnit is populated in the timeseries meta."""
        metric_values = [6, 0, 6, 3, 0, 3]

        trace_metrics = []
        for hour, value in enumerate(metric_values):
            trace_metrics.append(
                self.create_trace_metric(
                    "request_count",
                    value,
                    "counter",
                    "millisecond",
                    timestamp=self.start + timedelta(hours=hour),
                )
            )
        self.store_eap_items(trace_metrics)

        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1h",
                "yAxis": "per_minute(value,request_count,counter,millisecond)",
                "project": self.project.id,
                "dataset": "tracemetrics",
            },
        )
        assert response.status_code == 200, response.content

        assert len(response.data["timeSeries"]) == 1
        timeseries = response.data["timeSeries"][0]

        assert timeseries["yAxis"] == "per_minute(value,request_count,counter,millisecond)"

        # The valueUnit should be '1/minute' since per_minute formula implies per minute rate
        assert timeseries["meta"]["valueType"] == "rate"
        assert timeseries["meta"]["valueUnit"] == "1/minute"

    def test_aggregate_with_unit_filters_for_correct_items(self) -> None:
        trace_metrics = [
            self.create_trace_metric("request_count", 1, "counter", timestamp=self.start),
            self.create_trace_metric(
                "request_count",
                1,
                "counter",
                metric_unit="millisecond",
                timestamp=self.start,
            ),
            self.create_trace_metric(
                "request_count",
                1,
                "counter",
                metric_unit="millisecond",
                timestamp=self.start,
            ),
        ]
        self.store_eap_items(trace_metrics)

        response = self._do_request(
            data={
                "start": self.start,
                "end": self.start + timedelta(hours=1),
                "interval": "1h",
                "yAxis": "count(value,request_count,counter,millisecond)",
                "project": self.project.id,
                "dataset": "tracemetrics",
            },
        )
        assert response.status_code == 200, response.content
        assert len(response.data["timeSeries"]) == 1
        assert len(response.data["timeSeries"][0]["values"]) == 1

        # only the metrics with a unit of millisecond should be counted
        assert response.data["timeSeries"][0]["values"][0]["value"] == 2

    def test_aggregate_with_placeholder_unit_returns_metrics_for_all_unit_types(self) -> None:
        trace_metrics = [
            self.create_trace_metric("request_count", 1, "counter", timestamp=self.start),
            self.create_trace_metric(
                "request_count",
                1,
                "counter",
                metric_unit="second",
                timestamp=self.start,
            ),
            self.create_trace_metric(
                "request_count",
                1,
                "counter",
                metric_unit="millisecond",
                timestamp=self.start,
            ),
            self.create_trace_metric(
                "request_count", 1, "counter", metric_unit="byte", timestamp=self.start
            ),
        ]
        self.store_eap_items(trace_metrics)

        response = self._do_request(
            data={
                "start": self.start,
                "end": self.start + timedelta(hours=1),
                "interval": "1h",
                "yAxis": "count(value,request_count,counter,-)",
                "project": self.project.id,
                "dataset": "tracemetrics",
            },
        )
        assert response.status_code == 200, response.content
        assert len(response.data["timeSeries"]) == 1
        assert len(response.data["timeSeries"][0]["values"]) == 1

        # all metrics should be counted
        assert response.data["timeSeries"][0]["values"][0]["value"] == 4

    def test_aggregate_with_explicit_none_unit_returns_metrics_for_no_unit_items(self) -> None:
        trace_metrics = [
            self.create_trace_metric("request_count", 1, "counter", timestamp=self.start),
            self.create_trace_metric(
                "request_count",
                1,
                "counter",
                metric_unit="second",
                timestamp=self.start,
            ),
            self.create_trace_metric(
                "request_count",
                1,
                "counter",
                metric_unit="millisecond",
                timestamp=self.start,
            ),
            self.create_trace_metric(
                "request_count", 1, "counter", metric_unit="byte", timestamp=self.start
            ),
        ]
        self.store_eap_items(trace_metrics)

        response = self._do_request(
            data={
                "start": self.start,
                "end": self.start + timedelta(hours=1),
                "interval": "1h",
                "yAxis": "count(value,request_count,counter,none)",
                "project": self.project.id,
                "dataset": "tracemetrics",
            },
        )
        assert response.status_code == 200, response.content
        assert len(response.data["timeSeries"]) == 1
        assert len(response.data["timeSeries"][0]["values"]) == 1

        # only the metrics with a unit of none should be counted
        assert response.data["timeSeries"][0]["values"][0]["value"] == 1

    def test_histogram_aggregates(self) -> None:
        with self.feature("organizations:tracemetrics-otlp-histograms"):
            response = self._do_request(
                data={
                    "start": self.start,
                    "end": self.end,
                    "interval": "1h",
                    "yAxis": "count(value,foo,histogram,-)",
                    "project": self.project.id,
                    "dataset": "tracemetrics",
                },
            )
        assert response.status_code == 200, response.content

    def test_histogram_aggregates_require_flag(self) -> None:
        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1h",
                "yAxis": "count(value,foo,histogram,-)",
                "project": self.project.id,
                "dataset": "tracemetrics",
            },
        )
        assert response.status_code == 400, response.content

    def test_equation_where_one_term_has_no_data(self) -> None:
        trace_metrics = []
        for hour in range(5):
            trace_metrics.append(
                self.create_trace_metric(
                    "request_count",
                    1,
                    "counter",
                    metric_unit="requests",
                    timestamp=self.start + timedelta(hours=hour),
                )
            )
            if hour != 3:
                trace_metrics.append(
                    self.create_trace_metric(
                        "request_count.error",
                        1,
                        "counter",
                        metric_unit="requests",
                        timestamp=self.start + timedelta(hours=hour),
                    )
                )
        self.store_eap_items(trace_metrics)

        response = self._do_request(
            data={
                "start": self.start,
                "end": self.start + timedelta(hours=5),
                "interval": "1h",
                "yAxis": "equation|count(value,request_count.error,counter,requests) + count(value,request_count,counter,requests)",
                "project": self.project.id,
                "dataset": "tracemetrics",
            },
        )
        assert response.status_code == 200, response.content
        timeseries = response.data["timeSeries"][0]
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 3_600_000, [2, 2, 2, 1, 2], ignore_accuracy=True
        )

    def _create_web_vital_score(
        self, vital: str, ratio: float, hour: int, transaction: str = "/"
    ) -> TraceItem:
        return self.create_trace_metric(
            f"browser.web_vital.{vital}",
            1000.0,
            "distribution",
            timestamp=self.start + timedelta(hours=hour, minutes=1),
            attributes={"sentry.segment.name": transaction, f"score.ratio.{vital}": ratio},
        )

    def test_web_vital_total_performance_score(self) -> None:
        self.store_eap_items(
            [
                self._create_web_vital_score("lcp", 1.0, hour=0),
                self._create_web_vital_score("cls", 0.5, hour=0),
                self._create_web_vital_score("lcp", 0.5, hour=1),
                self._create_web_vital_score("lcp", 1.0, hour=2),
                self._create_web_vital_score("cls", 1.0, hour=2),
            ]
        )

        self.end = self.start + timedelta(hours=3)
        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1h",
                "yAxis": "performance_score()",
                "project": self.project.id,
                "dataset": "tracemetrics",
            },
        )

        assert response.status_code == 200, response.content
        assert len(response.data["timeSeries"]) == 1
        timeseries = response.data["timeSeries"][0]
        assert timeseries["yAxis"] == "performance_score()"
        # only the vitals with data in each bucket contribute their weight (LCP 0.30, CLS 0.15)
        assert [bucket["value"] for bucket in timeseries["values"]] == pytest.approx(
            [(1.0 * 0.30 + 0.5 * 0.15) / 0.45, 0.5, 1.0]
        )
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "percentage",
            "valueUnit": None,
            "interval": 3_600_000,
        }

    def test_web_vital_total_opportunity_score_top_events(self) -> None:
        self.store_eap_items(
            [
                self._create_web_vital_score("lcp", 0.5, hour=0, transaction="/slow"),
                self._create_web_vital_score("lcp", 0.5, hour=0, transaction="/slow"),
                self._create_web_vital_score("lcp", 1.0, hour=0, transaction="/fast"),
                self._create_web_vital_score("lcp", 0.0, hour=1, transaction="/slow"),
                self._create_web_vital_score("lcp", 1.0, hour=1, transaction="/fast"),
            ]
        )

        self.end = self.start + timedelta(hours=2)
        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1h",
                "yAxis": "opportunity_score()",
                "groupBy": ["transaction"],
                "orderby": "-opportunity_score()",
                "project": self.project.id,
                "dataset": "tracemetrics",
                "excludeOther": 0,
                "topEvents": 2,
            },
        )

        assert response.status_code == 200, response.content
        assert len(response.data["timeSeries"]) == 2

        slow, fast = response.data["timeSeries"]
        assert slow["groupBy"] == [{"key": "transaction", "value": "/slow"}]
        assert [bucket["value"] for bucket in slow["values"]] == pytest.approx(
            [(2 - 1.0) / 5, (1 - 0.0) / 5]
        )
        assert fast["groupBy"] == [{"key": "transaction", "value": "/fast"}]
        assert [bucket["value"] for bucket in fast["values"]] == pytest.approx([0.0, 0.0])
        assert slow["meta"]["valueType"] == "percentage"
