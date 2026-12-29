from datetime import timedelta
from unittest import mock
from unittest.mock import MagicMock

import pytest
from django.test import override_settings
from rest_framework.exceptions import ErrorDetail
from sentry_protos.snuba.v1.trace_item_pb2 import TraceItem

from sentry.conf.types.sentry_config import SentryMode
from sentry.search.eap.trace_metrics.types import TraceMetric
from sentry.testutils.helpers.datetime import before_now
from sentry.utils.snuba_rpc import table_rpc
from tests.snuba.api.endpoints.test_organization_events import OrganizationEventsEndpointTestBase


class OrganizationEventsTraceMetricsEndpointTest(OrganizationEventsEndpointTestBase):
    dataset = "tracemetrics"

    def test_simple_with_explicit_filter(self) -> None:
        trace_metrics = [
            self.create_trace_metric("foo", 1, "counter"),
            self.create_trace_metric("bar", 2, "counter"),
        ]
        self.store_eap_items(trace_metrics)

        response = self.do_request(
            {
                "field": ["metric.name", "value"],
                "query": "metric.name:foo metric.type:counter",
                "orderby": "value",
                "dataset": self.dataset,
            }
        )
        assert response.status_code == 200, response.content
        assert response.data["data"] == [
            {
                "id": mock.ANY,
                "project.name": self.project.slug,
                "metric.name": "foo",
                "value": 1,
            },
        ]

    def test_simple_aggregation_with_explicit_filter(self) -> None:
        trace_metrics = [
            self.create_trace_metric("foo", 1, "counter"),
            self.create_trace_metric("bar", 2, "counter"),
        ]
        self.store_eap_items(trace_metrics)

        response = self.do_request(
            {
                "field": ["metric.name", "sum(value)"],
                "query": "metric.name:foo metric.type:counter",
                "orderby": "sum(value)",
                "dataset": self.dataset,
            }
        )
        assert response.status_code == 200, response.content
        assert response.data["data"] == [
            {
                "metric.name": "foo",
                "sum(value)": 1,
            },
        ]

    def test_simple(self) -> None:
        trace_metrics = [
            self.create_trace_metric("foo", 1, "counter"),
            self.create_trace_metric("bar", 2, "counter"),
        ]
        self.store_eap_items(trace_metrics)

        response = self.do_request(
            {
                "metricName": "foo",
                "metricType": "counter",
                "field": ["metric.name", "value"],
                "orderby": "value",
                "dataset": self.dataset,
            }
        )
        assert response.status_code == 200, response.content
        assert response.data["data"] == [
            {
                "id": mock.ANY,
                "project.name": self.project.slug,
                "metric.name": "foo",
                "value": 1,
            },
        ]

    def test_simple_aggregation(self) -> None:
        trace_metrics = [
            self.create_trace_metric("foo", 1, "counter"),
            self.create_trace_metric("bar", 2, "counter"),
        ]
        self.store_eap_items(trace_metrics)

        response = self.do_request(
            {
                "metricName": "foo",
                "metricType": "counter",
                "field": ["metric.name", "sum(value)"],
                "orderby": "sum(value)",
                "dataset": self.dataset,
            }
        )
        assert response.status_code == 200, response.content
        assert response.data["data"] == [
            {
                "metric.name": "foo",
                "sum(value)": 1,
            },
        ]

    def test_sum(self) -> None:
        self.store_eap_items(
            [self.create_trace_metric("test_metric", i + 1, "counter") for i in range(6)]
        )

        response = self.do_request(
            {
                "metricName": "test_metric",
                "metricType": "counter",
                "field": ["sum(value)"],
                "project": self.project.id,
                "dataset": self.dataset,
                "statsPeriod": "10m",
            }
        )
        assert response.status_code == 200, response.content
        data = response.data["data"]
        meta = response.data["meta"]
        assert len(data) == 1
        assert data[0]["sum(value)"] == 21
        assert meta["fields"]["sum(value)"] == "number"
        assert meta["dataset"] == "tracemetrics"

    def test_sum_with_counter_metric_type(self) -> None:
        counter_metrics = [
            self.create_trace_metric("request_count", 5.0, "counter"),
            self.create_trace_metric("request_count", 3.0, "counter"),
        ]
        self.store_eap_items(counter_metrics)

        response = self.do_request(
            {
                "metricName": "request_count",
                "metricType": "counter",
                "field": ["sum(value,request_count,counter,-)"],
                "project": self.project.id,
                "dataset": self.dataset,
                "statsPeriod": "10m",
            }
        )
        assert response.status_code == 200, response.content
        data = response.data["data"]
        meta = response.data["meta"]
        assert len(data) == 1
        assert data[0]["sum(value,request_count,counter,-)"] == 8
        assert meta["fields"]["sum(value,request_count,counter,-)"] == "number"
        assert meta["dataset"] == "tracemetrics"

    def test_sum_with_distribution_metric_type(self) -> None:
        gauge_metrics = [
            self.create_trace_metric("request_duration", 75.0, "distribution"),
            self.create_trace_metric("request_duration", 80.0, "distribution"),
        ]
        self.store_eap_items(gauge_metrics)

        response = self.do_request(
            {
                "metricName": "request_duration",
                "metricType": "distribution",
                "field": [
                    "sum(value, request_duration, distribution, -)"
                ],  # Trying space in the formula here to make sure it works.
                "project": self.project.id,
                "dataset": self.dataset,
                "statsPeriod": "10m",
            }
        )
        assert response.status_code == 200, response.content
        data = response.data["data"]
        assert data[0] == {
            "sum(value, request_duration, distribution, -)": 155,
        }

    def test_per_minute_formula(self) -> None:
        # Store 6 trace metrics over a 10 minute period
        self.store_eap_items(
            [self.create_trace_metric("test_metric", 1.0, "counter") for _ in range(6)]
        )

        response = self.do_request(
            {
                "metricName": "test_metric",
                "metricType": "counter",
                "field": ["per_minute(value)"],
                "project": self.project.id,
                "dataset": self.dataset,
                "statsPeriod": "10m",
            }
        )
        assert response.status_code == 200, response.content
        data = response.data["data"]
        meta = response.data["meta"]
        assert len(data) == 1
        assert data[0]["per_minute(value)"] == 0.6
        assert meta["fields"]["per_minute(value)"] == "rate"
        assert meta["units"]["per_minute(value)"] == "1/minute"
        assert meta["dataset"] == "tracemetrics"

    def test_per_second_formula(self) -> None:
        # Store 6 trace metrics over a 10 minute period
        self.store_eap_items(
            [self.create_trace_metric("test_metric", 1.0, "counter") for _ in range(6)]
        )

        response = self.do_request(
            {
                "metricName": "test_metric",
                "metricType": "counter",
                "field": ["per_second(value)"],
                "project": self.project.id,
                "dataset": self.dataset,
                "statsPeriod": "10m",
            }
        )
        assert response.status_code == 200, response.content
        data = response.data["data"]
        meta = response.data["meta"]
        assert len(data) == 1
        assert (
            data[0]["per_second(value)"] == 0.01
        )  # Over ten minute period, 6 events / 600 seconds = 0.01 events per second
        assert meta["fields"]["per_second(value)"] == "rate"
        assert meta["units"]["per_second(value)"] == "1/second"
        assert meta["dataset"] == "tracemetrics"

    def test_per_second_formula_with_counter_metric_type(self) -> None:
        counter_metrics = [
            self.create_trace_metric("request_count", 5.0, "counter"),
            self.create_trace_metric("request_count", 3.0, "counter"),
        ]
        self.store_eap_items(counter_metrics)

        response = self.do_request(
            {
                "metricName": "request_count",
                "metricType": "counter",
                "field": ["per_second(value,request_count,counter,-)"],
                "project": self.project.id,
                "dataset": self.dataset,
                "statsPeriod": "10m",
            }
        )
        assert response.status_code == 200, response.content
        data = response.data["data"]
        assert data[0] == {
            "per_second(value,request_count,counter,-)": pytest.approx(8 / 600, abs=0.001)
        }

    def test_per_second_formula_with_gauge_metric_type(self) -> None:
        gauge_metrics = [
            self.create_trace_metric("cpu_usage", 75.0, "gauge"),
            self.create_trace_metric("cpu_usage", 80.0, "gauge"),
        ]
        self.store_eap_items(gauge_metrics)

        response = self.do_request(
            {
                "metricName": "cpu_usage",
                "metricType": "gauge",
                "field": [
                    "per_second(value, cpu_usage, gauge, -)"
                ],  # Trying space in the formula here to make sure it works.
                "project": self.project.id,
                "dataset": self.dataset,
                "statsPeriod": "10m",
            }
        )
        assert response.status_code == 200, response.content
        data = response.data["data"]
        assert data[0] == {
            "per_second(value, cpu_usage, gauge, -)": pytest.approx(2 / 600, abs=0.001)
        }

    def test_per_second_formula_with_gauge_metric_type_without_top_level_metric_type(
        self,
    ) -> None:
        gauge_metrics = [
            self.create_trace_metric("cpu_usage", 75.0, "gauge"),
            self.create_trace_metric("cpu_usage", 80.0, "gauge"),
        ]
        self.store_eap_items(gauge_metrics)

        response = self.do_request(
            {
                "field": [
                    "per_second(value, cpu_usage, gauge, -)"
                ],  # Trying space in the formula here to make sure it works.
                "query": "metric.name:cpu_usage",
                "project": self.project.id,
                "dataset": self.dataset,
                "statsPeriod": "10m",
            }
        )
        assert response.status_code == 200, response.content
        data = response.data["data"]
        assert data[0] == {
            "per_second(value, cpu_usage, gauge, -)": pytest.approx(2 / 600, abs=0.001)
        }

    def test_last_with_gauge_metric_type(self) -> None:
        now = before_now()
        self.store_eap_items(
            [
                self.create_trace_metric(
                    "queue_depth", 12.0, "gauge", timestamp=now - timedelta(minutes=5)
                ),
                self.create_trace_metric(
                    "queue_depth", 4.0, "gauge", timestamp=now - timedelta(minutes=1)
                ),
                self.create_trace_metric(
                    "queue_depth", 7.0, "gauge", timestamp=now - timedelta(minutes=3)
                ),
                self.create_trace_metric(
                    "other_gauge", 99.0, "gauge", timestamp=now - timedelta(seconds=30)
                ),
            ]
        )

        response = self.do_request(
            {
                "field": ["last(value,queue_depth,gauge,-)"],
                "project": self.project.id,
                "dataset": self.dataset,
                "statsPeriod": "10m",
            }
        )
        assert response.status_code == 200, response.content
        assert response.data["data"] == [{"last(value,queue_depth,gauge,-)": 4.0}]
        assert response.data["meta"]["fields"]["last(value,queue_depth,gauge,-)"] == "number"

    def test_last_grouped_by_attribute(self) -> None:
        now = before_now()
        self.store_eap_items(
            [
                self.create_trace_metric(
                    "queue_depth",
                    value,
                    "gauge",
                    timestamp=now - timedelta(minutes=minutes),
                    attributes={"queue": queue},
                )
                for queue, value, minutes in [
                    ("a", 1.0, 5),
                    ("a", 2.0, 1),
                    ("b", 30.0, 2),
                    ("b", 10.0, 4),
                ]
            ]
        )

        response = self.do_request(
            {
                "field": ["queue", "last(value,queue_depth,gauge,-)"],
                "orderby": "queue",
                "project": self.project.id,
                "dataset": self.dataset,
                "statsPeriod": "10m",
            }
        )
        assert response.status_code == 200, response.content
        assert response.data["data"] == [
            {"queue": "a", "last(value,queue_depth,gauge,-)": 2.0},
            {"queue": "b", "last(value,queue_depth,gauge,-)": 30.0},
        ]

    def test_last_if(self) -> None:
        now = before_now()
        self.store_eap_items(
            [
                self.create_trace_metric(
                    "queue_depth",
                    5.0,
                    "gauge",
                    timestamp=now - timedelta(minutes=3),
                    attributes={"release": "abcdef"},
                ),
                self.create_trace_metric(
                    "queue_depth",
                    8.0,
                    "gauge",
                    timestamp=now - timedelta(minutes=1),
                ),
            ]
        )

        field = "last_if(`release:abcdef`,value,queue_depth,gauge,-)"
        response = self.do_request(
            {
                "field": [field],
                "project": self.project.id,
                "dataset": self.dataset,
                "statsPeriod": "10m",
            }
        )
        assert response.status_code == 200, response.content
        assert response.data["data"] == [{field: 5.0}]

    def test_list_metrics(self) -> None:
        trace_metrics = [
            *[self.create_trace_metric("foo", 1, "counter") for _ in range(1)],
            *[self.create_trace_metric("bar", 1, "gauge") for _ in range(2)],
            *[self.create_trace_metric("baz", 1, "distribution") for _ in range(3)],
            *[self.create_trace_metric("qux", 1, "distribution", "millisecond") for _ in range(4)],
        ]
        self.store_eap_items(trace_metrics)

        # this query does not filter on any metrics, so scan all metrics
        response = self.do_request(
            {
                "field": [
                    "metric.name",
                    "metric.type",
                    "metric.unit",
                    "count(metric.name)",
                    "per_second(metric.name)",
                ],
                "orderby": "metric.name",
                "dataset": self.dataset,
                "statsPeriod": "10m",
            }
        )
        assert response.status_code == 200, response.content
        assert response.data["data"] == [
            {
                "metric.name": "bar",
                "metric.type": "gauge",
                "metric.unit": None,
                "count(metric.name)": 2,
                "per_second(metric.name)": pytest.approx(2 / 600, abs=0.001),
            },
            {
                "metric.name": "baz",
                "metric.type": "distribution",
                "metric.unit": None,
                "count(metric.name)": 3,
                "per_second(metric.name)": pytest.approx(3 / 600, abs=0.001),
            },
            {
                "metric.name": "foo",
                "metric.type": "counter",
                "metric.unit": None,
                "count(metric.name)": 1,
                "per_second(metric.name)": pytest.approx(1 / 600, abs=0.001),
            },
            {
                "metric.name": "qux",
                "metric.type": "distribution",
                "metric.unit": "millisecond",
                "count(metric.name)": 4,
                "per_second(metric.name)": pytest.approx(4 / 600, abs=0.001),
            },
        ]

    def test_aggregation_embedded_metric_name(self) -> None:
        trace_metrics = [
            self.create_trace_metric("foo", 1, "counter"),
            self.create_trace_metric("foo", 1, "counter"),
            self.create_trace_metric("bar", 2, "counter"),
        ]
        self.store_eap_items(trace_metrics)

        response = self.do_request(
            {
                "field": ["sum(value,foo,counter,-)"],
                "dataset": self.dataset,
            }
        )
        assert response.status_code == 200, response.content
        assert response.data["data"] == [
            {"sum(value,foo,counter,-)": 2},
        ]

    def test_count_rejected_for_counter_metric(self) -> None:
        for field in [
            "count(value,foo,counter,-)",
            "count_if(`release:abcdef`,value,foo,counter,-)",
        ]:
            response = self.do_request(
                {
                    "field": [field],
                    "dataset": self.dataset,
                    "project": self.project.id,
                }
            )
            assert response.status_code == 400, response.content
            assert response.data == {
                "detail": ErrorDetail(
                    "count is not supported for counter metrics, use sum, per_second, or per_minute instead",
                    code="parse_error",
                )
            }

    def test_aggregation_embedded_metric_name_formula(self) -> None:
        trace_metrics = [
            *[self.create_trace_metric("foo", 1, "counter") for _ in range(6)],
            self.create_trace_metric("bar", 594, "counter"),
        ]
        self.store_eap_items(trace_metrics)

        response = self.do_request(
            {
                "field": ["per_second(value,foo,counter,-)"],
                "dataset": self.dataset,
                "statsPeriod": "10m",
            }
        )
        assert response.status_code == 200, response.content
        assert response.data["data"] == [
            # Over ten minute period, 6 events / 600 seconds = 0.01 events per second
            {"per_second(value,foo,counter,-)": 0.01},
        ]

    def test_aggregation_multiple_embedded_same_metric_name(self) -> None:
        trace_metrics = [
            self.create_trace_metric("foo", 1, "distribution"),
            self.create_trace_metric("foo", 2, "distribution"),
            self.create_trace_metric("bar", 2, "counter"),
        ]
        self.store_eap_items(trace_metrics)

        response = self.do_request(
            {
                "field": [
                    "min(value,foo,distribution,-)",
                    "max(value,foo,distribution,-)",
                ],
                "dataset": self.dataset,
            }
        )
        assert response.status_code == 200, response.content
        assert response.data["data"] == [
            {
                "min(value,foo,distribution,-)": 1,
                "max(value,foo,distribution,-)": 2,
            },
        ]

    def test_aggregation_multiple_embedded_different_metric_name(self) -> None:
        trace_metrics = [
            self.create_trace_metric("foo", 1, "counter"),
            self.create_trace_metric("foo", 2, "counter"),
            self.create_trace_metric("bar", 4, "counter"),
            self.create_trace_metric("baz", 8, "gauge"),
        ]
        self.store_eap_items(trace_metrics)

        response = self.do_request(
            {
                "field": [
                    "sum(value,foo,counter,-)",
                    "sum(value,bar,counter,-)",
                    "count(value,baz,gauge,-)",
                    "per_second(value,foo,counter,-)",
                    "per_second(value,bar,counter,-)",
                    "per_second(value,baz,gauge,-)",
                ],
                "dataset": self.dataset,
                "project": self.project.id,
                "statsPeriod": "10m",
            }
        )
        assert response.status_code == 200, response.content
        assert response.data["data"] == [
            {
                "sum(value,foo,counter,-)": 3,
                "sum(value,bar,counter,-)": 4,
                "count(value,baz,gauge,-)": 1,
                "per_second(value,foo,counter,-)": pytest.approx(3 / 600, abs=0.001),
                "per_second(value,bar,counter,-)": pytest.approx(4 / 600, abs=0.001),
                "per_second(value,baz,gauge,-)": pytest.approx(1 / 600, abs=0.001),
            },
        ]

    def test_mixing_all_metrics_and_one_metric(self) -> None:
        response = self.do_request(
            {
                "field": [
                    "sum(value,foo,counter,-)",
                    "per_second(value)",
                ],
                "dataset": self.dataset,
                "project": self.project.id,
            }
        )
        assert response.status_code == 400, response.content
        assert response.data == {
            "detail": ErrorDetail(
                "Cannot aggregate all metrics and singlular metrics in the same query.",
                code="parse_error",
            )
        }

    @override_settings(SENTRY_MODE=SentryMode.SAAS)
    def test_no_project_sent_trace_metrics(self) -> None:
        project1 = self.create_project()
        project2 = self.create_project()

        request = {
            "field": [
                "timestamp",
                "metric.name",
                "metric.type",
                "value",
            ],
            "project": [project1.id, project2.id],
            "dataset": self.dataset,
            "sort": "-timestamp",
            "statsPeriod": "1h",
        }

        response = self.do_request(request)
        assert response.status_code == 200
        assert response.data["data"] == []

    @override_settings(SENTRY_MODE=SentryMode.SAAS)
    @mock.patch("sentry.utils.snuba_rpc.table_rpc", wraps=table_rpc)
    def test_sent_trace_metrics_project_optimization(self, mock_table_rpc: MagicMock) -> None:
        project1 = self.create_project()
        project2 = self.create_project()

        trace_metrics = [
            self.create_trace_metric("foo", 1, "counter", project=project1),
        ]
        self.store_eap_items(trace_metrics)

        response = self.do_request(
            {
                "field": [
                    "timestamp",
                    "metric.name",
                    "metric.type",
                    "value",
                ],
                "dataset": self.dataset,
                "project": [project1.id, project2.id],
            }
        )
        assert response.status_code == 200
        assert response.data["data"] == [
            {
                "id": mock.ANY,
                "timestamp": mock.ANY,
                "metric.name": "foo",
                "metric.type": "counter",
                "value": 1,
                "project.name": project1.slug,
            }
        ]

        mock_table_rpc.assert_called_once()
        assert mock_table_rpc.call_args.args[0][0].meta.project_ids == [project1.id]

    @mock.patch("sentry.utils.snuba_rpc.table_rpc", wraps=table_rpc)
    def test_histogram_aggregates_use_buckets(self, mock_table_rpc: MagicMock) -> None:
        response = self.do_request(
            {
                "field": [
                    "count(value,foo,histogram,-)",
                    "per_second(value,foo,histogram,-)",
                    "count(value,bar,distribution,-)",
                ],
                "project": self.project.id,
                "dataset": self.dataset,
            },
            features={"organizations:tracemetrics-otlp-histograms": True},
        )
        assert response.status_code == 200, response.content

        count, per_second, distribution_count = mock_table_rpc.call_args.args[0][0].columns
        histogram = TraceMetric(metric_name="foo", metric_type="histogram", metric_unit="-")
        for aggregation in [
            count.conditional_aggregation,
            per_second.formula.left.conditional_aggregation,
        ]:
            assert aggregation.key.name == "sentry.value"
            assert aggregation.filter == histogram.get_filter()
        assert distribution_count.conditional_aggregation.key.name == "sentry.project_id"

    def test_histogram_unsupported_function(self) -> None:
        response = self.do_request(
            {
                "field": ["count_unique(value,foo,histogram,-)"],
                "project": self.project.id,
                "dataset": self.dataset,
            },
            features={"organizations:tracemetrics-otlp-histograms": True},
        )
        assert response.status_code == 400, response.content

    def test_histogram_unsupported_attribute(self) -> None:
        response = self.do_request(
            {
                "field": ["count(metric.name,foo,histogram,-)"],
                "project": self.project.id,
                "dataset": self.dataset,
            },
            features={"organizations:tracemetrics-otlp-histograms": True},
        )
        assert response.status_code == 400, response.content

    def test_histogram_aggregates_require_flag(self) -> None:
        response = self.do_request(
            {
                "field": ["count(value,foo,histogram,-)"],
                "project": self.project.id,
                "dataset": self.dataset,
            }
        )
        assert response.status_code == 400, response.content

    def test_histogram_formulas_require_flag(self) -> None:
        response = self.do_request(
            {
                "field": ["per_second(value,foo,histogram,-)"],
                "project": self.project.id,
                "dataset": self.dataset,
            }
        )
        assert response.status_code == 400, response.content

    def test_aggregate_with_unit_returns_unit_in_meta(self) -> None:
        """Test that when a unit is specified in the aggregate, it appears in meta["units"]."""
        trace_metrics = [
            self.create_trace_metric(
                "request_duration", 100.0, "distribution", metric_unit="millisecond"
            ),
            self.create_trace_metric(
                "request_duration", 200.0, "distribution", metric_unit="second"
            ),
        ]
        self.store_eap_items(trace_metrics)

        response = self.do_request(
            {
                "field": ["avg(value,request_duration,distribution,millisecond)"],
                "project": self.project.id,
                "dataset": self.dataset,
                "statsPeriod": "10m",
            }
        )
        assert response.status_code == 200, response.content
        data = response.data["data"]
        meta = response.data["meta"]

        assert len(data) == 1
        assert data[0]["avg(value,request_duration,distribution,millisecond)"] == 100.0

        # The field type should be "duration"
        assert meta["fields"]["avg(value,request_duration,distribution,millisecond)"] == "duration"

        # The unit should be returned in meta["units"]
        assert "units" in meta, "meta should contain 'units' key"
        assert (
            meta["units"]["avg(value,request_duration,distribution,millisecond)"] == "millisecond"
        )

    def test_attribute_aggregates_keep_the_attribute_type(self) -> None:
        """The metric unit belongs to `value`; aggregates of other attributes keep their own type."""
        trace_metrics = [
            self.create_trace_metric(
                "browser.web_vital.lcp",
                100.0,
                "distribution",
                metric_unit="millisecond",
                attributes={"score.ratio.lcp": 0.5},
            ),
            self.create_trace_metric(
                "browser.web_vital.lcp",
                300.0,
                "distribution",
                metric_unit="millisecond",
                attributes={"score.ratio.lcp": 1.0},
            ),
        ]
        self.store_eap_items(trace_metrics)

        percentage = (
            "avg(tags[score.ratio.lcp,percentage],browser.web_vital.lcp,distribution,millisecond)"
        )
        number = "avg(tags[score.ratio.lcp,number],browser.web_vital.lcp,distribution,millisecond)"
        value = "avg(value,browser.web_vital.lcp,distribution,millisecond)"
        count = (
            "count(tags[score.ratio.lcp,percentage],browser.web_vital.lcp,distribution,millisecond)"
        )
        rate = "per_second(tags[score.ratio.lcp,percentage],browser.web_vital.lcp,distribution,millisecond)"
        response = self.do_request(
            {
                "field": [percentage, number, value, count, rate],
                "project": self.project.id,
                "dataset": self.dataset,
                "statsPeriod": "10m",
            }
        )
        assert response.status_code == 200, response.content
        data = response.data["data"]
        meta = response.data["meta"]

        assert len(data) == 1
        assert data[0][percentage] == 0.75
        assert data[0][number] == 0.75
        assert data[0][value] == 200.0
        assert data[0][count] == 2

        assert meta["fields"][percentage] == "percentage"
        assert meta["fields"][number] == "number"
        assert meta["fields"][value] == "duration"
        assert meta["fields"][count] == "integer"
        assert meta["fields"][rate] == "rate"
        assert meta["units"][percentage] is None
        assert meta["units"][number] is None
        assert meta["units"][value] == "millisecond"

    def test_count_aggregates_return_number_in_meta(self) -> None:
        trace_metrics = [
            self.create_trace_metric(
                "request_duration", 100.0, "distribution", metric_unit="millisecond"
            ),
            self.create_trace_metric(
                "request_duration", 200.0, "distribution", metric_unit="second"
            ),
        ]
        self.store_eap_items(trace_metrics)

        response = self.do_request(
            {
                "field": [
                    "count(value,request_duration,distribution,millisecond)",
                    "count_unique(value,request_duration,distribution,millisecond)",
                ],
                "project": self.project.id,
                "dataset": self.dataset,
                "statsPeriod": "10m",
            }
        )
        assert response.status_code == 200, response.content
        data = response.data["data"]
        meta = response.data["meta"]

        assert len(data) == 1
        assert data[0]["count(value,request_duration,distribution,millisecond)"] == 1

        # The field type should be "integer"
        assert meta["fields"]["count(value,request_duration,distribution,millisecond)"] == "integer"
        assert (
            meta["fields"]["count_unique(value,request_duration,distribution,millisecond)"]
            == "integer"
        )

        # There should be no unit in meta["units"]
        assert "units" in meta, "meta should contain 'units' key"
        assert meta["units"]["count(value,request_duration,distribution,millisecond)"] is None
        assert (
            meta["units"]["count_unique(value,request_duration,distribution,millisecond)"] is None
        )

    def test_aggregate_without_unit_returns_null_unit_in_meta(self) -> None:
        """Test that when no unit is specified (using '-'), meta["units"] is null for that field."""
        trace_metrics = [
            self.create_trace_metric("request_count", 5.0, "counter"),
            self.create_trace_metric("request_count", 3.0, "counter"),
        ]
        self.store_eap_items(trace_metrics)

        response = self.do_request(
            {
                "field": ["sum(value,request_count,counter,-)"],
                "project": self.project.id,
                "dataset": self.dataset,
                "statsPeriod": "10m",
            }
        )
        assert response.status_code == 200, response.content
        meta = response.data["meta"]

        # The field type should be "number"
        assert meta["fields"]["sum(value,request_count,counter,-)"] == "number"

        # When unit is "-", the units value should be null
        assert "units" in meta, "meta should contain 'units' key"
        assert meta["units"]["sum(value,request_count,counter,-)"] is None

    def test_aggregate_with_unit_filters_for_correct_items(self) -> None:
        trace_metrics = [
            self.create_trace_metric(
                "request_duration", 100.0, "distribution", metric_unit="millisecond"
            ),
            self.create_trace_metric(
                "request_duration", 200.0, "distribution", metric_unit="second"
            ),
            self.create_trace_metric(
                "request_duration", 300.0, "distribution", metric_unit="millisecond"
            ),
        ]
        self.store_eap_items(trace_metrics)

        response = self.do_request(
            {
                "field": ["count(value,request_duration,distribution,millisecond)"],
                "project": self.project.id,
                "dataset": self.dataset,
                "statsPeriod": "10m",
            }
        )
        assert response.status_code == 200, response.content
        data = response.data["data"]

        assert len(data) == 1
        assert data[0]["count(value,request_duration,distribution,millisecond)"] == 2

    def test_aggregate_with_placeholder_unit_selects_all_items(self) -> None:
        trace_metrics = [
            self.create_trace_metric("request_duration", 100.0, "distribution"),
            self.create_trace_metric(
                "request_duration", 200.0, "distribution", metric_unit="millisecond"
            ),
            self.create_trace_metric(
                "request_duration", 300.0, "distribution", metric_unit="second"
            ),
        ]
        self.store_eap_items(trace_metrics)

        response = self.do_request(
            {
                "field": ["count(value,request_duration,distribution,-)"],
                "project": self.project.id,
                "dataset": self.dataset,
                "statsPeriod": "10m",
            }
        )
        assert response.status_code == 200, response.content
        data = response.data["data"]

        assert len(data) == 1
        assert data[0]["count(value,request_duration,distribution,-)"] == 3

    def test_aggregate_with_none_unit_defined_only_selects_items_with_no_unit(self) -> None:
        trace_metrics = [
            self.create_trace_metric("request_duration", 100.0, "distribution"),
            self.create_trace_metric(
                "request_duration", 200.0, "distribution", metric_unit="millisecond"
            ),
            self.create_trace_metric(
                "request_duration", 300.0, "distribution", metric_unit="second"
            ),
        ]
        self.store_eap_items(trace_metrics)

        response = self.do_request(
            {
                "field": ["count(value,request_duration,distribution,none)"],
                "project": self.project.id,
                "dataset": self.dataset,
                "statsPeriod": "10m",
            }
        )
        assert response.status_code == 200, response.content
        data = response.data["data"]

        assert len(data) == 1
        assert data[0]["count(value,request_duration,distribution,none)"] == 1

    def test_aggregation_with_none_includes_items_with_none_explicitly_set(self) -> None:
        trace_metrics = [
            self.create_trace_metric(
                "request_duration", 100.0, "distribution", metric_unit="millisecond"
            ),
            self.create_trace_metric("request_duration", 200.0, "distribution", metric_unit="none"),
        ]
        self.store_eap_items(trace_metrics)

        response = self.do_request(
            {
                "field": ["count(value,request_duration,distribution,none)"],
                "project": self.project.id,
                "dataset": self.dataset,
                "statsPeriod": "10m",
            }
        )
        assert response.status_code == 200, response.content
        data = response.data["data"]

        assert len(data) == 1
        assert data[0]["count(value,request_duration,distribution,none)"] == 1

    def test_count_if_with_arbitrary_search_term(self) -> None:
        trace_metrics = [
            self.create_trace_metric("request_duration", 200.0, "distribution", metric_unit="none"),
            self.create_trace_metric(
                "request_duration",
                200.0,
                "distribution",
                metric_unit="none",
                attributes={"release": "abcdef"},
            ),
        ]
        self.store_eap_items(trace_metrics)

        response = self.do_request(
            {
                "field": ["count_if(`release:abcdef`,value,request_duration,distribution,none)"],
                "project": self.project.id,
                "dataset": self.dataset,
                "statsPeriod": "10m",
            }
        )
        assert response.status_code == 200, response.content
        data = response.data["data"]

        assert len(data) == 1
        assert data[0]["count_if(`release:abcdef`,value,request_duration,distribution,none)"] == 1

    def test_count_if_with_quotes(self) -> None:
        trace_metrics = [
            self.create_trace_metric("request_duration", 200.0, "distribution", metric_unit="none"),
            self.create_trace_metric(
                "request_duration",
                200.0,
                "distribution",
                metric_unit="none",
                attributes={"agent_name": "Agent Run"},
            ),
        ]
        self.store_eap_items(trace_metrics)

        response = self.do_request(
            {
                "field": [
                    'equation|count_if(`agent_name:"Agent Run"`,value,request_duration,distribution,none)'
                ],
                "project": self.project.id,
                "dataset": self.dataset,
                "statsPeriod": "10m",
            }
        )
        assert response.status_code == 200, response.content
        data = response.data["data"]

        assert len(data) == 1
        assert (
            data[0][
                'equation|count_if(`agent_name:"Agent Run"`,value,request_duration,distribution,none)'
            ]
            == 1
        )

    def test_count_if_in_equation(self) -> None:
        trace_metrics = [
            self.create_trace_metric("request_duration", 200.0, "distribution", metric_unit="none"),
            self.create_trace_metric(
                "request_duration",
                200.0,
                "distribution",
                metric_unit="none",
                attributes={"release": "abcdef"},
            ),
        ]
        self.store_eap_items(trace_metrics)

        response = self.do_request(
            {
                "field": [
                    "equation|count_if(`release:abcdef`,value,request_duration,distribution,none) + count_if(`!release:abcdef`,value,request_duration,distribution,none)",
                ],
                "project": self.project.id,
                "dataset": self.dataset,
                "statsPeriod": "10m",
            }
        )
        assert response.status_code == 200, response.content
        data = response.data["data"]

        assert len(data) == 1
        assert (
            data[0][
                "equation|count_if(`release:abcdef`,value,request_duration,distribution,none) + count_if(`!release:abcdef`,value,request_duration,distribution,none)"
            ]
            == 2
        )

    def test_p50_if_with_arbitrary_search_term(self) -> None:
        trace_metrics = [
            self.create_trace_metric(
                "request_duration", 1000000.0, "distribution", metric_unit="none"
            ),
            self.create_trace_metric(
                "request_duration",
                200.0,
                "distribution",
                metric_unit="none",
                attributes={"release": "abcdef", "foobar": "barfoo"},
            ),
        ]
        self.store_eap_items(trace_metrics)

        response = self.do_request(
            {
                "field": [
                    "p50_if(`release:abcdef and foobar:barfoo`,value,request_duration,distribution,none)"
                ],
                "project": self.project.id,
                "dataset": self.dataset,
                "statsPeriod": "10m",
            }
        )
        assert response.status_code == 200, response.content
        data = response.data["data"]

        assert len(data) == 1
        assert (
            data[0][
                "p50_if(`release:abcdef and foobar:barfoo`,value,request_duration,distribution,none)"
            ]
            == 200
        )

    def test_errors_if_query_in_query(self) -> None:
        trace_metrics = [
            self.create_trace_metric(
                "request_duration", 1000000.0, "distribution", metric_unit="none"
            ),
            self.create_trace_metric(
                "request_duration",
                200.0,
                "distribution",
                metric_unit="none",
                attributes={"release": "abcdef", "foobar": "barfoo"},
            ),
        ]
        self.store_eap_items(trace_metrics)

        response = self.do_request(
            {
                "field": [
                    "p50_if(`release:abcdef and foobar:barfoo p50(`test`, test, test)`,value,request_duration,distribution,none)"
                ],
                "project": self.project.id,
                "dataset": self.dataset,
                "statsPeriod": "10m",
            }
        )
        assert response.status_code == 400, response.content

    def test_per_second_formula_with_arbitrary_search_term(self) -> None:
        # Store 6 trace metrics over a 10 minute period
        self.store_eap_items(
            [
                self.create_trace_metric(
                    "test_metric", 1.0, "counter", attributes={"release": "abcdef"}
                )
                for _ in range(6)
            ]
        )
        # Store one more without the attribute
        self.store_eap_items(
            [self.create_trace_metric("test_metric", 1.0, "counter") for _ in range(6)]
        )

        response = self.do_request(
            {
                "metricName": "test_metric",
                "metricType": "counter",
                "field": ["per_second_if(`release:abcdef`,value)"],
                "project": self.project.id,
                "dataset": self.dataset,
                "statsPeriod": "10m",
            }
        )
        assert response.status_code == 200, response.content
        data = response.data["data"]
        meta = response.data["meta"]
        assert len(data) == 1
        assert (
            data[0]["per_second_if(`release:abcdef`,value)"] == 0.01
        )  # Over ten minute period, 6 events / 600 seconds = 0.01 events per second
        assert meta["fields"]["per_second_if(`release:abcdef`,value)"] == "rate"
        assert meta["units"]["per_second_if(`release:abcdef`,value)"] == "1/second"
        assert meta["dataset"] == "tracemetrics"

    def test_per_minute_formula_with_arbitrary_search_term(self) -> None:
        # Store 6 trace metrics over a 10 minute period
        self.store_eap_items(
            [
                self.create_trace_metric(
                    "test_metric", 1.0, "counter", attributes={"release": "abcdef"}
                )
                for _ in range(6)
            ]
        )
        # Store one more without the attribute
        self.store_eap_items(
            [self.create_trace_metric("test_metric", 1.0, "counter") for _ in range(6)]
        )

        response = self.do_request(
            {
                "metricName": "test_metric",
                "metricType": "counter",
                "field": ["per_minute_if(`release:abcdef`,value)"],
                "project": self.project.id,
                "dataset": self.dataset,
                "statsPeriod": "10m",
            }
        )
        assert response.status_code == 200, response.content
        data = response.data["data"]
        meta = response.data["meta"]
        assert len(data) == 1
        assert data[0]["per_minute_if(`release:abcdef`,value)"] == 0.6
        assert meta["fields"]["per_minute_if(`release:abcdef`,value)"] == "rate"
        assert meta["units"]["per_minute_if(`release:abcdef`,value)"] == "1/minute"
        assert meta["dataset"] == "tracemetrics"

    def test_segment_name_mapped_to_transaction(self) -> None:
        trace_metrics = [
            self.create_trace_metric(
                "request_duration",
                100.0,
                "distribution",
                attributes={"sentry.segment.name": "/api/users"},
            ),
            self.create_trace_metric(
                "request_duration",
                200.0,
                "distribution",
                attributes={"sentry.segment.name": "/api/orders"},
            ),
            self.create_trace_metric(
                "request_duration",
                300.0,
                "distribution",
                attributes={"sentry.segment.name": "/api/users"},
            ),
        ]
        self.store_eap_items(trace_metrics)

        response = self.do_request(
            {
                "field": ["transaction", "sum(value)"],
                "query": "transaction:/api/users",
                "orderby": "transaction",
                "dataset": self.dataset,
            }
        )
        assert response.status_code == 200, response.content
        data = response.data["data"]
        assert len(data) == 1
        assert data[0]["transaction"] == "/api/users"
        assert data[0]["sum(value)"] == 400

    def test_profile_id_mapped(self) -> None:
        profile_id = "4c79f60c11214eb38604f4ae0781bfb0"
        self.store_eap_items(
            [
                self.create_trace_metric(
                    "browser.web_vital.lcp",
                    100.0,
                    "distribution",
                    attributes={"sentry.profile_id": profile_id},
                ),
                self.create_trace_metric("browser.web_vital.lcp", 200.0, "distribution"),
            ]
        )

        response = self.do_request(
            {
                "field": ["profile.id", "value"],
                "query": f"profile.id:{profile_id}",
                "dataset": self.dataset,
            }
        )
        assert response.status_code == 200, response.content
        data = response.data["data"]
        assert len(data) == 1
        assert data[0]["profile.id"] == profile_id
        assert data[0]["value"] == 100

    def _create_web_vital_score(
        self, vital: str, ratio: float, transaction: str = "/"
    ) -> TraceItem:
        return self.create_trace_metric(
            f"browser.web_vital.{vital}",
            1000.0,
            "distribution",
            attributes={"sentry.segment.name": transaction, f"score.ratio.{vital}": ratio},
        )

    def test_web_vital_total_performance_score(self) -> None:
        self.store_eap_items(
            [
                self._create_web_vital_score("lcp", 1.0),
                self._create_web_vital_score("cls", 0.5),
                # a vital without a score ratio must not affect the score
                self.create_trace_metric("browser.web_vital.lcp", 1000.0, "distribution"),
            ]
        )

        response = self.do_request(
            {
                "field": ["performance_score()"],
                "project": self.project.id,
                "dataset": self.dataset,
            }
        )

        assert response.status_code == 200, response.content
        data = response.data["data"]
        meta = response.data["meta"]
        assert len(data) == 1
        # only LCP (weight 0.30) and CLS (weight 0.15) have data, so the other weights drop out
        expected = (1.0 * 0.30 + 0.5 * 0.15) / (0.30 + 0.15)
        assert data[0]["performance_score()"] == pytest.approx(expected)
        assert meta["fields"]["performance_score()"] == "percentage"

    def test_web_vital_total_performance_score_legacy_argument(self) -> None:
        # Queries saved before the argument was dropped still resolve, and the argument is ignored
        self.store_eap_items([self._create_web_vital_score("lcp", 0.5)])

        response = self.do_request(
            {
                "field": ["performance_score(measurements.score.total)"],
                "project": self.project.id,
                "dataset": self.dataset,
            }
        )

        assert response.status_code == 200, response.content
        data = response.data["data"]
        assert len(data) == 1
        assert data[0]["performance_score(measurements.score.total)"] == pytest.approx(0.5)

    def test_web_vital_total_performance_score_without_data(self) -> None:
        response = self.do_request(
            {
                "field": ["performance_score()"],
                "project": self.project.id,
                "dataset": self.dataset,
            }
        )

        assert response.status_code == 200, response.content
        data = response.data["data"]
        assert len(data) == 1
        assert data[0]["performance_score()"] is None

    def test_web_vital_total_opportunity_score(self) -> None:
        self.store_eap_items(
            [
                self._create_web_vital_score("lcp", 0.5, transaction="/slow"),
                self._create_web_vital_score("lcp", 0.5, transaction="/slow"),
                self._create_web_vital_score("lcp", 1.0, transaction="/fast"),
            ]
        )

        response = self.do_request(
            {
                "field": ["transaction", "opportunity_score()"],
                "orderby": "-opportunity_score()",
                "project": self.project.id,
                "dataset": self.dataset,
            }
        )

        assert response.status_code == 200, response.content
        data = response.data["data"]
        assert len(data) == 2
        assert data[0]["transaction"] == "/slow"
        # (2 scores - 1.0 total ratio) / 3 scores overall; LCP is the only vital with data, so
        # it carries the full weight
        assert data[0]["opportunity_score()"] == pytest.approx(1 / 3)
        assert data[1]["transaction"] == "/fast"
        assert data[1]["opportunity_score()"] == pytest.approx(0)

    def test_web_vital_scores_alongside_metric_aggregates(self) -> None:
        # Regression guard: the query level metric filter must include the metrics the score
        # formulas read, not only the metrics named by the plain aggregates.
        self.store_eap_items(
            [
                self._create_web_vital_score("lcp", 0.5),
                self._create_web_vital_score("cls", 0.25),
                self.create_trace_metric("request_count", 3, "counter"),
            ]
        )

        response = self.do_request(
            {
                "field": [
                    "sum(value,request_count,counter,-)",
                    "avg(tags[score.ratio.lcp,number],browser.web_vital.lcp,distribution,-)",
                    "performance_score()",
                ],
                "project": self.project.id,
                "dataset": self.dataset,
            }
        )

        assert response.status_code == 200, response.content
        data = response.data["data"]
        assert len(data) == 1
        assert data[0]["sum(value,request_count,counter,-)"] == 3
        assert data[0][
            "avg(tags[score.ratio.lcp,number],browser.web_vital.lcp,distribution,-)"
        ] == pytest.approx(0.5)
        expected = (0.5 * 0.30 + 0.25 * 0.15) / (0.30 + 0.15)
        assert data[0]["performance_score()"] == pytest.approx(expected)
