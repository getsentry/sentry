import threading
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any
from unittest import mock
from unittest.mock import MagicMock

import pytest
from django.urls import reverse
from rest_framework.response import Response
from sentry_protos.snuba.v1.downsampled_storage_pb2 import DownsampledStorageConfig
from sentry_protos.snuba.v1.trace_item_attribute_pb2 import ExtrapolationMode

from sentry.api.endpoints.timeseries import IncompleteReason
from sentry.api.helpers.timeseries_cache import (
    TimeseriesCache,
    update_complete_through_cache,
    update_result_with_cache,
)
from sentry.cache import default_cache
from sentry.ingestion_delay.status import IngestionDelayStatus, IngestionStatus
from sentry.search.events.types import SnubaParams
from sentry.snuba.spans_rpc import Spans
from sentry.testutils.helpers.datetime import before_now, freeze_time
from sentry.utils.snuba_rpc import SnubaRPCBadRequest, _make_rpc_requests
from tests.snuba.api.endpoints.test_organization_events import OrganizationEventsEndpointTestBase
from tests.snuba.api.endpoints.test_organization_events_span_indexed import KNOWN_PREFLIGHT_ID

pytestmark = pytest.mark.sentry_metrics


def values_between(
    values: Sequence[Mapping[str, Any]], start: datetime, end: datetime
) -> list[Mapping[str, Any]]:
    start_ms = start.timestamp() * 1000
    end_ms = end.timestamp() * 1000
    return [row for row in values if start_ms <= row["timestamp"] < end_ms]


def narrowed_calls(timeseries_query: MagicMock) -> int:
    """How many top events timeseries queries only read the cache's refresh window."""
    return sum(
        1 for call in timeseries_query.call_args_list if call.kwargs["timeseries_start"] is not None
    )


def series_points(values: Sequence[Mapping[str, Any]]) -> list[tuple[float, Any]]:
    return [(float(row["timestamp"]), row["value"]) for row in values]


def build_expected_timeseries(
    start: datetime,
    interval: int,
    expected: Sequence[object],
    expected_comparison: Sequence[object] | None = None,
    ignore_accuracy: bool = False,
    sample_count: Sequence[object] | None = None,
    sample_rate: Sequence[object] | None = None,
    confidence: Sequence[object] | None = None,
    *,
    exceeds_query_range: Sequence[int] = (),
) -> list[dict[str, object]]:
    if expected_comparison is not None:
        assert len(expected_comparison) == len(expected)
    if ignore_accuracy:
        sample_count = [mock.ANY for val in expected]
        sample_rate = [mock.ANY for val in expected]
        confidence = [mock.ANY for val in expected]
    else:
        if sample_count is not None:
            assert len(sample_count) == len(expected)
        if sample_rate is not None:
            assert len(sample_rate) == len(expected)
        if confidence is not None:
            assert len(confidence) == len(expected)

    expected_value = []
    for index, value in enumerate(expected):
        current_value = {
            "incomplete": False,
            "timestamp": start.timestamp() * 1000 + interval * index,
            "value": value,
        }
        if index in exceeds_query_range:
            current_value["incomplete"] = True
            current_value["incompleteReason"] = IncompleteReason.EXCEEDS_QUERY_RANGE
        if expected_comparison is not None:
            current_value["comparisonValue"] = expected_comparison[index]
        if sample_count is not None:
            current_value["sampleCount"] = sample_count[index]
        if sample_rate is not None:
            current_value["sampleRate"] = sample_rate[index]
        if confidence is not None:
            current_value["confidence"] = confidence[index]
        expected_value.append(current_value)
    return expected_value


class AnyConfidence:
    def __eq__(self, o: object) -> bool:
        return o in ["high", "low"]


any_confidence = AnyConfidence()


class OrganizationEventsStatsSpansMetricsEndpointTest(OrganizationEventsEndpointTestBase):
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
        if features is None:
            features = {"organizations:discover-basic": True}
        features.update(self.features)
        with self.feature(features):
            return self.client_get(data=data, url=self.url if url is None else url)

    def test_count(self) -> None:
        self.assert_count("spans")

    def test_span_metrics_alias_count(self) -> None:
        self.assert_count("spansMetrics")

    def assert_count(self, dataset: str) -> None:
        event_counts = [6, 0, 6, 3, 0, 3]
        spans = []
        for hour, count in enumerate(event_counts):
            spans.extend(
                [
                    self.create_span(
                        {"description": "foo", "sentry_tags": {"status": "success"}},
                        start_ts=self.start + timedelta(hours=hour, minutes=minute),
                    )
                    for minute in range(count)
                ],
            )
        self.store_spans(spans)

        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1h",
                "yAxis": "count()",
                "project": self.project.id,
                "dataset": dataset,
            },
        )
        assert response.status_code == 200, response.content
        assert response.data["meta"] == {
            "dataset": "spans",
            "start": self.start.timestamp() * 1000,
            "end": self.end.timestamp() * 1000,
        }
        assert len(response.data["timeSeries"]) == 1
        timeseries = response.data["timeSeries"][0]
        assert len(timeseries["values"]) == 6
        assert timeseries["yAxis"] == "count()"
        assert timeseries["values"] == build_expected_timeseries(
            self.start,
            3_600_000,
            event_counts,
            sample_count=event_counts,
            sample_rate=[1 if val else None for val in event_counts],
            confidence=[any_confidence if val else None for val in event_counts],
        )
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "integer",
            "valueUnit": None,
            "interval": 3_600_000,
        }

    def test_buckets_clipped_by_requested_range_are_marked_incomplete(self) -> None:
        start = self.start + timedelta(minutes=30)
        end = self.start + timedelta(hours=3, minutes=30)
        self.store_spans(
            [
                self.create_span({"description": "foo"}, start_ts=self.start + offset)
                for offset in [
                    timedelta(minutes=10),
                    timedelta(minutes=40),
                    timedelta(hours=1, minutes=5),
                    timedelta(hours=2, minutes=5),
                    timedelta(hours=3, minutes=20),
                    timedelta(hours=3, minutes=40),
                ]
            ]
        )

        response = self._do_request(
            data={
                "start": start,
                "end": end,
                "interval": "1h",
                "yAxis": "count()",
                "project": self.project.id,
                "dataset": "spans",
            },
        )

        assert response.status_code == 200, response.content
        (timeseries,) = response.data["timeSeries"]
        assert timeseries["values"] == build_expected_timeseries(
            self.start,
            3_600_000,
            [1, 1, 1, 1],
            ignore_accuracy=True,
            exceeds_query_range=[0, 3],
        )

    def test_debug_param(self) -> None:
        self.user = self.create_user("user@example.com", is_superuser=False)
        self.create_team(organization=self.organization, members=[self.user])
        self.login_as(user=self.user)

        response = self._do_request(
            {
                "start": self.start,
                "end": self.end,
                "interval": "1h",
                "yAxis": "count()",
                "project": self.project.id,
                "dataset": "spans",
                "debug": True,
            },
        )
        assert response.status_code == 200, response.content
        # Debug should be ignored without superuser
        assert "debug_info" not in response.data["meta"]

        self.user = self.create_user("superuser@example.com", is_superuser=True)
        self.create_team(organization=self.organization, members=[self.user])
        self.login_as(user=self.user)

        response = self._do_request(
            {
                "start": self.start,
                "end": self.end,
                "interval": "1h",
                "yAxis": "count()",
                "project": self.project.id,
                "dataset": "spans",
                "debug": True,
            },
        )
        assert response.status_code == 200, response.content
        assert "debug_info" in response.data["meta"]
        # We should get the query back in the query key
        assert "expressions" in response.data["meta"]["debug_info"]["query"]

    def test_handle_nans_from_snuba(self) -> None:
        self.store_spans(
            [self.create_span({"description": "foo"}, start_ts=self.start)],
        )

        response = self._do_request(
            data={
                "yAxis": "avg(measurements.lcp)",
                "project": self.project.id,
                "dataset": "spans",
            },
        )
        assert response.status_code == 200, response.content

    def test_handle_nans_from_snuba_top_n(self) -> None:
        self.store_spans(
            [
                self.create_span(
                    {
                        "description": "foo",
                        "measurements": {"lcp": {"value": 1}},
                    },
                    start_ts=self.start,
                ),
                self.create_span({"description": "foo"}, start_ts=self.start),
                self.create_span({"description": "foo"}, start_ts=self.two_days_ago),
                self.create_span(
                    {
                        "description": "bar",
                        "measurements": {"lcp": {"value": 2}},
                    },
                    start_ts=self.start,
                ),
                self.create_span({"description": "bar"}, start_ts=self.start),
                self.create_span({"description": "bar"}, start_ts=self.two_days_ago),
            ],
        )
        seven_days_ago = self.two_days_ago - timedelta(days=5)

        # The last 1d bucket ends at today's midnight; just after it, the bucket is incomplete.
        with freeze_time(self.day_ago + timedelta(days=1, hours=2)):
            response = self._do_request(
                data={
                    "groupBy": [
                        "span.description",
                        "p50(measurements.lcp)",
                        "avg(measurements.lcp)",
                    ],
                    "yAxis": ["p50(measurements.lcp)", "avg(measurements.lcp)"],
                    "project": self.project.id,
                    "dataset": "spans",
                    "excludeOther": 0,
                    "topEvents": 1,
                    "per_page": 50,
                    "interval": "1d",
                    "start": seven_days_ago,
                    "end": self.end,
                    "orderby": "-avg(measurements.lcp)",
                },
            )
        interval = 24 * 60 * 60 * 1000
        assert response.status_code == 200, response.content

        rounded_start = seven_days_ago.replace(hour=0, minute=0)
        rounded_end = rounded_start + timedelta(days=7)
        assert response.data["meta"] == {
            "dataset": "spans",
            "start": rounded_start.timestamp() * 1000,
            "end": rounded_end.timestamp() * 1000,
        }
        assert len(response.data["timeSeries"]) == 4
        timeseries = response.data["timeSeries"][0]
        assert len(timeseries["values"]) == 7
        assert timeseries["yAxis"] == "p50(measurements.lcp)"
        assert timeseries["values"] == build_expected_timeseries(
            rounded_start,
            interval,
            [0, 0, 0, 0, 0, 0, 2],
            ignore_accuracy=True,
            exceeds_query_range=[0, 6],
        )
        assert timeseries["groupBy"] == [{"key": "span.description", "value": "bar"}]
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueUnit": "millisecond",
            "valueType": "duration",
            "interval": interval,
            "isOther": False,
            "order": 0,
        }

        timeseries = response.data["timeSeries"][1]
        assert len(timeseries["values"]) == 7
        assert timeseries["yAxis"] == "avg(measurements.lcp)"
        assert timeseries["values"] == build_expected_timeseries(
            rounded_start,
            interval,
            [0, 0, 0, 0, 0, 0, 2],
            ignore_accuracy=True,
            exceeds_query_range=[0, 6],
        )
        assert timeseries["groupBy"] == [{"key": "span.description", "value": "bar"}]
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueUnit": "millisecond",
            "valueType": "duration",
            "interval": interval,
            "isOther": False,
            "order": 0,
        }

        timeseries = response.data["timeSeries"][2]
        assert len(timeseries["values"]) == 7
        assert timeseries["yAxis"] == "p50(measurements.lcp)"
        assert timeseries["values"] == build_expected_timeseries(
            rounded_start,
            interval,
            [0, 0, 0, 0, 0, 0, 1],
            ignore_accuracy=True,
            exceeds_query_range=[0, 6],
        )
        assert timeseries["groupBy"] is None
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueUnit": "millisecond",
            "valueType": "duration",
            "interval": interval,
            "isOther": True,
            "order": 1,
        }

        timeseries = response.data["timeSeries"][3]
        assert len(timeseries["values"]) == 7
        assert timeseries["yAxis"] == "avg(measurements.lcp)"
        assert timeseries["values"] == build_expected_timeseries(
            rounded_start,
            interval,
            [0, 0, 0, 0, 0, 0, 1],
            ignore_accuracy=True,
            exceeds_query_range=[0, 6],
        )
        assert timeseries["groupBy"] is None
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueUnit": "millisecond",
            "valueType": "duration",
            "interval": interval,
            "isOther": True,
            "order": 1,
        }

    def test_count_unique(self) -> None:
        event_counts = [6, 0, 6, 3, 0, 3]
        spans = []
        for hour, count in enumerate(event_counts):
            spans.extend(
                [
                    self.create_span(
                        {
                            "description": "foo",
                            "sentry_tags": {"status": "success"},
                            "tags": {"foo": f"foo-{minute}"},
                        },
                        start_ts=self.start + timedelta(hours=hour, minutes=minute),
                    )
                    for minute in range(count)
                ],
            )
        self.store_spans(spans)

        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1h",
                "yAxis": "count_unique(foo)",
                "project": self.project.id,
                "dataset": "spans",
            },
        )
        assert response.status_code == 200, response.content

        assert response.data["meta"] == {
            "dataset": "spans",
            "start": self.start.timestamp() * 1000,
            "end": self.end.timestamp() * 1000,
        }
        assert len(response.data["timeSeries"]) == 1
        timeseries = response.data["timeSeries"][0]
        assert len(timeseries["values"]) == 6
        assert timeseries["yAxis"] == "count_unique(foo)"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 3_600_000, event_counts, ignore_accuracy=True
        )
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "integer",
            "valueUnit": None,
            "interval": 3_600_000,
        }

    def test_p95(self) -> None:
        event_durations = [6, 0, 6, 3, 0, 3]
        self.store_spans(
            [
                self.create_span(
                    {"description": "foo", "sentry_tags": {"status": "success"}},
                    duration=duration,
                    start_ts=self.start + timedelta(hours=hour, minutes=1),
                )
                for hour, duration in enumerate(event_durations)
            ],
        )

        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1h",
                "yAxis": "p95()",
                "project": self.project.id,
                "dataset": "spans",
            },
        )
        assert response.status_code == 200, response.content

        assert response.data["meta"] == {
            "dataset": "spans",
            "start": self.start.timestamp() * 1000,
            "end": self.end.timestamp() * 1000,
        }
        assert len(response.data["timeSeries"]) == 1
        timeseries = response.data["timeSeries"][0]
        assert len(timeseries["values"]) == 6
        assert timeseries["yAxis"] == "p95()"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 3_600_000, event_durations, ignore_accuracy=True
        )
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueUnit": "millisecond",
            "valueType": "duration",
            "interval": 3_600_000,
        }

    def test_multiaxis(self) -> None:
        event_counts = [6, 0, 6, 3, 0, 3]
        spans = []
        for hour, count in enumerate(event_counts):
            spans.extend(
                [
                    self.create_span(
                        {
                            "description": "foo",
                            "sentry_tags": {"status": "success"},
                        },
                        duration=count,
                        start_ts=self.start + timedelta(hours=hour, minutes=minute),
                    )
                    for minute in range(count)
                ],
            )
        self.store_spans(spans)

        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1h",
                "yAxis": ["count()", "p95()"],
                "project": self.project.id,
                "dataset": "spans",
            },
        )
        assert response.status_code == 200, response.content

        assert response.data["meta"] == {
            "dataset": "spans",
            "start": self.start.timestamp() * 1000,
            "end": self.end.timestamp() * 1000,
        }
        assert len(response.data["timeSeries"]) == 2

        timeseries = response.data["timeSeries"][0]
        assert len(timeseries["values"]) == 6
        assert timeseries["yAxis"] == "count()"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 3_600_000, event_counts, ignore_accuracy=True
        )
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "integer",
            "valueUnit": None,
            "interval": 3_600_000,
        }

        timeseries = response.data["timeSeries"][1]
        assert len(timeseries["values"]) == 6
        assert timeseries["yAxis"] == "p95()"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 3_600_000, event_counts, ignore_accuracy=True
        )
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueUnit": "millisecond",
            "valueType": "duration",
            "interval": 3_600_000,
        }

    def test_top_events(self) -> None:
        self.store_spans(
            [
                self.create_span(
                    {"sentry_tags": {"transaction": "foo", "status": "success"}},
                    start_ts=self.start + timedelta(minutes=1),
                    duration=2001,
                ),
                self.create_span(
                    {"sentry_tags": {"transaction": "bar", "status": "success"}},
                    start_ts=self.start + timedelta(minutes=1),
                    duration=2000,
                ),
                self.create_span(
                    {"sentry_tags": {"transaction": "baz", "status": "success"}},
                    start_ts=self.start + timedelta(minutes=1),
                    duration=1999,
                ),
                self.create_span(
                    {"sentry_tags": {"transaction": "qux", "status": "success"}},
                    start_ts=self.start + timedelta(minutes=1),
                    duration=1998,
                ),
            ],
        )

        self.end = self.start + timedelta(minutes=6)
        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1m",
                "yAxis": "count()",
                "groupBy": ["transaction", "sum(span.self_time)"],
                "orderby": ["-sum(span.self_time)"],
                "project": self.project.id,
                "dataset": "spans",
                "excludeOther": 0,
                "topEvents": 2,
            },
        )
        assert response.status_code == 200, response.content

        assert response.data["meta"] == {
            "dataset": "spans",
            "start": self.start.timestamp() * 1000,
            "end": self.end.timestamp() * 1000,
        }
        assert len(response.data["timeSeries"]) == 3

        timeseries = response.data["timeSeries"][0]
        assert len(timeseries["values"]) == 6
        assert timeseries["yAxis"] == "count()"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 60_000, [0, 1, 0, 0, 0, 0], ignore_accuracy=True
        )
        assert timeseries["groupBy"] == [{"key": "transaction", "value": "foo"}]
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "integer",
            "valueUnit": None,
            "interval": 60_000,
            "isOther": False,
            "order": 0,
        }

        timeseries = response.data["timeSeries"][1]
        assert len(timeseries["values"]) == 6
        assert timeseries["yAxis"] == "count()"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 60_000, [0, 1, 0, 0, 0, 0], ignore_accuracy=True
        )
        assert timeseries["groupBy"] == [{"key": "transaction", "value": "bar"}]
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "integer",
            "valueUnit": None,
            "interval": 60_000,
            "isOther": False,
            "order": 1,
        }

        timeseries = response.data["timeSeries"][2]
        assert len(timeseries["values"]) == 6
        assert timeseries["yAxis"] == "count()"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 60_000, [0, 2, 0, 0, 0, 0], ignore_accuracy=True
        )
        assert timeseries["groupBy"] is None
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "integer",
            "valueUnit": None,
            "interval": 60_000,
            "isOther": True,
            "order": 2,
        }

    def test_top_events_orderby_not_in_groupby(self) -> None:
        self.store_spans(
            [
                self.create_span(
                    {"sentry_tags": {"transaction": "foo", "status": "success"}},
                    start_ts=self.start + timedelta(minutes=1),
                    duration=2001,
                ),
                self.create_span(
                    {"sentry_tags": {"transaction": "bar", "status": "success"}},
                    start_ts=self.start + timedelta(minutes=1),
                    duration=2000,
                ),
                self.create_span(
                    {"sentry_tags": {"transaction": "baz", "status": "success"}},
                    start_ts=self.start + timedelta(minutes=1),
                    duration=1999,
                ),
                self.create_span(
                    {"sentry_tags": {"transaction": "qux", "status": "success"}},
                    start_ts=self.start + timedelta(minutes=1),
                    duration=1998,
                ),
            ],
        )

        self.end = self.start + timedelta(minutes=6)
        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1m",
                "yAxis": "count()",
                "groupBy": ["transaction"],
                "orderby": ["-sum(span.self_time)"],
                "project": self.project.id,
                "dataset": "spans",
                "excludeOther": 0,
                "topEvents": 2,
            },
        )
        assert response.status_code == 400, response.content
        assert "orderby must also be in the selected columns or groupby" == response.data["detail"]

    def test_top_events_empty_orderby(self) -> None:
        """An empty orderby means "no sort", not "sort by the column named ''"."""
        self.store_spans(
            [
                self.create_span(
                    {"sentry_tags": {"transaction": "foo", "op": "http.client"}},
                    start_ts=self.start + timedelta(minutes=1),
                    duration=2001,
                ),
                self.create_span(
                    {"sentry_tags": {"transaction": "bar", "op": "http.client"}},
                    start_ts=self.start + timedelta(minutes=1),
                    duration=2000,
                ),
            ],
        )

        self.end = self.start + timedelta(minutes=6)
        for orderby in ([""], ["-"]):
            response = self._do_request(
                data={
                    "start": self.start,
                    "end": self.end,
                    "interval": "1m",
                    "yAxis": "count()",
                    "groupBy": ["transaction"],
                    "orderby": orderby,
                    "project": self.project.id,
                    "dataset": "spans",
                    "excludeOther": 0,
                    "topEvents": 2,
                },
            )
            assert response.status_code == 200, response.content
            assert len(response.data["timeSeries"]) > 0

    def test_top_events_orderby_is_timestamp(self) -> None:
        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1m",
                "yAxis": "count()",
                "groupBy": ["transaction"],
                "orderby": ["timestamp"],
                "project": self.project.id,
                "dataset": "spans",
                "excludeOther": 0,
                "topEvents": 2,
            },
        )
        assert response.status_code == 400, response.content
        assert "Cannot order by timestamp" == response.data["detail"]

    def test_top_events_with_none_as_groupby(self) -> None:
        self.store_spans(
            [
                self.create_span(
                    {"sentry_tags": {"transaction": "foo"}, "tags": {"foo": "a"}},
                    start_ts=self.start + timedelta(minutes=1),
                    duration=2001,
                ),
                self.create_span(
                    {"sentry_tags": {"transaction": "bar"}, "tags": {"foo": "b"}},
                    start_ts=self.start + timedelta(minutes=1),
                    duration=2000,
                ),
                # Without the foo tag this groupby will be None
                self.create_span(
                    {"sentry_tags": {"transaction": "baz"}},
                    start_ts=self.start + timedelta(minutes=1),
                    duration=1999,
                ),
            ],
        )

        self.end = self.start + timedelta(minutes=6)
        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1m",
                "yAxis": "count()",
                "groupBy": ["foo", "sum(span.self_time)"],
                "orderby": ["-sum(span.self_time)"],
                "project": self.project.id,
                "dataset": "spans",
                "excludeOther": 0,
                "topEvents": 3,
            },
        )
        assert response.status_code == 200, response.content

        assert response.data["meta"] == {
            "dataset": "spans",
            "start": self.start.timestamp() * 1000,
            "end": self.end.timestamp() * 1000,
        }
        assert len(response.data["timeSeries"]) == 3

        timeseries = response.data["timeSeries"][0]
        assert len(timeseries["values"]) == 6
        assert timeseries["yAxis"] == "count()"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 60_000, [0, 1, 0, 0, 0, 0], ignore_accuracy=True
        )
        assert timeseries["groupBy"] == [
            {"key": "foo", "value": "a"},
        ]
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "integer",
            "valueUnit": None,
            "interval": 60_000,
            "isOther": False,
            "order": 0,
        }

        timeseries = response.data["timeSeries"][1]
        assert len(timeseries["values"]) == 6
        assert timeseries["yAxis"] == "count()"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 60_000, [0, 1, 0, 0, 0, 0], ignore_accuracy=True
        )
        assert timeseries["groupBy"] == [
            {"key": "foo", "value": "b"},
        ]
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "integer",
            "valueUnit": None,
            "interval": 60_000,
            "isOther": False,
            "order": 1,
        }

        timeseries = response.data["timeSeries"][2]
        assert len(timeseries["values"]) == 6
        assert timeseries["yAxis"] == "count()"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 60_000, [0, 1, 0, 0, 0, 0], ignore_accuracy=True
        )
        assert timeseries["groupBy"] == [
            {"key": "foo", "value": None},
        ]
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "integer",
            "valueUnit": None,
            "interval": 60_000,
            "isOther": False,
            "order": 2,
        }

    def test_top_events_empty_other(self) -> None:
        self.store_spans(
            [
                self.create_span(
                    {"sentry_tags": {"transaction": transaction, "status": "success"}},
                    start_ts=self.start + timedelta(minutes=1),
                    duration=2000 if transaction == "foo" else 1999,
                )
                for transaction in ["foo", "bar"]
            ],
        )

        self.end = self.start + timedelta(minutes=6)
        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1m",
                "yAxis": "count()",
                "groupBy": ["transaction", "sum(span.self_time)"],
                "orderby": ["-sum(span.self_time)"],
                "project": self.project.id,
                "dataset": "spans",
                "excludeOther": 0,
                "topEvents": 2,
            },
        )
        assert response.status_code == 200, response.content

        assert response.data["meta"] == {
            "dataset": "spans",
            "start": self.start.timestamp() * 1000,
            "end": self.end.timestamp() * 1000,
        }
        assert len(response.data["timeSeries"]) == 2

        timeseries = response.data["timeSeries"][0]
        assert len(timeseries["values"]) == 6
        assert timeseries["yAxis"] == "count()"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 60_000, [0, 1, 0, 0, 0, 0], ignore_accuracy=True
        )
        assert timeseries["groupBy"] == [{"key": "transaction", "value": "foo"}]
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "integer",
            "valueUnit": None,
            "interval": 60_000,
            "isOther": False,
            "order": 0,
        }

        timeseries = response.data["timeSeries"][1]
        assert len(timeseries["values"]) == 6
        assert timeseries["yAxis"] == "count()"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 60_000, [0, 1, 0, 0, 0, 0], ignore_accuracy=True
        )
        assert timeseries["groupBy"] == [{"key": "transaction", "value": "bar"}]
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "integer",
            "valueUnit": None,
            "interval": 60_000,
            "isOther": False,
            "order": 1,
        }

    def test_top_events_exclude_other(self) -> None:
        self.store_spans(
            [
                self.create_span(
                    {"sentry_tags": {"transaction": transaction, "status": "success"}},
                    start_ts=self.start + timedelta(minutes=1),
                    duration=duration,
                )
                for transaction, duration in [("foo", 2000), ("bar", 1999), ("quz", 100)]
            ],
        )

        self.end = self.start + timedelta(minutes=6)
        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1m",
                "yAxis": "count()",
                "groupBy": ["transaction", "sum(span.self_time)"],
                "orderby": ["-sum(span.self_time)"],
                "project": self.project.id,
                "dataset": "spans",
                "excludeOther": 1,
                "topEvents": 2,
            },
        )
        assert response.status_code == 200, response.content

        assert response.data["meta"] == {
            "dataset": "spans",
            "start": self.start.timestamp() * 1000,
            "end": self.end.timestamp() * 1000,
        }
        assert len(response.data["timeSeries"]) == 2

        timeseries = response.data["timeSeries"][0]
        assert len(timeseries["values"]) == 6
        assert timeseries["yAxis"] == "count()"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 60_000, [0, 1, 0, 0, 0, 0], ignore_accuracy=True
        )
        assert timeseries["groupBy"] == [{"key": "transaction", "value": "foo"}]
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "integer",
            "valueUnit": None,
            "interval": 60_000,
            "isOther": False,
            "order": 0,
        }

        timeseries = response.data["timeSeries"][1]
        assert len(timeseries["values"]) == 6
        assert timeseries["yAxis"] == "count()"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 60_000, [0, 1, 0, 0, 0, 0], ignore_accuracy=True
        )
        assert timeseries["groupBy"] == [{"key": "transaction", "value": "bar"}]
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "integer",
            "valueUnit": None,
            "interval": 60_000,
            "isOther": False,
            "order": 1,
        }

    def test_top_events_multi_y_axis(self) -> None:
        self.store_spans(
            [
                self.create_span(
                    {"sentry_tags": {"transaction": transaction, "status": "success"}},
                    start_ts=self.start + timedelta(minutes=1),
                    duration=2000,
                )
                for transaction in ["foo", "bar", "baz"]
            ],
        )

        self.end = self.start + timedelta(minutes=6)
        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1m",
                "yAxis": ["count()", "p50(span.duration)"],
                "groupBy": ["transaction", "count()", "p50(span.duration)"],
                "orderby": ["transaction"],
                "project": self.project.id,
                "dataset": "spans",
                "excludeOther": 0,
                "topEvents": 2,
            },
        )
        assert response.status_code == 200, response.content

        assert response.data["meta"] == {
            "dataset": "spans",
            "start": self.start.timestamp() * 1000,
            "end": self.end.timestamp() * 1000,
        }
        assert len(response.data["timeSeries"]) == 6

        timeseries = response.data["timeSeries"][0]
        assert len(timeseries["values"]) == 6
        assert timeseries["yAxis"] == "count()"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 60_000, [0, 1, 0, 0, 0, 0], ignore_accuracy=True
        )
        assert timeseries["groupBy"] == [{"key": "transaction", "value": "bar"}]
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "integer",
            "valueUnit": None,
            "interval": 60_000,
            "isOther": False,
            "order": 0,
        }

        timeseries = response.data["timeSeries"][1]
        assert len(timeseries["values"]) == 6
        assert timeseries["yAxis"] == "p50(span.duration)"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 60_000, [0, 2000, 0, 0, 0, 0], ignore_accuracy=True
        )
        assert timeseries["groupBy"] == [{"key": "transaction", "value": "bar"}]
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueUnit": "millisecond",
            "valueType": "duration",
            "interval": 60_000,
            "isOther": False,
            "order": 0,
        }

        timeseries = response.data["timeSeries"][2]
        assert len(timeseries["values"]) == 6
        assert timeseries["yAxis"] == "count()"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 60_000, [0, 1, 0, 0, 0, 0], ignore_accuracy=True
        )
        assert timeseries["groupBy"] == [{"key": "transaction", "value": "baz"}]
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "integer",
            "valueUnit": None,
            "interval": 60_000,
            "isOther": False,
            "order": 1,
        }

        timeseries = response.data["timeSeries"][3]
        assert len(timeseries["values"]) == 6
        assert timeseries["yAxis"] == "p50(span.duration)"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 60_000, [0, 2000, 0, 0, 0, 0], ignore_accuracy=True
        )
        assert timeseries["groupBy"] == [{"key": "transaction", "value": "baz"}]
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueUnit": "millisecond",
            "valueType": "duration",
            "interval": 60_000,
            "isOther": False,
            "order": 1,
        }

        timeseries = response.data["timeSeries"][4]
        assert len(timeseries["values"]) == 6
        assert timeseries["yAxis"] == "count()"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 60_000, [0, 1, 0, 0, 0, 0], ignore_accuracy=True
        )
        assert timeseries["groupBy"] is None
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "integer",
            "valueUnit": None,
            "interval": 60_000,
            "isOther": True,
            "order": 2,
        }

        timeseries = response.data["timeSeries"][5]
        assert len(timeseries["values"]) == 6
        assert timeseries["yAxis"] == "p50(span.duration)"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 60_000, [0, 2000, 0, 0, 0, 0], ignore_accuracy=True
        )
        assert timeseries["groupBy"] is None
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueUnit": "millisecond",
            "valueType": "duration",
            "interval": 60_000,
            "isOther": True,
            "order": 2,
        }

    def test_top_events_with_project(self) -> None:
        projects = [self.create_project(), self.create_project()]
        spans = [
            self.create_span(
                {"sentry_tags": {"status": "success"}},
                start_ts=self.start + timedelta(minutes=1),
                project=project,
                duration=2000 - index,
            )
            for index, project in enumerate(projects)
        ]
        spans.append(
            self.create_span(
                {"segment_name": "baz", "sentry_tags": {"status": "success"}},
                start_ts=self.start + timedelta(minutes=1),
                duration=1,
            )
        )
        self.store_spans(spans)

        self.end = self.start + timedelta(minutes=6)
        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1m",
                "yAxis": "count()",
                "groupBy": ["project", "sum(span.self_time)"],
                "orderby": ["-sum(span.self_time)"],
                "dataset": "spans",
                "excludeOther": 0,
                "topEvents": 2,
            },
        )

        assert response.status_code == 200, response.content
        assert response.data["meta"] == {
            "dataset": "spans",
            "start": self.start.timestamp() * 1000,
            "end": self.end.timestamp() * 1000,
        }
        assert len(response.data["timeSeries"]) == 3

        timeseries = response.data["timeSeries"][0]
        assert len(timeseries["values"]) == 6
        assert timeseries["yAxis"] == "count()"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 60_000, [0, 1, 0, 0, 0, 0], ignore_accuracy=True
        )
        assert timeseries["groupBy"] == [{"key": "project", "value": projects[0].slug}]
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "integer",
            "valueUnit": None,
            "interval": 60_000,
            "isOther": False,
            "order": 0,
        }

        timeseries = response.data["timeSeries"][1]
        assert len(timeseries["values"]) == 6
        assert timeseries["yAxis"] == "count()"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 60_000, [0, 1, 0, 0, 0, 0], ignore_accuracy=True
        )
        assert timeseries["groupBy"] == [{"key": "project", "value": projects[1].slug}]
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "integer",
            "valueUnit": None,
            "interval": 60_000,
            "isOther": False,
            "order": 1,
        }

        timeseries = response.data["timeSeries"][2]
        assert len(timeseries["values"]) == 6
        assert timeseries["yAxis"] == "count()"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 60_000, [0, 1, 0, 0, 0, 0], ignore_accuracy=True
        )
        assert timeseries["groupBy"] is None
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "integer",
            "valueUnit": None,
            "interval": 60_000,
            "isOther": True,
            "order": 2,
        }

    def test_top_events_with_project_and_project_id(self) -> None:
        projects = [self.create_project(), self.create_project()]
        spans = [
            self.create_span(
                {"sentry_tags": {"status": "success"}},
                start_ts=self.start + timedelta(minutes=1),
                project=project,
                duration=2000 - index,
            )
            for index, project in enumerate(projects)
        ]
        spans.append(
            self.create_span(
                {"segment_name": "baz", "sentry_tags": {"status": "success"}},
                start_ts=self.start + timedelta(minutes=1),
            )
        )
        self.store_spans(spans)

        self.end = self.start + timedelta(minutes=6)
        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1m",
                "yAxis": "count()",
                "groupBy": ["project", "project.id", "sum(span.self_time)"],
                "orderby": ["-sum(span.self_time)"],
                "dataset": "spans",
                "excludeOther": 0,
                "topEvents": 2,
            },
        )
        assert response.status_code == 200, response.content
        assert response.data["meta"] == {
            "dataset": "spans",
            "start": self.start.timestamp() * 1000,
            "end": self.end.timestamp() * 1000,
        }
        assert len(response.data["timeSeries"]) == 3

        timeseries = response.data["timeSeries"][0]
        assert len(timeseries["values"]) == 6
        assert timeseries["yAxis"] == "count()"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 60_000, [0, 1, 0, 0, 0, 0], ignore_accuracy=True
        )
        assert timeseries["groupBy"] == [
            {"key": "project", "value": projects[0].slug},
            {"key": "project.id", "value": projects[0].id},
        ]
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "integer",
            "valueUnit": None,
            "interval": 60_000,
            "isOther": False,
            "order": 0,
        }

        timeseries = response.data["timeSeries"][1]
        assert len(timeseries["values"]) == 6
        assert timeseries["yAxis"] == "count()"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 60_000, [0, 1, 0, 0, 0, 0], ignore_accuracy=True
        )
        assert timeseries["groupBy"] == [
            {"key": "project", "value": projects[1].slug},
            {"key": "project.id", "value": projects[1].id},
        ]
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "integer",
            "valueUnit": None,
            "interval": 60_000,
            "isOther": False,
            "order": 1,
        }

        timeseries = response.data["timeSeries"][2]
        assert len(timeseries["values"]) == 6
        assert timeseries["yAxis"] == "count()"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 60_000, [0, 1, 0, 0, 0, 0], ignore_accuracy=True
        )
        assert timeseries["groupBy"] is None
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "integer",
            "valueUnit": None,
            "interval": 60_000,
            "isOther": True,
            "order": 2,
        }

    def test_top_events_with_no_data(self) -> None:
        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1m",
                "yAxis": "count()",
                "groupBy": ["project", "project.id", "sum(span.self_time)"],
                "orderby": ["-sum(span.self_time)"],
                "dataset": "spans",
                "excludeOther": 0,
                "topEvents": 2,
            },
        )
        assert response.status_code == 200, response.content

    def test_top_events_without_groupby(self) -> None:
        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1h",
                "yAxis": ["count()"],
                "orderby": ["-count()"],
                "topEvents": 5,
                "dataset": "spans",
            },
        )

        assert response.status_code == 400, response.content
        assert "groupBy is a required" in response.data["detail"]

    def test_count_extrapolation(self) -> None:
        event_counts = [6, 0, 6, 3, 0, 3]
        spans = []
        for hour, count in enumerate(event_counts):
            spans.extend(
                [
                    self.create_span(
                        {
                            "description": "foo",
                            "sentry_tags": {"status": "success"},
                            "measurements": {"client_sample_rate": {"value": 0.1}},
                        },
                        start_ts=self.start + timedelta(hours=hour, minutes=minute),
                    )
                    for minute in range(count)
                ],
            )
        self.store_spans(spans)

        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1h",
                "yAxis": "count()",
                "project": self.project.id,
                "dataset": "spans",
            },
        )
        assert response.status_code == 200, response.content
        assert response.data["meta"] == {
            "dataset": "spans",
            "start": self.start.timestamp() * 1000,
            "end": self.end.timestamp() * 1000,
        }
        assert len(response.data["timeSeries"]) == 1

        timeseries = response.data["timeSeries"][0]
        assert len(timeseries["values"]) == 6
        assert timeseries["yAxis"] == "count()"
        assert timeseries["values"] == build_expected_timeseries(
            self.start,
            3_600_000,
            [val * 10 for val in event_counts],
            sample_count=event_counts,
            sample_rate=[pytest.approx(0.1) if val else None for val in event_counts],
            confidence=["low" if val else None for val in event_counts],
        )
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "integer",
            "valueUnit": None,
            "interval": 3_600_000,
        }

    def test_confidence_is_set(self) -> None:
        event_counts = [6, 0, 6, 3, 0, 3]
        spans = []
        for hour, count in enumerate(event_counts):
            spans.extend(
                [
                    self.create_span(
                        {
                            "description": "foo",
                            "sentry_tags": {"status": "success"},
                            "measurements": {"client_sample_rate": {"value": 0.1}},
                        },
                        start_ts=self.start + timedelta(hours=hour, minutes=minute),
                    )
                    for minute in range(count)
                ],
            )
        self.store_spans(spans)

        y_axes = [
            "count()",
            "count(span.duration)",
            "sum(span.duration)",
            "avg(span.duration)",
            "p50(span.duration)",
            "p75(span.duration)",
            "p90(span.duration)",
            "p95(span.duration)",
            "p99(span.duration)",
        ]

        for y_axis in y_axes:
            response = self._do_request(
                data={
                    "start": self.start,
                    "end": self.end,
                    "interval": "1h",
                    "yAxis": y_axis,
                    "project": self.project.id,
                    "dataset": "spans",
                },
            )
            assert response.status_code == 200, (y_axis, response.content)
            assert response.data["meta"] == {
                "dataset": "spans",
                "start": self.start.timestamp() * 1000,
                "end": self.end.timestamp() * 1000,
            }
            assert len(response.data["timeSeries"]) == 1

            timeseries = response.data["timeSeries"][0]
            assert len(timeseries["values"]) == 6
            assert timeseries["yAxis"] == y_axis
            if y_axis.startswith("count"):
                expected_values = [val * 10 for val in event_counts]
            elif y_axis == "sum(span.duration)":
                expected_values = [val * 10000 for val in event_counts]
            else:
                expected_values = [1000 if val else 0 for val in event_counts]
            assert timeseries["values"] == build_expected_timeseries(
                self.start,
                3_600_000,
                expected_values,
                sample_count=event_counts,
                sample_rate=[pytest.approx(0.1) if val else None for val in event_counts],
                confidence=[any_confidence if val else None for val in event_counts],
            ), y_axis

    def test_extrapolation_with_multiaxis(self) -> None:
        event_counts = [6, 0, 6, 3, 0, 3]
        spans = []
        for hour, count in enumerate(event_counts):
            spans.extend(
                [
                    self.create_span(
                        {
                            "description": "foo",
                            "sentry_tags": {"status": "success"},
                            "measurements": {"client_sample_rate": {"value": 0.1}},
                        },
                        duration=count,
                        start_ts=self.start + timedelta(hours=hour, minutes=minute),
                    )
                    for minute in range(count)
                ],
            )
        self.store_spans(spans)

        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1h",
                "yAxis": ["count()", "p95()"],
                "project": self.project.id,
                "dataset": "spans",
            },
        )
        assert response.status_code == 200, response.content
        assert response.data["meta"] == {
            "dataset": "spans",
            "start": self.start.timestamp() * 1000,
            "end": self.end.timestamp() * 1000,
        }
        assert len(response.data["timeSeries"]) == 2

        for index, y_axis in enumerate(["count()", "p95()"]):
            timeseries = response.data["timeSeries"][index]
            assert len(timeseries["values"]) == 6
            assert timeseries["yAxis"] == y_axis
            assert timeseries["values"] == build_expected_timeseries(
                self.start,
                3_600_000,
                [val * 10 if y_axis == "count()" else val for val in event_counts],
                sample_count=event_counts,
                sample_rate=[pytest.approx(0.1) if val else None for val in event_counts],
                confidence=[any_confidence if val else None for val in event_counts],
            )

    def test_top_events_with_extrapolation(self) -> None:
        self.store_spans(
            [
                self.create_span(
                    {
                        "sentry_tags": {"transaction": "foo", "status": "success"},
                        "measurements": {"client_sample_rate": {"value": 0.1}},
                    },
                    start_ts=self.start + timedelta(minutes=1),
                    duration=2000,
                ),
                self.create_span(
                    {
                        "sentry_tags": {"transaction": "bar", "status": "success"},
                        "measurements": {"client_sample_rate": {"value": 0.1}},
                    },
                    start_ts=self.start + timedelta(minutes=1),
                    duration=1999,
                ),
                self.create_span(
                    {
                        "segment_name": "baz",
                        "sentry_tags": {"status": "success"},
                        "measurements": {"client_sample_rate": {"value": 0.1}},
                    },
                    start_ts=self.start + timedelta(minutes=1),
                    duration=1998,
                ),
            ],
        )
        event_counts = [0, 1, 0, 0, 0, 0]

        self.end = self.start + timedelta(minutes=6)
        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1m",
                "yAxis": "count()",
                "groupBy": ["transaction", "sum(span.self_time)"],
                "orderby": ["-sum(span.self_time)"],
                "project": self.project.id,
                "dataset": "spans",
                "excludeOther": 0,
                "topEvents": 2,
            },
        )
        assert response.status_code == 200, response.content
        assert response.data["meta"] == {
            "dataset": "spans",
            "start": self.start.timestamp() * 1000,
            "end": self.end.timestamp() * 1000,
        }
        assert len(response.data["timeSeries"]) == 3

        for index, groupby in enumerate(["foo", "bar", None]):
            timeseries = response.data["timeSeries"][index]
            assert len(timeseries["values"]) == 6
            assert timeseries["yAxis"] == "count()"
            if groupby is not None:
                assert timeseries["groupBy"] == [{"key": "transaction", "value": groupby}]
            else:
                assert timeseries["groupBy"] is None
            assert timeseries["values"] == build_expected_timeseries(
                self.start,
                60_000,
                [val * 10 for val in event_counts],
                sample_count=event_counts,
                sample_rate=[pytest.approx(0.1) if val else None for val in event_counts],
                confidence=[any_confidence if val else None for val in event_counts],
            )

    def test_comparison_delta(self) -> None:
        event_counts = [6, 0, 6, 4, 0, 4]
        spans = []
        for current_period in [True, False]:
            for hour, count in enumerate(event_counts):
                count = count if current_period else int(count / 2)
                spans.extend(
                    [
                        self.create_span(
                            {"description": "foo", "sentry_tags": {"status": "success"}},
                            start_ts=(
                                self.start + timedelta(hours=hour, minutes=minute)
                                if current_period
                                else self.two_days_ago + timedelta(hours=hour, minutes=minute)
                            ),
                        )
                        for minute in range(count)
                    ],
                )
        self.store_spans(spans)

        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1h",
                "yAxis": "count()",
                "project": self.project.id,
                "dataset": "spans",
                "comparisonDelta": 24 * 60 * 60,
            },
        )
        assert response.status_code == 200, response.content
        assert response.data["meta"] == {
            "dataset": "spans",
            "start": self.start.timestamp() * 1000,
            "end": self.end.timestamp() * 1000,
        }
        assert len(response.data["timeSeries"]) == 1

        timeseries = response.data["timeSeries"][0]
        assert len(timeseries["values"]) == 6
        assert timeseries["yAxis"] == "count()"
        assert timeseries["values"] == build_expected_timeseries(
            self.start,
            3_600_000,
            event_counts,
            [value / 2 for value in event_counts],
            ignore_accuracy=True,
        )
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "integer",
            "valueUnit": None,
            "interval": 3_600_000,
        }

    def test_comparison_delta_with_empty_comparison_values(self) -> None:
        event_counts = [6, 0, 6, 4, 0, 4]
        spans = []
        for hour, count in enumerate(event_counts):
            spans.extend(
                [
                    self.create_span(
                        {"description": "foo", "sentry_tags": {"status": "success"}},
                        start_ts=self.start + timedelta(hours=hour, minutes=minute),
                    )
                    for minute in range(count)
                ],
            )
        self.store_spans(spans)

        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1h",
                "yAxis": "count()",
                "project": self.project.id,
                "dataset": "spans",
                "comparisonDelta": 24 * 60 * 60,
            },
        )
        assert response.status_code == 200, response.content
        assert response.data["meta"] == {
            "dataset": "spans",
            "start": self.start.timestamp() * 1000,
            "end": self.end.timestamp() * 1000,
        }
        assert len(response.data["timeSeries"]) == 1

        timeseries = response.data["timeSeries"][0]
        assert len(timeseries["values"]) == 6
        assert timeseries["yAxis"] == "count()"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 3_600_000, event_counts, [0] * len(event_counts), ignore_accuracy=True
        )
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "integer",
            "valueUnit": None,
            "interval": 3_600_000,
        }

    def test_invalid_intervals(self) -> None:
        response = self._do_request(
            data={
                "start": self.start,
                "end": self.start + timedelta(minutes=6),
                "interval": "1m",
                "yAxis": "count()",
                "groupBy": ["transaction", "sum(span.self_time)"],
                "orderby": ["-sum(span.self_time)"],
                "project": self.project.id,
                "dataset": "spans",
                "excludeOther": 0,
                "topEvents": 2,
            },
        )
        assert response.status_code == 200, response.content
        response = self._do_request(
            data={
                "start": self.start,
                "end": self.start + timedelta(minutes=6),
                "interval": "20s",
                "yAxis": "count()",
                "groupBy": ["transaction", "sum(span.self_time)"],
                "orderby": ["-sum(span.self_time)"],
                "project": self.project.id,
                "dataset": "spans",
                "excludeOther": 0,
                "topEvents": 2,
            },
        )
        assert response.status_code == 400, response.content

    def test_project_filters(self) -> None:
        event_counts = [6, 0, 6, 3, 0, 3]
        spans = []
        for hour, count in enumerate(event_counts):
            spans.extend(
                [
                    self.create_span(
                        {"description": "foo", "sentry_tags": {"status": "success"}},
                        start_ts=self.start + timedelta(hours=hour, minutes=minute),
                    )
                    for minute in range(count)
                ],
            )
        self.store_spans(spans)

        for querystring in [f"project:{self.project.slug}", f"project:[{self.project.slug}]"]:
            response = self._do_request(
                data={
                    "start": self.start,
                    "end": self.end,
                    "interval": "1h",
                    "yAxis": "count()",
                    "query": querystring,
                    "project": self.project.id,
                    "dataset": "spans",
                },
            )
            assert response.status_code == 200, response.content
            assert response.data["meta"] == {
                "dataset": "spans",
                "start": self.start.timestamp() * 1000,
                "end": self.end.timestamp() * 1000,
            }
            assert len(response.data["timeSeries"]) == 1

            timeseries = response.data["timeSeries"][0]
            assert len(timeseries["values"]) == 6
            assert timeseries["yAxis"] == "count()"
            assert timeseries["values"] == build_expected_timeseries(
                self.start, 3_600_000, event_counts, ignore_accuracy=True
            )
            assert timeseries["meta"] == {
                "dataScanned": "full",
                "valueType": "integer",
                "valueUnit": None,
                "interval": 3_600_000,
            }

    def test_nonexistent_project_filter(self) -> None:
        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1h",
                "yAxis": "count()",
                "query": "project:foobar",
                "project": self.project.id,
                "dataset": "spans",
            },
        )
        assert response.status_code == 400, response.content
        assert "Unknown value foobar" in response.data["detail"]

    def test_device_class_filter(self) -> None:
        event_counts = [6, 0, 6, 3, 0, 3]
        spans = []
        for hour, count in enumerate(event_counts):
            spans.extend(
                [
                    self.create_span(
                        {
                            "description": "foo",
                            "sentry_tags": {"status": "success", "device.class": "1"},
                        },
                        start_ts=self.day_ago + timedelta(hours=hour, minutes=minute),
                    )
                    for minute in range(count)
                ],
            )
        self.store_spans(spans)

        for querystring in ["device.class:low", "device.class:[low,medium]"]:
            response = self._do_request(
                data={
                    "start": self.start,
                    "end": self.end,
                    "interval": "1h",
                    "yAxis": "count()",
                    "query": querystring,
                    "project": self.project.id,
                    "dataset": "spans",
                },
            )
            assert response.status_code == 200, response.content
            assert response.data["meta"] == {
                "dataset": "spans",
                "start": self.start.timestamp() * 1000,
                "end": self.end.timestamp() * 1000,
            }
            assert len(response.data["timeSeries"]) == 1

            timeseries = response.data["timeSeries"][0]
            assert len(timeseries["values"]) == 6
            assert timeseries["yAxis"] == "count()"
            assert timeseries["values"] == build_expected_timeseries(
                self.start, 3_600_000, event_counts, ignore_accuracy=True
            )
            assert timeseries["meta"] == {
                "dataScanned": "full",
                "valueType": "integer",
                "valueUnit": None,
                "interval": 3_600_000,
            }

    def test_top_events_filters_out_groupby_even_when_its_just_one_row(self) -> None:
        self.store_spans(
            [
                self.create_span(
                    {"sentry_tags": {"transaction": "foo", "status": "success"}},
                    start_ts=self.day_ago + timedelta(minutes=1),
                    duration=2000,
                ),
                self.create_span(
                    {"sentry_tags": {"transaction": "foo", "status": "success"}},
                    start_ts=self.day_ago + timedelta(minutes=1),
                    duration=2000,
                ),
                self.create_span(
                    {"sentry_tags": {"transaction": "foo", "status": "success"}},
                    start_ts=self.day_ago + timedelta(minutes=1),
                ),
                self.create_span(
                    {"sentry_tags": {"transaction": "foo", "status": "success"}},
                    start_ts=self.day_ago + timedelta(minutes=1),
                ),
            ],
        )

        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1m",
                "yAxis": "count(span.self_time)",
                "groupBy": ["transaction", "count(span.self_time)"],
                "query": "count(span.self_time):>4",
                "orderby": ["-count(span.self_time)"],
                "project": self.project.id,
                "dataset": "spans",
                "excludeOther": 0,
                "topEvents": 5,
            },
        )
        assert response.status_code == 200, response.content
        assert response.data["meta"] == {
            "dataset": "spans",
            "start": self.start.timestamp() * 1000,
            "end": self.end.timestamp() * 1000,
        }
        assert len(response.data["timeSeries"]) == 0

    def test_interval_larger_than_period_uses_default_period(self) -> None:
        response = self._do_request(
            data={
                "start": self.day_ago,
                "end": self.day_ago + timedelta(seconds=10),
                "interval": "15s",
                "query": "",
                "yAxis": ["count()"],
                "project": self.project.id,
                "dataset": "spans",
            },
        )
        assert response.status_code == 400, response.content
        assert "Interval cannot be larger than the date range" in response.data["detail"]

    def test_cache_miss_rate(self) -> None:
        self.store_spans(
            [
                self.create_span(
                    {
                        "data": {"cache.hit": False},
                    },
                    start_ts=self.day_ago + timedelta(minutes=1),
                ),
                self.create_span(
                    {
                        "data": {"cache.hit": True},
                    },
                    start_ts=self.day_ago + timedelta(minutes=2),
                ),
                self.create_span(
                    {
                        "data": {"cache.hit": False},
                    },
                    start_ts=self.day_ago + timedelta(minutes=2),
                ),
                self.create_span(
                    {
                        "data": {"cache.hit": True},
                    },
                    start_ts=self.day_ago + timedelta(minutes=2),
                ),
                self.create_span(
                    {
                        "data": {"cache.hit": True},
                    },
                    start_ts=self.day_ago + timedelta(minutes=2),
                ),
            ],
        )

        self.end = self.start + timedelta(minutes=3)
        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1m",
                "yAxis": "cache_miss_rate()",
                "project": self.project.id,
                "dataset": "spans",
            },
        )
        assert response.status_code == 200, response.content
        assert response.data["meta"] == {
            "dataset": "spans",
            "start": self.start.timestamp() * 1000,
            "end": self.end.timestamp() * 1000,
        }
        assert len(response.data["timeSeries"]) == 1

        timeseries = response.data["timeSeries"][0]
        assert len(timeseries["values"]) == 3
        assert timeseries["yAxis"] == "cache_miss_rate()"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 60_000, [0.0, 1.0, 0.25], ignore_accuracy=True
        )
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "percentage",
            "valueUnit": None,
            "interval": 60_000,
        }

    def test_trace_status_rate(self) -> None:
        self.store_spans(
            [
                self.create_span(
                    {"sentry_tags": {"trace.status": "ok"}},
                    start_ts=self.day_ago + timedelta(minutes=1),
                ),
                self.create_span(
                    {"sentry_tags": {"trace.status": "unauthenticated"}},
                    start_ts=self.day_ago + timedelta(minutes=1),
                ),
                self.create_span(
                    {"sentry_tags": {"trace.status": "ok"}},
                    start_ts=self.day_ago + timedelta(minutes=2),
                ),
                self.create_span(
                    {"sentry_tags": {"trace.status": "ok"}},
                    start_ts=self.start + timedelta(minutes=2),
                ),
                self.create_span(
                    {"sentry_tags": {"trace.status": "unknown"}},
                    start_ts=self.start + timedelta(minutes=2),
                ),
                self.create_span(
                    {"sentry_tags": {"trace.status": "ok"}},
                    start_ts=self.start + timedelta(minutes=2),
                ),
            ],
        )

        self.end = self.start + timedelta(minutes=3)
        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1m",
                "yAxis": "trace_status_rate(ok)",
                "project": self.project.id,
                "dataset": "spans",
            },
        )
        assert response.status_code == 200, response.content
        assert response.data["meta"] == {
            "dataset": "spans",
            "start": self.start.timestamp() * 1000,
            "end": self.end.timestamp() * 1000,
        }
        assert len(response.data["timeSeries"]) == 1

        timeseries = response.data["timeSeries"][0]
        assert len(timeseries["values"]) == 3
        assert timeseries["yAxis"] == "trace_status_rate(ok)"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 60_000, [0.0, 0.5, 0.75], ignore_accuracy=True
        )
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "percentage",
            "valueUnit": None,
            "interval": 60_000,
        }

    def test_count_op(self) -> None:
        self.store_spans(
            [
                self.create_span(
                    {"op": "queue.process", "sentry_tags": {"op": "queue.publish"}},
                    start_ts=self.start + timedelta(minutes=1),
                ),
                self.create_span(
                    {"op": "queue.process", "sentry_tags": {"op": "queue.publish"}},
                    start_ts=self.start + timedelta(minutes=1),
                ),
                self.create_span(
                    {"op": "queue.publish", "sentry_tags": {"op": "queue.publish"}},
                    start_ts=self.start + timedelta(minutes=2),
                ),
            ],
        )

        self.end = self.start + timedelta(minutes=3)
        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1m",
                "yAxis": "count_op(queue.publish)",
                "project": self.project.id,
                "dataset": "spans",
            },
        )
        assert response.status_code == 200, response.content
        assert response.data["meta"] == {
            "dataset": "spans",
            "start": self.start.timestamp() * 1000,
            "end": self.end.timestamp() * 1000,
        }
        assert len(response.data["timeSeries"]) == 1

        timeseries = response.data["timeSeries"][0]
        assert len(timeseries["values"]) == 3
        assert timeseries["yAxis"] == "count_op(queue.publish)"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 60_000, [0.0, 2.0, 1.0], ignore_accuracy=True
        )
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "integer",
            "valueUnit": None,
            "interval": 60_000,
        }

    @pytest.mark.xfail(reason="https://github.com/getsentry/eap-planning/issues/237")
    def test_downsampling_single_series(self) -> None:
        span = self.create_span(
            {"description": "foo", "sentry_tags": {"status": "success"}},
            start_ts=self.day_ago + timedelta(minutes=1),
        )
        span["span_id"] = KNOWN_PREFLIGHT_ID
        span2 = self.create_span(
            {"description": "zoo", "sentry_tags": {"status": "success"}},
            start_ts=self.day_ago + timedelta(minutes=1),
        )
        span2["span_id"] = "b" * 16
        self.store_spans(
            [span, span2],
        )
        self.end = self.start + timedelta(minutes=3)
        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1m",
                "yAxis": "count()",
                "project": self.project.id,
                "dataset": "spans",
                "sampling": "PREFLIGHT",
            },
        )

        assert response.status_code == 200, response.content
        assert response.data["meta"] == {
            "dataset": "spans",
            "start": self.start.timestamp() * 1000,
            "end": self.end.timestamp() * 1000,
        }
        assert len(response.data["timeSeries"]) == 1

        timeseries = response.data["timeSeries"][0]
        assert len(timeseries["values"]) == 3
        assert timeseries["yAxis"] == "count()"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 60_000, [0, 512, 0], ignore_accuracy=True
        )
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "integer",
            "valueUnit": None,
            "interval": 60_000,
        }

        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1m",
                "yAxis": "count()",
                "project": self.project.id,
                "dataset": "spans",
                "sampling": "BEST_EFFORT",
            },
        )

        assert response.status_code == 200, response.content
        assert response.data["meta"] == {
            "dataset": "spans",
            "start": self.start.timestamp() * 1000,
            "end": self.end.timestamp() * 1000,
        }
        assert len(response.data["timeSeries"]) == 1

        timeseries = response.data["timeSeries"][0]
        assert len(timeseries["values"]) == 3
        assert timeseries["yAxis"] == "count()"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 60_000, [0, 1, 0], ignore_accuracy=True
        )
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "integer",
            "valueUnit": None,
            "interval": 60_000,
        }

    @pytest.mark.xfail(reason="https://github.com/getsentry/eap-planning/issues/237")
    def test_downsampling_top_events(self) -> None:
        span = self.create_span(
            {"description": "foo", "sentry_tags": {"status": "success"}},
            duration=100,
            start_ts=self.day_ago + timedelta(minutes=1),
        )
        span["span_id"] = KNOWN_PREFLIGHT_ID
        span2 = self.create_span(
            {"description": "zoo", "sentry_tags": {"status": "failure"}},
            duration=10,
            start_ts=self.day_ago + timedelta(minutes=1),
        )
        span2["span_id"] = "b" * 16
        self.store_spans(
            [span, span2],
        )
        self.end = self.start + timedelta(minutes=3)
        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1m",
                "groupBy": ["span.description", "sum(span.self_time)"],
                "orderby": ["-sum(span.self_time)"],
                "topEvents": 1,
                "yAxis": "count()",
                "project": self.project.id,
                "dataset": "spans",
                "sampling": "PREFLIGHT",
            },
        )

        assert response.status_code == 200, response.content
        assert response.data["meta"] == {
            "dataset": "spans",
            "start": self.start.timestamp() * 1000,
            "end": self.end.timestamp() * 1000,
        }
        assert len(response.data["timeSeries"]) == 1

        timeseries = response.data["timeSeries"][0]
        assert len(timeseries["values"]) == 3
        assert timeseries["yAxis"] == "count()"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 60_000, [0, 512, 0], ignore_accuracy=True
        )
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "isOther": False,
            "order": 0,
            "valueType": "integer",
            "valueUnit": None,
            "interval": 60_000,
        }

        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1m",
                # update to span.description once https://github.com/getsentry/eap-planning/issues/237 is fixed
                "groupBy": ["span.status", "sum(span.self_time)"],
                "orderby": ["-sum(span.self_time)"],
                "topEvents": 1,
                "yAxis": "count()",
                "project": self.project.id,
                "dataset": "spans",
                "sampling": "BEST_EFFORT",
            },
        )

        assert response.status_code == 200, response.content
        assert response.data["meta"] == {
            "dataset": "spans",
            "start": self.start.timestamp() * 1000,
            "end": self.end.timestamp() * 1000,
        }
        assert len(response.data["timeSeries"]) == 2

        timeseries = response.data["timeSeries"][0]
        assert len(timeseries["values"]) == 3
        assert timeseries["yAxis"] == "count()"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 60_000, [0, 1, 0], ignore_accuracy=True
        )
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "isOther": False,
            "order": 0,
            "valueType": "integer",
            "valueUnit": None,
            "interval": 60_000,
        }

    def test_simple_equation(self) -> None:
        self.store_spans(
            [
                self.create_span(
                    {"op": "queue.process", "sentry_tags": {"op": "queue.publish"}},
                    start_ts=self.start + timedelta(minutes=1),
                ),
                self.create_span(
                    {"op": "queue.process", "sentry_tags": {"op": "queue.publish"}},
                    start_ts=self.start + timedelta(minutes=1),
                ),
                self.create_span(
                    {"op": "queue.publish", "sentry_tags": {"op": "queue.publish"}},
                    start_ts=self.start + timedelta(minutes=2),
                ),
            ],
        )

        self.end = self.start + timedelta(minutes=3)
        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1m",
                "yAxis": "equation|count() * 2",
                "project": self.project.id,
                "dataset": "spans",
            },
        )
        assert response.status_code == 200, response.content
        assert response.data["meta"] == {
            "dataset": "spans",
            "start": self.start.timestamp() * 1000,
            "end": self.end.timestamp() * 1000,
        }
        assert len(response.data["timeSeries"]) == 1

        timeseries = response.data["timeSeries"][0]
        assert len(timeseries["values"]) == 3
        assert timeseries["yAxis"] == "equation|count() * 2"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 60_000, [0.0, 4.0, 2.0], ignore_accuracy=True
        )
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "number",
            "valueUnit": None,
            "interval": 60_000,
        }

    def test_single_term_equation(self) -> None:
        self.store_spans(
            [
                self.create_span(
                    {"op": "queue.process", "sentry_tags": {"op": "queue.publish"}},
                    start_ts=self.start + timedelta(minutes=1),
                ),
                self.create_span(
                    {"op": "queue.process", "sentry_tags": {"op": "queue.publish"}},
                    start_ts=self.start + timedelta(minutes=1),
                ),
                self.create_span(
                    {"op": "queue.publish", "sentry_tags": {"op": "queue.publish"}},
                    start_ts=self.start + timedelta(minutes=2),
                ),
            ],
        )

        self.end = self.start + timedelta(minutes=3)
        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1m",
                "yAxis": ["equation|3", "count()"],
                "project": self.project.id,
                "dataset": "spans",
            },
        )
        assert response.status_code == 200, response.content
        assert response.data["meta"] == {
            "dataset": "spans",
            "start": self.start.timestamp() * 1000,
            "end": self.end.timestamp() * 1000,
        }
        assert len(response.data["timeSeries"]) == 2

        timeseries = response.data["timeSeries"][0]
        assert len(timeseries["values"]) == 3
        assert timeseries["yAxis"] == "equation|3"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 60_000, [3.0, 3.0, 3.0], ignore_accuracy=True
        )
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "number",
            "valueUnit": None,
            "interval": 60_000,
        }

    def test_literal_only_equation(self) -> None:
        self.store_spans(
            [
                self.create_span(
                    {"op": "queue.process", "sentry_tags": {"op": "queue.publish"}},
                    start_ts=self.start + timedelta(minutes=1),
                ),
                self.create_span(
                    {"op": "queue.process", "sentry_tags": {"op": "queue.publish"}},
                    start_ts=self.start + timedelta(minutes=1),
                ),
                self.create_span(
                    {"op": "queue.publish", "sentry_tags": {"op": "queue.publish"}},
                    start_ts=self.start + timedelta(minutes=2),
                ),
            ],
        )

        self.end = self.start + timedelta(minutes=3)
        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1m",
                "yAxis": ["equation|3 + 3", "count()"],
                "project": self.project.id,
                "dataset": "spans",
            },
        )
        assert response.status_code == 200, response.content
        assert response.data["meta"] == {
            "dataset": "spans",
            "start": self.start.timestamp() * 1000,
            "end": self.end.timestamp() * 1000,
        }
        assert len(response.data["timeSeries"]) == 2

        timeseries = response.data["timeSeries"][0]
        assert len(timeseries["values"]) == 3
        assert timeseries["yAxis"] == "equation|3 + 3"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 60_000, [6.0, 6.0, 6.0], ignore_accuracy=True
        )
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "number",
            "valueUnit": None,
            "interval": 60_000,
        }

    def test_nested_divide_by_zero_equation(self) -> None:
        self.end = self.start + timedelta(minutes=3)
        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1m",
                "yAxis": "equation|1 / (1 - 1)",
                "project": self.project.id,
                "dataset": "spans",
            },
        )
        assert response.status_code == 400, response.content
        assert response.data["detail"] == "division by 0 is not allowed"

    def test_top_events_literal_equation(self) -> None:
        self.store_spans(
            [
                self.create_span(
                    {"sentry_tags": {"transaction": "foo", "status": "success"}},
                    start_ts=self.start + timedelta(minutes=1),
                ),
            ],
        )

        self.end = self.start + timedelta(minutes=3)
        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1m",
                "yAxis": ["count()", "equation|3 + 3"],
                "groupBy": ["transaction", "count()"],
                "orderby": ["-count()"],
                "project": self.project.id,
                "dataset": "spans",
                "excludeOther": 1,
                "topEvents": 1,
            },
        )
        assert response.status_code == 200, response.content
        equation_series = [
            series for series in response.data["timeSeries"] if series["yAxis"] == "equation|3 + 3"
        ]
        assert len(equation_series) == 1
        assert equation_series[0]["values"] == build_expected_timeseries(
            self.start, 60_000, [6.0, 6.0, 6.0], ignore_accuracy=True
        )

    def test_equation_all_symbols(self) -> None:
        self.store_spans(
            [
                self.create_span(
                    {"op": "queue.process"},
                    start_ts=self.start + timedelta(minutes=1),
                ),
                self.create_span(
                    {"op": "queue.process"},
                    start_ts=self.start + timedelta(minutes=1),
                ),
                self.create_span(
                    {"op": "queue.publish"},
                    start_ts=self.start + timedelta(minutes=2),
                ),
            ],
        )

        equation = "equation|count() * 2 + 2 - 2 / 2"
        self.end = self.start + timedelta(minutes=3)
        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1m",
                "yAxis": equation,
                "project": self.project.id,
                "dataset": "spans",
            },
        )
        assert response.status_code == 200, response.content
        assert response.data["meta"] == {
            "dataset": "spans",
            "start": self.start.timestamp() * 1000,
            "end": self.end.timestamp() * 1000,
        }
        assert len(response.data["timeSeries"]) == 1

        timeseries = response.data["timeSeries"][0]
        assert len(timeseries["values"]) == 3
        assert timeseries["yAxis"] == equation
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 60_000, [0.0, 5.0, 3.0], ignore_accuracy=True
        )
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "number",
            "valueUnit": None,
            "interval": 60_000,
        }

    def test_simple_equation_with_multi_axis(self) -> None:
        self.store_spans(
            [
                self.create_span(
                    {"op": "queue.process", "sentry_tags": {"op": "queue.publish"}},
                    start_ts=self.start + timedelta(minutes=1),
                ),
                self.create_span(
                    {"op": "queue.process", "sentry_tags": {"op": "queue.publish"}},
                    start_ts=self.start + timedelta(minutes=1),
                ),
                self.create_span(
                    {"op": "queue.publish", "sentry_tags": {"op": "queue.publish"}},
                    start_ts=self.start + timedelta(minutes=2),
                ),
            ],
        )

        self.end = self.start + timedelta(minutes=3)
        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1m",
                "yAxis": ["equation|count() * 2", "equation|count() - 2"],
                "project": self.project.id,
                "dataset": "spans",
            },
        )
        assert response.status_code == 200, response.content
        assert response.data["meta"] == {
            "dataset": "spans",
            "start": self.start.timestamp() * 1000,
            "end": self.end.timestamp() * 1000,
        }
        assert len(response.data["timeSeries"]) == 2

        timeseries = response.data["timeSeries"][0]
        assert len(timeseries["values"]) == 3
        assert timeseries["yAxis"] == "equation|count() * 2"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 60_000, [0.0, 4.0, 2.0], ignore_accuracy=True
        )
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "number",
            "valueUnit": None,
            "interval": 60_000,
        }

        timeseries = response.data["timeSeries"][1]
        assert len(timeseries["values"]) == 3
        assert timeseries["yAxis"] == "equation|count() - 2"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 60_000, [0.0, 0.0, -1.0], ignore_accuracy=True
        )
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "number",
            "valueUnit": None,
            "interval": 60_000,
        }

    def test_simple_equation_with_top_events(self) -> None:
        self.store_spans(
            [
                self.create_span(
                    {
                        "description": "foo",
                    },
                    start_ts=self.start + timedelta(minutes=1),
                ),
                self.create_span(
                    {
                        "description": "foo",
                    },
                    start_ts=self.start + timedelta(minutes=1),
                ),
                self.create_span(
                    {
                        "description": "foo",
                    },
                    start_ts=self.start + timedelta(minutes=1),
                ),
                self.create_span(
                    {
                        "description": "baz",
                    },
                    start_ts=self.start + timedelta(minutes=1),
                ),
                self.create_span(
                    {
                        "description": "bar",
                    },
                    start_ts=self.start + timedelta(minutes=2),
                ),
                self.create_span(
                    {
                        "description": "bar",
                    },
                    start_ts=self.start + timedelta(minutes=2),
                ),
            ],
        )

        self.end = self.start + timedelta(minutes=3)
        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1m",
                "yAxis": "equation|count() * 2",
                "topEvents": 2,
                "groupBy": ["description", "equation|count() * 2"],
                "orderby": "-equation|count() * 2",
                "project": self.project.id,
                "dataset": "spans",
            },
        )
        assert response.status_code == 200, response.content
        assert response.data["meta"] == {
            "dataset": "spans",
            "start": self.start.timestamp() * 1000,
            "end": self.end.timestamp() * 1000,
        }
        assert len(response.data["timeSeries"]) == 3

        timeseries = response.data["timeSeries"][0]
        assert len(timeseries["values"]) == 3
        assert timeseries["yAxis"] == "equation|count() * 2"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 60_000, [0.0, 6.0, 0.0], ignore_accuracy=True
        )
        assert timeseries["groupBy"] == [
            {"key": "description", "value": "foo"},
        ]
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "number",
            "valueUnit": None,
            "interval": 60_000,
            "isOther": False,
            "order": 0,
        }

        timeseries = response.data["timeSeries"][1]
        assert len(timeseries["values"]) == 3
        assert timeseries["yAxis"] == "equation|count() * 2"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 60_000, [0.0, 0.0, 4.0], ignore_accuracy=True
        )
        assert timeseries["groupBy"] == [
            {"key": "description", "value": "bar"},
        ]
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueUnit": None,
            "valueType": "number",
            "interval": 60_000,
            "isOther": False,
            "order": 1,
        }

        timeseries = response.data["timeSeries"][2]
        assert len(timeseries["values"]) == 3
        assert timeseries["yAxis"] == "equation|count() * 2"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 60_000, [0.0, 2.0, 0.0], ignore_accuracy=True
        )
        assert timeseries["groupBy"] is None
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueUnit": None,
            "valueType": "number",
            "interval": 60_000,
            "isOther": True,
            "order": 2,
        }

    def test_user_formula(self) -> None:
        event_counts = [6, 0, 6, 3, 0, 3]
        spans = []
        for hour, count in enumerate(event_counts):
            spans.extend(
                [
                    self.create_span(
                        {
                            "description": "foo",
                            "sentry_tags": {"status": "success"},
                            "measurements": {"client_sample_rate": {"value": 0.1}},
                        },
                        start_ts=self.start + timedelta(hours=hour, minutes=minute),
                    )
                    for minute in range(count)
                ],
            )
        self.store_spans(spans)
        self.create_explore_saved_formula(
            organization=self.organization,
        )

        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1h",
                "yAxis": "formula.custom_apdex(span.duration,300)",
                "project": self.project.id,
                "dataset": "spans",
            },
            features={"organizations:explore-saved-formulas": True},
        )
        assert response.status_code == 200, response.content
        assert response.data["meta"] == {
            "dataset": "spans",
            "start": self.start.timestamp() * 1000,
            "end": self.end.timestamp() * 1000,
        }
        assert len(response.data["timeSeries"]) == 1

        timeseries = response.data["timeSeries"][0]
        assert len(timeseries["values"]) == 6
        assert timeseries["yAxis"] == "formula.custom_apdex(span.duration,300)"
        assert timeseries["values"] == build_expected_timeseries(
            self.start,
            3_600_000,
            [0.5 if count > 0 else 0 for count in event_counts],
            ignore_accuracy=True,
        )
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "number",
            "valueUnit": None,
            "interval": 3_600_000,
        }

    def test_disable_extrapolation(self) -> None:
        event_counts = [6, 0, 6, 3, 0, 3]
        spans = []
        for hour, count in enumerate(event_counts):
            spans.extend(
                [
                    self.create_span(
                        {
                            "description": "foo",
                            "sentry_tags": {"status": "success"},
                            "measurements": {"client_sample_rate": {"value": 0.1}},
                        },
                        start_ts=self.start + timedelta(hours=hour, minutes=minute),
                    )
                    for minute in range(count)
                ],
            )
        self.store_spans(spans)

        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1h",
                "yAxis": "count()",
                "project": self.project.id,
                "dataset": "spans",
                "disableAggregateExtrapolation": 1,
            },
        )
        assert response.status_code == 200, response.content
        assert response.data["meta"] == {
            "dataset": "spans",
            "start": self.start.timestamp() * 1000,
            "end": self.end.timestamp() * 1000,
        }
        assert len(response.data["timeSeries"]) == 1

        timeseries = response.data["timeSeries"][0]
        assert len(timeseries["values"]) == 6
        assert timeseries["yAxis"] == "count()"
        assert timeseries["values"] == build_expected_timeseries(
            self.start, 3_600_000, event_counts, ignore_accuracy=True
        )
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "integer",
            "valueUnit": None,
            "interval": 3_600_000,
        }

    @mock.patch(
        "sentry.utils.snuba_rpc._make_rpc_requests",
        wraps=_make_rpc_requests,
    )
    def test_extrapolation_mode_server_only(self, mock_rpc_request: MagicMock) -> None:
        event_counts = [6, 0, 6, 3, 0, 3]
        spans = []
        for hour, count in enumerate(event_counts):
            spans.extend(
                [
                    self.create_span(
                        {
                            "description": "foo",
                            "sentry_tags": {"status": "success"},
                            "measurements": {"server_sample_rate": {"value": 0.1}},
                        },
                        start_ts=self.start + timedelta(hours=hour, minutes=minute),
                    )
                    for minute in range(count)
                ],
            )
        self.store_spans(spans)
        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1h",
                "yAxis": "count()",
                "project": self.project.id,
                "dataset": "spans",
                "extrapolationMode": "serverOnly",
            },
        )

        assert (
            mock_rpc_request.call_args.kwargs["timeseries_requests"][0]
            .expressions[0]
            .aggregation.extrapolation_mode
            == ExtrapolationMode.EXTRAPOLATION_MODE_SERVER_ONLY
        )

        assert response.data["meta"] == {
            "dataset": "spans",
            "start": self.start.timestamp() * 1000,
            "end": self.end.timestamp() * 1000,
        }
        assert len(response.data["timeSeries"]) == 1

        timeseries = response.data["timeSeries"][0]
        assert len(timeseries["values"]) == 6
        assert timeseries["yAxis"] == "count()"

        # TODO: Ensure server only extrapolation actually gets applied
        assert timeseries["meta"] == {
            "dataScanned": "full",
            "valueType": "integer",
            "valueUnit": None,
            "interval": 3_600_000,
        }

    @mock.patch(
        "sentry.utils.snuba_rpc._make_rpc_requests",
        wraps=_make_rpc_requests,
    )
    def test_low_priority_sampling_mode(self, mock_rpc_request: mock.MagicMock) -> None:
        self.store_spans(
            [
                self.create_span(
                    {"description": "foo", "sentry_tags": {"status": "success"}},
                    start_ts=self.start,
                ),
            ]
        )
        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1h",
                "yAxis": "count()",
                "project": self.project.id,
                "dataset": "spans",
                "sampling": "LOW_PRIORITY",
            },
        )

        assert response.status_code == 200, response.content
        assert (
            mock_rpc_request.call_args.kwargs["timeseries_requests"][
                0
            ].meta.downsampled_storage_config.mode
            == DownsampledStorageConfig.MODE_LOW_PRIORITY
        )
        assert len(response.data["timeSeries"]) == 1
        assert response.data["timeSeries"][0]["yAxis"] == "count()"

    def test_top_events_with_timestamp(self) -> None:
        """Users shouldn't groupby timestamp for top events"""
        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1m",
                "yAxis": "count(span.self_time)",
                "groupBy": ["timestamp", "count(span.self_time)"],
                "query": "count(span.self_time):>4",
                "orderby": ["-count(span.self_time)"],
                "project": self.project.id,
                "dataset": "spans",
                "excludeOther": 0,
                "topEvents": 5,
            },
        )
        assert response.status_code == 400, response.content

    def test_with_no_value_release_data(self) -> None:
        spans = [
            self.create_span(
                {
                    "description": "foo",
                    "sentry_tags": {"release": None},
                },
                start_ts=self.start + timedelta(minutes=1),
            ),
            self.create_span(
                {
                    "description": "foo",
                    "sentry_tags": {"release": "1.0.0"},
                },
                start_ts=self.start + timedelta(minutes=2),
            ),
            self.create_span(
                {
                    "description": "foo",
                    "sentry_tags": {"release": "2.0.0"},
                },
                start_ts=self.start + timedelta(minutes=2),
            ),
        ]
        self.store_spans(spans)
        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "4h",
                "yAxis": "count(span.duration)",
                "groupBy": "release",
                "project": self.project.id,
                "sort": "-count_span_duration",
                "dataset": "spans",
                "topEvents": 5,
            },
        )

        assert response.status_code == 200, response.content
        assert len(response.data["timeSeries"]) == 3

        time_series_by_release: dict[str | None, Any] = {}
        for ts in response.data["timeSeries"]:
            if ts["groupBy"] is None:
                time_series_by_release["Other"] = ts
            else:
                release_value = ts["groupBy"][0]["value"]
                time_series_by_release[release_value] = ts

        assert None in time_series_by_release
        assert "1.0.0" in time_series_by_release
        assert "2.0.0" in time_series_by_release
        assert "Other" not in time_series_by_release

        # All releases including None should now have data
        assert len(time_series_by_release[None]["values"]) > 0
        assert len(time_series_by_release["1.0.0"]["values"]) > 0
        assert len(time_series_by_release["2.0.0"]["values"]) > 0

        # Verify the None release actually has the span with no release
        none_values = [v for v in time_series_by_release[None]["values"] if v["value"] > 0]
        assert len(none_values) > 0, "None release should have at least one data point"

    def test_sort_by_equation_and_top_events(self) -> None:
        # "foo" has 3 spans, "bar" has 1 span so foo should sort first with -equation|count()
        self.store_spans(
            [
                self.create_span(
                    {"sentry_tags": {"transaction": "foo"}},
                    start_ts=self.start + timedelta(minutes=1),
                ),
                self.create_span(
                    {"sentry_tags": {"transaction": "foo"}},
                    start_ts=self.start + timedelta(minutes=1),
                ),
                self.create_span(
                    {"sentry_tags": {"transaction": "foo"}},
                    start_ts=self.start + timedelta(minutes=1),
                ),
                self.create_span(
                    {"sentry_tags": {"transaction": "bar"}},
                    start_ts=self.start + timedelta(minutes=1),
                ),
            ],
        )

        self.end = self.start + timedelta(minutes=3)
        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1m",
                "yAxis": "equation|count()",
                "sort": "-equation|count()",
                "dataset": "spans",
                "groupBy": "transaction",
                "query": "",
                "topEvents": 5,
                "project": self.project.id,
            },
        )
        assert response.status_code == 200, response.content

        time_series_by_transaction = {
            ts["groupBy"][0]["value"]: ts
            for ts in response.data["timeSeries"]
            if ts["groupBy"] is not None
        }
        assert "foo" in time_series_by_transaction
        assert "bar" in time_series_by_transaction
        # foo has 3 spans, bar has 1 — descending count() means foo should be ordered first
        assert (
            time_series_by_transaction["foo"]["meta"]["order"]
            < time_series_by_transaction["bar"]["meta"]["order"]
        )

    def test_group_by_project_id(self) -> None:
        self.store_spans([self.create_span({}, project=self.project)])
        response = self._do_request(
            data={
                "yAxis": "count()",
                "dataset": "spans",
                "groupBy": ["project.id", "project.name"],
                "query": "",
                "topEvents": 5,
                "project": self.project.id,
            },
        )
        assert response.status_code == 200, response.content

        time_series_by_project_id = {
            ts["groupBy"][0]["value"]: ts
            for ts in response.data["timeSeries"]
            if ts["groupBy"] is not None
        }
        assert time_series_by_project_id[self.project.id]["groupBy"] == [
            {"key": "project.id", "value": self.project.id},
            {"key": "project.name", "value": self.project.slug},
        ]

    def test_group_by_http_response_status_code(self) -> None:
        self.store_spans(
            [
                self.create_span(
                    {"description": "foo"},
                    start_ts=self.start + timedelta(minutes=1),
                    measurements={"http.response.status_code": {"value": 200}},
                ),
                self.create_span(
                    {"description": "bar"},
                    start_ts=self.start + timedelta(minutes=1),
                    measurements={"http.response.status_code": {"value": 200}},
                ),
                self.create_span(
                    {"description": "baz"},
                    start_ts=self.start + timedelta(minutes=1),
                    measurements={"http.response.status_code": {"value": 404}},
                ),
            ],
        )

        self.end = self.start + timedelta(minutes=6)
        response = self._do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1m",
                "yAxis": "count()",
                "groupBy": ["http.response_status_code", "count()"],
                "orderby": ["-count()"],
                "project": self.project.id,
                "dataset": "spans",
                "excludeOther": 0,
                "topEvents": 5,
            },
        )
        assert response.status_code == 200, response.content

        time_series_by_status = {
            ts["groupBy"][0]["value"]: ts
            for ts in response.data["timeSeries"]
            if ts["groupBy"] is not None
        }
        assert time_series_by_status[200]["groupBy"] == [
            {"key": "http.response_status_code", "value": 200}
        ]
        assert time_series_by_status[404]["groupBy"] == [
            {"key": "http.response_status_code", "value": 404}
        ]

    def test_cache_trim_keeps_the_requested_window(self) -> None:
        base = int(self.start.timestamp())
        params = SnubaParams(start=self.start, end=self.start + timedelta(minutes=2))
        cached = [{"time": base + 60 * minute, "count()": minute} for minute in range(3, 7)]
        fresh_rows = [
            {"time": base, "count()": 10},
            {"time": base + 60, "count()": 11},
        ]
        result = mock.Mock()
        result.data = {"data": fresh_rows}
        stored: dict[str, Any] = {}
        set_keys: list[str] = []

        def record_set(key: str, value: Any, timeout: int | None = None) -> None:
            set_keys.append(key)
            stored[key] = value

        with (
            mock.patch("sentry.api.helpers.timeseries_cache.MAX_CACHE_LENGTH", 2),
            mock.patch(
                "sentry.api.helpers.timeseries_cache.default_cache.set", side_effect=record_set
            ),
        ):
            update_result_with_cache(
                TimeseriesCache(
                    candidate=True,
                    cache_key="incremental_timeseries:test",
                    cached=cached,
                    cached_timestamps=[row["time"] for row in cached],
                ),
                result,
                params,
            )

        assert [row["time"] for row in result.data["data"]] == [base, base + 60]
        assert [row["count()"] for row in result.data["data"]] == [10, 11]
        assert [row["time"] for row in stored["incremental_timeseries:test"]["rows"]] == [
            base + 60 * 5,
            base + 60 * 6,
        ]
        assert set_keys == ["incremental_timeseries:test"]

    def test_incremental_cache(self) -> None:
        event_counts = [6, 0, 6, 3, 0, 3]
        spans = []
        for hour, count in enumerate(event_counts):
            spans.extend(
                [
                    self.create_span(
                        {
                            "description": "foo",
                            "sentry_tags": {"status": "success"},
                            "measurements": {"server_sample_rate": {"value": 0.1}},
                        },
                        start_ts=self.start + timedelta(hours=hour, minutes=minute),
                    )
                    for minute in range(count)
                ],
            )
        self.store_spans(spans)

        with freeze_time(self.end):
            response = self._do_request(
                data={
                    "statsPeriod": "6h",
                    "interval": "30m",
                    "yAxis": "count(span.duration)",
                    "project": self.project.id,
                    "dataset": "spans",
                },
                features={
                    "organizations:discover-basic": True,
                    "organizations:explore-incremental-timeseries": True,
                },
            )
            assert response.status_code == 200, response.content
            initial_data = response.data
            assert initial_data["meta"]["isCached"] is False

            response = self._do_request(
                data={
                    "statsPeriod": "6h",
                    "interval": "30m",
                    "yAxis": "count(span.duration)",
                    "project": self.project.id,
                    "dataset": "spans",
                },
                features={
                    "organizations:discover-basic": True,
                    "organizations:explore-incremental-timeseries": True,
                },
            )
        assert response.status_code == 200, response.content
        assert response.data["meta"]["isCached"] is True
        # assert response.data["meta"] == initial_data["meta"]
        assert len(response.data["timeSeries"]) == len(initial_data["timeSeries"])

        timeseries = response.data["timeSeries"][0]
        initial_timeseries = initial_data["timeSeries"][0]
        assert timeseries["yAxis"] == "count(span.duration)"
        # statsPeriod rounds the window, so compare the buckets that hold the stored spans.
        initial_values = values_between(initial_timeseries["values"], self.start, self.end)
        assert values_between(timeseries["values"], self.start, self.end) == initial_values
        assert [row["value"] for row in initial_values] == [
            count * 10 if index % 2 == 0 else 0 for count in event_counts for index in range(2)
        ]

    def test_rejected_routing_hint_rebuilds_the_series(self) -> None:
        self.store_spans(
            [
                self.create_span(
                    {"description": "foo", "sentry_tags": {"status": "success"}},
                    start_ts=self.start + timedelta(hours=hour),
                )
                for hour in range(6)
            ]
        )
        data = {
            "statsPeriod": "6h",
            "interval": "30m",
            "yAxis": "count(span.duration)",
            "project": self.project.id,
            "dataset": "spans",
        }
        features = {
            "organizations:discover-basic": True,
            "organizations:explore-incremental-timeseries": True,
        }
        run_timeseries_query = Spans.run_timeseries_query
        routing_hints: list[str | None] = []

        def reject_routing_hint(**kwargs: Any) -> Any:
            routing_hints.append(kwargs["routing_hint"])
            if kwargs["routing_hint"]:
                raise SnubaRPCBadRequest("invalid routing_hint")
            return run_timeseries_query(**kwargs)

        with freeze_time(self.end):
            first = self._do_request(data=data, features=features)
            assert first.status_code == 200, first.content
            with mock.patch.object(Spans, "run_timeseries_query", side_effect=reject_routing_hint):
                second = self._do_request(data=data, features=features)

        assert second.status_code == 200, second.content
        assert second.data["meta"]["isCached"] is False
        assert routing_hints[0]
        assert routing_hints[1:] == [None]
        assert values_between(
            second.data["timeSeries"][0]["values"], self.start, self.end
        ) == values_between(first.data["timeSeries"][0]["values"], self.start, self.end)

    @mock.patch("sentry.api.helpers.ingestion_delay.compute_ingestion_delay_status")
    def test_refresh_when_stored_series_reaches_past_the_window(
        self, mock_measure: MagicMock
    ) -> None:
        self.store_spans(
            [
                self.create_span(
                    {"description": "foo", "sentry_tags": {"status": "success"}},
                    start_ts=self.start + timedelta(minutes=30 * index),
                )
                for index in range(14)
            ]
        )
        now = self.end + timedelta(minutes=31)
        mock_measure.return_value = IngestionDelayStatus(
            delay_seconds=1.0, complete_through=now, status=IngestionStatus.HEALTHY
        )
        data = {
            "start": self.start.isoformat(),
            "interval": "30m",
            "yAxis": "count(span.duration)",
            "project": self.project.id,
            "dataset": "spans",
        }
        features = {
            "organizations:discover-basic": True,
            "organizations:measured-ingestion-delay-metadata": True,
            "organizations:explore-incremental-timeseries": True,
        }
        with freeze_time(now):
            first = self._do_request(data={**data, "end": now.isoformat()}, features=features)
            assert first.status_code == 200, first.content
            # The stored series has a bucket at end + 30m, which is the rounded end here.
            second = self._do_request(
                data={**data, "end": (self.end + timedelta(minutes=29)).isoformat()},
                features=features,
            )

        assert second.status_code == 200, second.content
        assert second.data["meta"]["isCached"] is True
        values = second.data["timeSeries"][0]["values"]
        assert [row["timestamp"] for row in values][-1] == self.end.timestamp() * 1000
        assert [row["value"] for row in values] == [1] * 13

    @mock.patch("sentry.api.helpers.ingestion_delay.compute_ingestion_delay_status")
    def test_buckets_starting_before_retention_are_marked_outside_it(
        self, mock_measure: MagicMock
    ) -> None:
        mock_measure.return_value = IngestionDelayStatus(
            delay_seconds=1.0,
            complete_through=self.end,
            status=IngestionStatus.HEALTHY,
        )
        with (
            freeze_time(self.end + timedelta(days=1)),
            mock.patch(
                "sentry.api.helpers.timeseries_cache.default_cache.set",
                wraps=default_cache.set,
            ) as cache_set,
        ):
            response = self._do_request(
                data={
                    "statsPeriod": "24h",
                    "interval": "1h",
                    "yAxis": "count()",
                    "query": "transaction:foo OR transaction:bar",
                    "project": self.project.id,
                    "dataset": "spans",
                    "referrer": "api.dashboards.widget.line-chart",
                },
                features={
                    "organizations:visibility-explore-view": True,
                    "organizations:measured-ingestion-delay-metadata": True,
                    "organizations:explore-incremental-timeseries": True,
                },
            )
        assert cache_set.call_count == 2
        # Find the cache call where we set the ingestion delay
        args = [arg_list.args[1] for arg_list in cache_set.call_args_list]
        assert self.end.timestamp() in args
        assert response.status_code == 200, response.content

        rows = response.data["timeSeries"][0]["values"]
        assert rows[0]["incompleteReason"] == IncompleteReason.INGESTION_PENDING
        assert rows[1]["incompleteReason"] == IncompleteReason.INGESTION_PENDING

    @mock.patch("sentry.api.endpoints.organization_events_timeseries.INGESTION_DELAY_TIMEOUT", 0.5)
    @mock.patch("sentry.api.helpers.ingestion_delay.compute_ingestion_delay_status")
    def test_ingestion_delay_timeout_is_shared_by_cache_and_response(
        self, mock_measure: MagicMock
    ) -> None:
        # The lookup finishes only after the cache write has given up waiting for it.
        # The response must then reuse that timeout instead of waiting a second time,
        # so the stored cutoff and the response agree.
        lookup_released = threading.Event()

        def slow_lookup(*args: Any, **kwargs: Any) -> IngestionDelayStatus:
            lookup_released.wait(timeout=5)
            return IngestionDelayStatus(
                delay_seconds=1.0,
                complete_through=self.end,
                status=IngestionStatus.HEALTHY,
            )

        mock_measure.side_effect = slow_lookup

        def update_then_release(*args: Any, **kwargs: Any) -> None:
            update_complete_through_cache(*args, **kwargs)
            lookup_released.set()

        with (
            mock.patch(
                "sentry.api.helpers.timeseries_cache.update_complete_through_cache",
                side_effect=update_then_release,
            ) as cutoff_update,
            mock.patch(
                "sentry.api.helpers.timeseries_cache.default_cache.set",
                wraps=default_cache.set,
            ) as cache_set,
        ):
            response = self._do_request(
                data={
                    "statsPeriod": "24h",
                    "interval": "1h",
                    "yAxis": "count()",
                    "query": "transaction:foo OR transaction:bar",
                    "project": self.project.id,
                    "dataset": "spans",
                    "referrer": "api.dashboards.widget.line-chart",
                },
                features={
                    "organizations:visibility-explore-view": True,
                    "organizations:measured-ingestion-delay-metadata": True,
                    "organizations:explore-incremental-timeseries": True,
                },
            )
        assert response.status_code == 200, response.content
        assert cutoff_update.call_count == 1
        assert cutoff_update.call_args.args[1] is None
        stored_keys = [call.args[0] for call in cache_set.call_args_list]
        assert not any(key.startswith("complete_through:") for key in stored_keys)
        assert "ingestion" not in response.data["meta"]

    def test_cache_write_skips_cutoff_without_ingestion_delay_lookup(self) -> None:
        # Without the measured ingestion delay flag no cutoff is ever written, so a cache
        # write must not spend a round trip clearing one.
        with (
            mock.patch(
                "sentry.api.helpers.timeseries_cache.default_cache.set",
                wraps=default_cache.set,
            ) as cache_set,
            mock.patch(
                "sentry.api.helpers.timeseries_cache.default_cache.delete",
                wraps=default_cache.delete,
            ) as cache_delete,
        ):
            response = self._do_request(
                data={
                    "statsPeriod": "24h",
                    "interval": "1h",
                    "yAxis": "count()",
                    "query": "transaction:foo OR transaction:bar",
                    "project": self.project.id,
                    "dataset": "spans",
                    "referrer": "api.dashboards.widget.line-chart",
                },
                features={
                    "organizations:visibility-explore-view": True,
                    "organizations:explore-incremental-timeseries": True,
                },
            )
        assert response.status_code == 200, response.content
        assert cache_set.call_count == 1
        assert cache_delete.call_count == 0

    def test_cache_merge_keeps_buckets_before_refresh_window(self) -> None:
        event_counts = [6, 0, 6, 3, 0, 3]
        spans = []
        for hour, count in enumerate(event_counts):
            spans.extend(
                [
                    self.create_span(
                        {
                            "description": "foo",
                            "sentry_tags": {"status": "success"},
                            "measurements": {"server_sample_rate": {"value": 0.1}},
                        },
                        start_ts=self.start + timedelta(hours=hour, minutes=minute),
                    )
                    for minute in range(count)
                ],
            )
        self.store_spans(spans)

        # Each hour's spans land in the first 30m bucket. A cache hit re-reads only the last 3.
        expected: list[int] = []
        for count in event_counts:
            expected.extend([count * 10, 0])
        expected_points = [
            (self.start.timestamp() * 1000 + 1_800_000 * index, value)
            for index, value in enumerate(expected)
        ]
        data = {
            "statsPeriod": "6h",
            "interval": "30m",
            "yAxis": "count(span.duration)",
            "project": self.project.id,
            "dataset": "spans",
        }
        features = {
            "organizations:discover-basic": True,
            "organizations:explore-incremental-timeseries": True,
        }

        original_get = default_cache.get
        cache_reads: list[Any] = []

        def record_get(*args: Any, **kwargs: Any) -> Any:
            value = original_get(*args, **kwargs)
            cache_reads.append(value)
            return value

        with (
            freeze_time(self.end),
            mock.patch(
                "sentry.api.helpers.timeseries_cache.default_cache.get",
                side_effect=record_get,
            ) as cache_get,
            mock.patch(
                "sentry.api.helpers.timeseries_cache.default_cache.set",
                wraps=default_cache.set,
            ) as cache_set,
        ):
            response = self._do_request(data=data, features=features)
            assert response.status_code == 200, response.content
            assert cache_get.call_count == 1
            assert cache_set.call_count == 1
            assert cache_reads == [None]
            assert len(response.data["timeSeries"]) == 1
            assert (
                series_points(
                    values_between(response.data["timeSeries"][0]["values"], self.start, self.end)
                )
                == expected_points
            )

            response = self._do_request(data=data, features=features)
            assert response.status_code == 200, response.content
        assert cache_get.call_count == 3
        assert cache_set.call_count == 2
        assert cache_reads[1] is not None
        assert len(response.data["timeSeries"]) == 1
        timeseries = response.data["timeSeries"][0]
        assert timeseries["yAxis"] == "count(span.duration)"
        assert (
            series_points(values_between(timeseries["values"], self.start, self.end))
            == expected_points
        )

    def test_shorter_window_does_not_drop_cached_buckets(self) -> None:
        self.store_spans(
            [
                self.create_span(
                    {"sentry_tags": {"transaction": "foo", "status": "success"}},
                    start_ts=self.start + timedelta(minutes=30 * index + 1),
                )
                for index in range(18)
            ]
        )
        data = {
            "interval": "30m",
            "yAxis": "count()",
            "project": self.project.id,
            "dataset": "spans",
        }
        features = {
            "organizations:discover-basic": True,
            "organizations:explore-incremental-timeseries": True,
        }
        with freeze_time(self.start + timedelta(hours=6, minutes=5)):
            response = self._do_request(data={**data, "statsPeriod": "6h"}, features=features)
            assert response.status_code == 200, response.content
        with freeze_time(self.start + timedelta(hours=9, minutes=5)):
            # Starts after the cached tail, so it can't re-read the buckets in between
            response = self._do_request(data={**data, "statsPeriod": "1h"}, features=features)
            assert response.status_code == 200, response.content
            cached = self._do_request(data={**data, "statsPeriod": "9h"}, features=features)
            assert cached.status_code == 200, cached.content
            uncached = self._do_request(
                data={**data, "statsPeriod": "9h", "skipCache": "1"}, features=features
            )
            assert uncached.status_code == 200, uncached.content
        assert cached.data["timeSeries"] == uncached.data["timeSeries"]
        assert sum(row["value"] for row in cached.data["timeSeries"][0]["values"]) == 17

    def test_top_events_shorter_window_does_not_drop_cached_buckets(self) -> None:
        self.store_spans(
            [
                self.create_span(
                    {"sentry_tags": {"transaction": transaction, "status": "success"}},
                    start_ts=self.start + timedelta(minutes=30 * index + 1),
                )
                for index in range(18)
                for transaction in ["foo", "bar"]
            ]
        )
        data = {
            "interval": "30m",
            "yAxis": "count()",
            "groupBy": ["transaction"],
            "orderby": "-count()",
            "topEvents": 2,
            "project": self.project.id,
            "dataset": "spans",
        }
        features = {
            "organizations:discover-basic": True,
            "organizations:explore-incremental-timeseries": True,
        }
        with freeze_time(self.start + timedelta(hours=6, minutes=5)):
            response = self._do_request(data={**data, "statsPeriod": "6h"}, features=features)
            assert response.status_code == 200, response.content
        with freeze_time(self.start + timedelta(hours=9, minutes=5)):
            response = self._do_request(data={**data, "statsPeriod": "1h"}, features=features)
            assert response.status_code == 200, response.content
            cached = self._do_request(data={**data, "statsPeriod": "9h"}, features=features)
            assert cached.status_code == 200, cached.content
            uncached = self._do_request(
                data={**data, "statsPeriod": "9h", "skipCache": "1"}, features=features
            )
            assert uncached.status_code == 200, uncached.content
        assert cached.data["timeSeries"] == uncached.data["timeSeries"]
        assert [
            sum(row["value"] for row in series["values"]) for series in cached.data["timeSeries"]
        ] == [17, 17]

    def test_comparison_delta_is_not_cache_candidate(self) -> None:
        with (
            mock.patch("sentry.api.helpers.timeseries_cache.default_cache.get") as cache_get,
            mock.patch("sentry.api.helpers.timeseries_cache.default_cache.set") as cache_set,
        ):
            response = self._do_request(
                data={
                    "start": self.start,
                    "end": self.end,
                    "interval": "30m",
                    "yAxis": "count(span.duration)",
                    "project": self.project.id,
                    "dataset": "spans",
                    "comparisonDelta": 24 * 60 * 60,
                },
                features={
                    "organizations:discover-basic": True,
                    "organizations:explore-incremental-timeseries": True,
                },
            )
        assert response.status_code == 200, response.content
        cache_get.assert_not_called()
        cache_set.assert_not_called()

    def test_skip_cache_bypasses_incremental_cache(self) -> None:
        data = {
            "statsPeriod": "6h",
            "interval": "30m",
            "yAxis": "count(span.duration)",
            "project": self.project.id,
            "dataset": "spans",
            "skipCache": "1",
        }
        features = {
            "organizations:discover-basic": True,
            "organizations:explore-incremental-timeseries": True,
        }
        with (
            mock.patch("sentry.api.helpers.timeseries_cache.default_cache.get") as cache_get,
            mock.patch("sentry.api.helpers.timeseries_cache.default_cache.set") as cache_set,
        ):
            response = self._do_request(data=data, features=features)
        assert response.status_code == 200, response.content
        cache_get.assert_not_called()
        cache_set.assert_not_called()

        data.pop("skipCache")
        with mock.patch(
            "sentry.api.helpers.timeseries_cache.default_cache.get",
            return_value=None,
        ) as cache_get:
            response = self._do_request(data=data, features=features)
        assert response.status_code == 200, response.content
        cache_get.assert_called()

    def test_dashboard_chart_cache_keeps_early_buckets(self) -> None:
        event_counts = [6, 0, 6, 3, 0, 3]
        spans = []
        for hour, count in enumerate(event_counts):
            spans.extend(
                [
                    self.create_span(
                        {"sentry_tags": {"transaction": "foo", "status": "success"}},
                        start_ts=self.start + timedelta(hours=hour, minutes=minute),
                    )
                    for minute in range(count)
                ]
            )
        self.store_spans(spans)
        data = {
            "statsPeriod": "6h",
            "interval": "1h",
            "yAxis": "count()",
            "query": "transaction:foo OR transaction:bar",
            "project": self.project.id,
            "dataset": "spans",
            "referrer": "api.dashboards.widget.line-chart",
        }
        features = {
            "organizations:discover-basic": True,
            "organizations:explore-incremental-timeseries": True,
        }
        # An absolute window that ended hours ago stays uncached.
        absolute = {key: value for key, value in data.items() if key != "statsPeriod"}
        absolute["start"] = self.start
        absolute["end"] = self.end
        with (
            mock.patch("sentry.api.helpers.timeseries_cache.default_cache.get") as cache_get,
            mock.patch("sentry.api.helpers.timeseries_cache.default_cache.set") as cache_set,
        ):
            response = self._do_request(data=absolute, features=features)
        assert response.status_code == 200, response.content
        cache_get.assert_not_called()
        cache_set.assert_not_called()

        original_get = default_cache.get
        cache_reads: list[Any] = []

        def record_get(*args: Any, **kwargs: Any) -> Any:
            value = original_get(*args, **kwargs)
            cache_reads.append(value)
            return value

        with (
            freeze_time(self.end),
            mock.patch(
                "sentry.api.helpers.timeseries_cache.default_cache.get",
                side_effect=record_get,
            ),
            mock.patch(
                "sentry.api.helpers.timeseries_cache.default_cache.set",
                wraps=default_cache.set,
            ) as cache_set,
        ):
            first = self._do_request(data=data, features=features)
            assert first.status_code == 200, first.content
            second = self._do_request(data=data, features=features)
            assert second.status_code == 200, second.content
        assert cache_reads[0] is None
        assert cache_reads[1] is not None
        assert first.data["meta"]["isCached"] is False
        assert second.data["meta"]["isCached"] is True
        assert cache_set.call_args.kwargs["timeout"] == 4 * 60 * 60
        assert first.data["timeSeries"] == second.data["timeSeries"]
        assert [
            row["value"]
            for row in values_between(first.data["timeSeries"][0]["values"], self.start, self.end)
        ] == event_counts

    def test_cache_ttl_keeps_longest_window(self) -> None:
        self.store_spans(
            [
                self.create_span(
                    {"sentry_tags": {"transaction": "foo", "status": "success"}},
                    start_ts=self.end - timedelta(minutes=30),
                )
            ]
        )
        data = {
            "interval": "1m",
            "yAxis": "count()",
            "project": self.project.id,
            "dataset": "spans",
        }
        features = {
            "organizations:discover-basic": True,
            "organizations:explore-incremental-timeseries": True,
        }
        timeouts = []
        for period in ["1h", "3h", "1h"]:
            with (
                freeze_time(self.end),
                mock.patch(
                    "sentry.api.helpers.timeseries_cache.default_cache.set",
                    wraps=default_cache.set,
                ) as cache_set,
            ):
                response = self._do_request(data={**data, "statsPeriod": period}, features=features)
            assert response.status_code == 200, response.content
            timeouts.append(max(call.kwargs["timeout"] for call in cache_set.call_args_list))
        assert timeouts[0] == 60 * 60
        assert timeouts[1] >= 3 * 60 * 60
        # A short window refreshing a longer series keeps the longer series' TTL
        assert timeouts[2] == timeouts[1]

    def test_cache_ttl_stays_with_window_while_refreshing(self) -> None:
        self.store_spans(
            [
                self.create_span(
                    {"sentry_tags": {"transaction": "foo", "status": "success"}},
                    start_ts=self.end - timedelta(minutes=30),
                )
            ]
        )
        data = {
            "statsPeriod": "1h",
            "interval": "1m",
            "yAxis": "count()",
            "project": self.project.id,
            "dataset": "spans",
        }
        features = {
            "organizations:discover-basic": True,
            "organizations:explore-incremental-timeseries": True,
        }
        timeouts = []
        # Each refresh keeps the buckets before its window, so the stored series outgrows it
        for minutes in [0, 40, 80, 120, 160, 200]:
            with (
                freeze_time(self.end + timedelta(minutes=minutes)),
                mock.patch(
                    "sentry.api.helpers.timeseries_cache.default_cache.set",
                    wraps=default_cache.set,
                ) as cache_set,
            ):
                response = self._do_request(data=data, features=features)
            assert response.status_code == 200, response.content
            timeouts.append(cache_set.call_args_list[0].kwargs["timeout"])
        assert timeouts == [60 * 60] * 6

    def test_absolute_window_ending_now_uses_the_cache(self) -> None:
        event_counts = [6, 0, 6, 3, 0, 3]
        spans = []
        for hour, count in enumerate(event_counts):
            spans.extend(
                [
                    self.create_span(
                        {"sentry_tags": {"transaction": "foo", "status": "success"}},
                        start_ts=self.start + timedelta(hours=hour, minutes=minute),
                    )
                    for minute in range(count)
                ]
            )
        self.store_spans(spans)
        data = {
            "start": self.start,
            "end": self.end - timedelta(seconds=16),
            "interval": "1h",
            "yAxis": "count()",
            "project": self.project.id,
            "dataset": "spans",
        }
        features = {
            "organizations:discover-basic": True,
            "organizations:explore-incremental-timeseries": True,
        }
        with freeze_time(self.end):
            first = self._do_request(data=data, features=features)
            assert first.status_code == 200, first.content
            second = self._do_request(data=data, features=features)
            assert second.status_code == 200, second.content
        assert first.data["meta"]["isCached"] is False
        assert second.data["meta"]["isCached"] is True
        assert first.data["timeSeries"] == second.data["timeSeries"]
        assert [
            row["value"]
            for row in values_between(first.data["timeSeries"][0]["values"], self.start, self.end)
        ] == event_counts

    def test_unaligned_absolute_window_matches_uncached_response(self) -> None:
        event_counts = [6, 0, 6, 3, 0, 3]
        spans = []
        for hour, count in enumerate(event_counts):
            spans.extend(
                [
                    self.create_span(
                        {"sentry_tags": {"transaction": "foo", "status": "success"}},
                        start_ts=self.start + timedelta(hours=hour, minutes=30 + minute),
                    )
                    for minute in range(count)
                ]
            )
        self.store_spans(spans)
        data = {
            "start": self.start + timedelta(minutes=23, seconds=7),
            "end": self.end - timedelta(seconds=16),
            "interval": "1h",
            "yAxis": "count()",
            "project": self.project.id,
            "dataset": "spans",
        }
        with freeze_time(self.end):
            uncached = self._do_request(data=data)
            assert uncached.status_code == 200, uncached.content
            features = {
                "organizations:discover-basic": True,
                "organizations:explore-incremental-timeseries": True,
            }
            first = self._do_request(data=data, features=features)
            assert first.status_code == 200, first.content
            second = self._do_request(data=data, features=features)
            assert second.status_code == 200, second.content
        assert second.data["meta"]["isCached"] is True
        assert first.data["timeSeries"] == uncached.data["timeSeries"]
        assert second.data["timeSeries"] == uncached.data["timeSeries"]

    def test_dashboard_comparison_is_not_cache_candidate(self) -> None:
        features = {
            "organizations:discover-basic": True,
            "organizations:explore-incremental-timeseries": True,
        }
        with (
            mock.patch("sentry.api.helpers.timeseries_cache.default_cache.get") as cache_get,
            mock.patch("sentry.api.helpers.timeseries_cache.default_cache.set") as cache_set,
        ):
            response = self._do_request(
                data={
                    "start": self.start,
                    "end": self.end,
                    "interval": "1h",
                    "yAxis": "count()",
                    "project": self.project.id,
                    "dataset": "spans",
                    "comparisonDelta": 24 * 60 * 60,
                    "referrer": "api.dashboards.widget.line-chart",
                },
                features=features,
            )
        assert response.status_code == 200, response.content
        cache_get.assert_not_called()
        cache_set.assert_not_called()

    def test_dashboard_chart_cache_keeps_extra_axes(self) -> None:
        event_counts = [6, 0, 6, 4, 0, 4]
        spans = []
        for hour, count in enumerate(event_counts):
            spans.extend(
                [
                    self.create_span(
                        {"description": "foo", "sentry_tags": {"status": "success"}},
                        duration=1000,
                        start_ts=self.start + timedelta(hours=hour, minutes=minute),
                    )
                    for minute in range(count)
                ]
            )
        self.store_spans(spans)
        features = {
            "organizations:discover-basic": True,
            "organizations:explore-incremental-timeseries": True,
        }
        with freeze_time(self.end):
            multi_axis = self._do_request(
                data={
                    "statsPeriod": "6h",
                    "interval": "1h",
                    "yAxis": ["count()", "p95(span.duration)"],
                    "project": self.project.id,
                    "dataset": "spans",
                    "referrer": "api.dashboards.widget.area-chart",
                },
                features=features,
            )
            assert multi_axis.status_code == 200, multi_axis.content
            multi_axis_again = self._do_request(
                data={
                    "statsPeriod": "6h",
                    "interval": "1h",
                    "yAxis": ["count()", "p95(span.duration)"],
                    "project": self.project.id,
                    "dataset": "spans",
                    "referrer": "api.dashboards.widget.area-chart",
                },
                features=features,
            )
        assert multi_axis_again.status_code == 200, multi_axis_again.content
        assert multi_axis.data["timeSeries"] == multi_axis_again.data["timeSeries"]
        assert [series["yAxis"] for series in multi_axis.data["timeSeries"]] == [
            "count()",
            "p95(span.duration)",
        ]
        count_series = values_between(
            multi_axis.data["timeSeries"][0]["values"], self.start, self.end
        )
        assert [row["value"] for row in count_series] == event_counts
        assert all(row["confidence"] in ("high", "low", None) for row in count_series)
        assert count_series[0]["sampleCount"] == event_counts[0]

    def test_dashboard_top_events_is_not_cache_candidate(self) -> None:
        spans = []
        for minute in range(5):
            spans.append(
                self.create_span(
                    {"sentry_tags": {"transaction": "foo", "status": "success"}},
                    start_ts=self.start + timedelta(minutes=minute),
                )
            )
        for minute in range(4):
            spans.append(
                self.create_span(
                    {"sentry_tags": {"transaction": "baz", "status": "success"}},
                    start_ts=self.start + timedelta(minutes=minute),
                )
            )
        for minute in range(6):
            spans.append(
                self.create_span(
                    {"sentry_tags": {"transaction": "bar", "status": "success"}},
                    start_ts=self.start + timedelta(hours=5, minutes=minute),
                )
            )
        self.store_spans(spans)
        data = {
            "start": self.start,
            "end": self.end,
            "interval": "1h",
            "yAxis": "count()",
            "groupBy": ["transaction"],
            "orderby": "-count()",
            "topEvents": 2,
            "project": self.project.id,
            "dataset": "spans",
            "referrer": "api.dashboards.widget.bar-chart",
        }
        features = {
            "organizations:discover-basic": True,
            "organizations:explore-incremental-timeseries": True,
        }
        with (
            mock.patch("sentry.api.helpers.timeseries_cache.default_cache.get") as cache_get,
            mock.patch("sentry.api.helpers.timeseries_cache.default_cache.set") as cache_set,
        ):
            first = self._do_request(data=data, features=features)
        assert first.status_code == 200, first.content
        cache_get.assert_not_called()
        cache_set.assert_not_called()

        series_by_group = {}
        for series in first.data["timeSeries"]:
            group = series["groupBy"]
            key = None if group is None else group[0]["value"]
            series_by_group[key] = [row["value"] for row in series["values"]]
        assert series_by_group["bar"][0] == 0
        assert series_by_group["bar"][-1] == 6
        assert series_by_group["foo"][0] == 5
        assert series_by_group["foo"][-1] == 0
        assert series_by_group[None][0] == 4
        assert series_by_group[None][-1] == 0

    def test_top_events_cache(self) -> None:
        event_counts = {
            "foo": [5, 0, 0, 0, 0, 0],
            "bar": [0, 0, 0, 0, 0, 6],
            "baz": [4, 0, 0, 0, 0, 0],
        }
        spans = []
        for transaction, counts in event_counts.items():
            for hour, count in enumerate(counts):
                spans.extend(
                    [
                        self.create_span(
                            {"sentry_tags": {"transaction": transaction, "status": "success"}},
                            start_ts=self.start + timedelta(hours=hour, minutes=minute),
                        )
                        for minute in range(count)
                    ]
                )
        self.store_spans(spans)
        data = {
            "statsPeriod": "6h",
            "interval": "30m",
            "yAxis": "count()",
            "groupBy": ["transaction"],
            "orderby": "-count()",
            "topEvents": 2,
            "project": self.project.id,
            "dataset": "spans",
        }
        features = {
            "organizations:discover-basic": True,
            "organizations:explore-incremental-timeseries": True,
        }
        with (
            freeze_time(self.end),
            mock.patch.object(
                Spans,
                "run_top_events_timeseries_query",
                wraps=Spans.run_top_events_timeseries_query,
            ) as timeseries_query,
        ):
            first = self._do_request(data=data, features=features)
            assert first.status_code == 200, first.content
            second = self._do_request(data=data, features=features)
            assert second.status_code == 200, second.content
        assert narrowed_calls(timeseries_query) == 1
        assert first.data["meta"]["isCached"] is False
        assert second.data["meta"]["isCached"] is True
        assert second.data["timeSeries"] == first.data["timeSeries"]

        series_by_group = {}
        for series in second.data["timeSeries"]:
            group = series["groupBy"]
            key = None if group is None else group[0]["value"]
            series_by_group[key] = sum(
                row["value"] for row in values_between(series["values"], self.start, self.end)
            )
        assert series_by_group == {"bar": 6, "foo": 5, None: 4}

    def test_top_events_cache_misses_when_top_events_change(self) -> None:
        event_counts = {
            "foo": [5, 0, 0, 0, 0, 0],
            "bar": [0, 0, 0, 0, 0, 6],
            "baz": [4, 0, 0, 0, 0, 0],
        }
        spans = []
        for transaction, counts in event_counts.items():
            for hour, count in enumerate(counts):
                spans.extend(
                    [
                        self.create_span(
                            {"sentry_tags": {"transaction": transaction, "status": "success"}},
                            start_ts=self.start + timedelta(hours=hour, minutes=minute),
                        )
                        for minute in range(count)
                    ]
                )
        self.store_spans(spans)
        data = {
            "statsPeriod": "6h",
            "interval": "30m",
            "yAxis": "count()",
            "groupBy": ["transaction"],
            "orderby": "-count()",
            "topEvents": 2,
            "project": self.project.id,
            "dataset": "spans",
        }
        features = {
            "organizations:discover-basic": True,
            "organizations:explore-incremental-timeseries": True,
        }
        find_top_events = Spans.run_top_events_table_query

        def reversed_top_events(**kwargs: Any) -> Any:
            top_events = find_top_events(**kwargs)
            top_events["data"] = list(reversed(top_events["data"]))
            return top_events

        with (
            freeze_time(self.end),
            mock.patch.object(
                Spans,
                "run_top_events_timeseries_query",
                wraps=Spans.run_top_events_timeseries_query,
            ) as timeseries_query,
        ):
            first = self._do_request(data=data, features=features)
            assert first.status_code == 200, first.content
            # Snuba caches the identical table query, so change the top events directly.
            with mock.patch.object(
                Spans, "run_top_events_table_query", side_effect=reversed_top_events
            ):
                second = self._do_request(data=data, features=features)
            assert second.status_code == 200, second.content
        assert narrowed_calls(timeseries_query) == 0
        assert second.data["meta"]["isCached"] is False
        assert [
            (series["groupBy"], series["meta"]["order"]) for series in second.data["timeSeries"]
        ] == [
            ([{"key": "transaction", "value": "foo"}], 0),
            ([{"key": "transaction", "value": "bar"}], 1),
            (None, 2),
        ]

    def test_top_events_cache_fills_empty_narrowed_window(self) -> None:
        event_counts = {
            "foo": [5, 0, 0, 0, 0, 0],
            "bar": [6, 0, 0, 0, 0, 0],
            "baz": [4, 0, 0, 0, 0, 0],
        }
        spans = []
        for transaction, counts in event_counts.items():
            for hour, count in enumerate(counts):
                spans.extend(
                    [
                        self.create_span(
                            {"sentry_tags": {"transaction": transaction, "status": "success"}},
                            start_ts=self.start + timedelta(hours=hour, minutes=minute),
                        )
                        for minute in range(count)
                    ]
                )
        self.store_spans(spans)
        data = {
            "statsPeriod": "6h",
            "interval": "30m",
            "yAxis": "count()",
            "groupBy": ["transaction"],
            "orderby": "-count()",
            "topEvents": 2,
            "project": self.project.id,
            "dataset": "spans",
        }
        features = {
            "organizations:discover-basic": True,
            "organizations:explore-incremental-timeseries": True,
        }
        with (
            freeze_time(self.end),
            mock.patch.object(
                Spans,
                "run_top_events_timeseries_query",
                wraps=Spans.run_top_events_timeseries_query,
            ) as timeseries_query,
        ):
            first = self._do_request(data=data, features=features)
            assert first.status_code == 200, first.content
            second = self._do_request(data=data, features=features)
            assert second.status_code == 200, second.content
        assert narrowed_calls(timeseries_query) == 1
        assert second.data["meta"]["isCached"] is True
        assert second.data["timeSeries"] == first.data["timeSeries"]

    def test_top_events_invalid_interval_skips_table_query(self) -> None:
        with mock.patch.object(Spans, "_run_table_query") as run_table_query:
            response = self._do_request(
                data={
                    "statsPeriod": "6h",
                    "interval": "7m",
                    "yAxis": "count()",
                    "groupBy": ["transaction"],
                    "orderby": "-count()",
                    "topEvents": 2,
                    "project": self.project.id,
                    "dataset": "spans",
                },
            )
        assert response.status_code == 400, response.content
        run_table_query.assert_not_called()
