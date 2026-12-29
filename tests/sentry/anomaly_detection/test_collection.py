from datetime import timedelta, timezone
from typing import Any
from unittest import mock

import msgspec
import pytest
from google.protobuf.timestamp_pb2 import Timestamp
from sentry_protos.snuba.v1.endpoint_time_series_pb2 import (
    DataPoint,
    TimeSeries,
    TimeSeriesRequest,
    TimeSeriesResponse,
)
from snuba_sdk import Column, Condition, Function, Op

from sentry.anomaly_detection.contracts import (
    ChangeType,
    Episode,
    Metric,
    Minute,
    SeriesKey,
    SeriesRow,
    Service,
    Signal,
    hour_of,
    utc_minute,
)
from sentry.anomaly_detection.correlation.footprint import (
    FOOTPRINT_DEFERRED,
    CallEdge,
    ServiceSlice,
    TraceFootprint,
)
from sentry.anomaly_detection.inputs import measurements, new_failures, trace_lookup
from sentry.anomaly_detection.inputs.measurements import (
    ERROR_RELEASE,
    ERROR_USER,
    MAX_ENVIRONMENTS,
    MAX_SLICES,
    REQUEST_QUERY,
    ErrorInventory,
    IncompleteCollection,
    RequestInventory,
    bypass_environment_cache,
    collect,
)
from sentry.anomaly_detection.inputs.query import ScopedSpans
from sentry.anomaly_detection.inputs.shapes import DailyShapes
from sentry.anomaly_detection.state import client
from sentry.snuba.dataset import Dataset
from sentry.snuba.referrer import Referrer
from sentry.snuba.rpc_dataset_common import LimitBy as SpanLimitBy
from sentry.snuba.rpc_dataset_common import TableQuery
from sentry.snuba.spans_rpc import Spans
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.features import with_feature
from sentry.utils import snuba_rpc
from sentry.utils.snuba import SnubaError

START = utc_minute(2025, 10, 1)
MINUTE = timedelta(minutes=1)
RAW_SNQL = "sentry.anomaly_detection.inputs.query.raw_snql_query"


def _bulk(*replies: dict[str, list[dict[str, Any]]]) -> mock.Mock:
    """Answer each bulk span call with its rows by query name; unnamed queries are empty."""
    pending = list(replies)

    def run(queries: list[TableQuery]) -> dict[str, dict[str, list[dict[str, Any]]]]:
        reply = pending.pop(0) if pending else {}
        return {str(query.name): {"data": reply.get(str(query.name), [])} for query in queries}

    return mock.Mock(side_effect=run)


class TestCollection(TestCase):
    def test_snql_errors_keep_explicit_scopes_and_missing_values(self) -> None:
        start = START.astimezone(timezone(timedelta(hours=-7)))
        replies = [
            {"data": [{"env": "prod,blue"}, {"env": ""}]},
            {"data": []},  # No previously active environments outside current discovery.
            {"data": [{"env": "prod,blue", ERROR_RELEASE: "service,2"}]},
            {
                "data": [
                    {"time": "2025-10-01T00:00:00Z", "env": "", "count()": 8, "users": 0},
                    {"time": "2025-10-01T00:01:00Z", "env": "prod,blue", "count()": 4, "users": 2},
                ]
            },
            {
                "data": [
                    {
                        "time": "2025-10-01T00:01:00+00:00",
                        "env": "prod,blue",
                        ERROR_RELEASE: "service,2",
                        "count()": 4,
                        "users": 2,
                    }
                ]
            },
        ]
        with (
            mock.patch(RAW_SNQL, side_effect=replies) as raw,
            mock.patch.object(Spans, "filter_project", return_value=False),
        ):
            rows = collect(self.organization, [self.project], start, start + 2 * MINUTE, "1m")

        project = self.project.id
        expected = [
            (START, Signal.ERRORS, "", "", 8.0, 0.0),
            (START, Signal.ERRORS, "prod,blue", "", 0.0, 0.0),
            (START + MINUTE, Signal.ERRORS, "", "", 0.0, 0.0),
            (START + MINUTE, Signal.ERRORS, "prod,blue", "", 4.0, 2.0),
            (START, Signal.ERRORS_BY_RELEASE, "prod,blue", "service,2", 0.0, 0.0),
            (START + MINUTE, Signal.ERRORS_BY_RELEASE, "prod,blue", "service,2", 4.0, 2.0),
        ]
        assert {(row.ts, row.key): row.value for row in rows} == {
            (ts, SeriesKey(project, env, signal, metric, dimension)): value
            for ts, signal, env, dimension, count, users in expected
            for metric, value in [(Metric.COUNT, count), (Metric.COUNT_UNIQUE_USER, users)]
        }
        assert raw.call_count == 5
        for index, call in enumerate(raw.call_args_list):
            assert call.kwargs["referrer"] == Referrer.ANOMALY_DETECTION_COLLECT
            (request,) = call.args
            request.serialize()
            assert request.dataset == Dataset.Events.value
            assert request.tenant_ids == {"organization_id": self.organization.id}
            assert request.query.where[0].rhs == self.project.id
            assert request.query.where[1].rhs == START - timedelta(days=int(index == 1))
            assert request.query.where[2].op == Op.LT
        for call in raw.call_args_list[3:]:
            query = call.args[0].query
            assert query.granularity.granularity == 60
            assert query.select == [
                Function("count", []),
                Function("uniq", [Column(ERROR_USER)], "users"),
            ]
            assert len(query.where) == 4  # Project, time range, and environment/release scope.

    def test_spans_catalog_and_sparse_protobuf_response(self) -> None:
        env = 'prod,"blue"'
        dimensions = {
            "transaction": "GET /foo,*",
            "db.name": "primary",
            "span.domain": "example.com",
        }
        moment = Timestamp(seconds=int(START.timestamp()))
        next_minute = Timestamp(seconds=moment.seconds + 60)
        grouping_queries: set[str] = set()

        def discover(
            *, query_string: str, selected_columns: list[str], **kwargs: object
        ) -> dict[str, list[dict[str, str | int]]]:
            grouping_queries.add(query_string)
            if selected_columns == ["environment", "count()"]:
                return {"data": [{"environment": env, "count()": 1000}]}
            dimension = selected_columns[1]
            return {"data": [{"environment": env, dimension: dimensions[dimension]}]}

        def timeseries(requests: list[TimeSeriesRequest]) -> list[TimeSeriesResponse]:
            (request,) = requests
            group = {request.group_by[0].name: env}
            if len(request.group_by) == 2:
                labels = [expr.label for expr in request.expressions]
                # This fixture gives all three dimensions unique values; use the
                # structured filter rather than concatenating group labels.
                for dimension, value in dimensions.items():
                    if value in str(request.filter):
                        group[request.group_by[1].name] = dimensions[dimension]
                        break
                assert len(group) == 2
            else:
                labels = [expr.label for expr in request.expressions]
            if "http.response.status_code" in str(request.filter):
                return [TimeSeriesResponse()]
            values = {
                "count()": 1000,
                "count_sample()": 100,
                "p95(span.duration)": 30.0,
                "failure_rate()": 0.0,
            }
            return [
                TimeSeriesResponse(
                    result_timeseries=[
                        TimeSeries(
                            label=label,
                            group_by_attributes=group,
                            buckets=[moment, next_minute],
                            data_points=[
                                DataPoint(data=values[label], data_present=True),
                                DataPoint(data=0, data_present=False),
                            ],
                        )
                        for label in labels
                    ]
                )
            ]

        with (
            mock.patch(RAW_SNQL, return_value={"data": []}),
            mock.patch.object(Spans, "filter_project", return_value=True),
            mock.patch.object(Spans, "run_table_query", side_effect=discover) as table,
            mock.patch.object(snuba_rpc, "timeseries_rpc", side_effect=timeseries) as rpc,
        ):
            rows = collect(self.organization, [self.project], START, START + 3 * MINUTE, "1m")
        assert grouping_queries == {
            "is_transaction:true",
            "span.category:db",
            "span.op:http.client",
        }
        assert table.call_count == 6
        # Environment discovery for outbound slices only counts spans that name the slice.
        named = {measurements.REQUEST_QUERY: ""} | {
            signal.query: signal.dimension
            for signal in measurements.SPAN_SLICES
            if signal.query != measurements.REQUEST_QUERY
        }
        for call in table.call_args_list:
            kwargs = call.kwargs
            assert kwargs["referrer"] == Referrer.ANOMALY_DETECTION_COLLECT
            assert kwargs.get("sampling_mode") is None
            config = kwargs["config"]
            assert isinstance(config, ScopedSpans)
            if len(kwargs["selected_columns"]) == 2:
                assert kwargs["limit"] == MAX_ENVIRONMENTS + 1
                assert kwargs.get("limit_by") is None
                assert config.filters == ()
                assert config.named_dimension == named[kwargs["query_string"]]
            else:
                dimension = kwargs["selected_columns"][1]
                assert kwargs["limit"] == MAX_SLICES + 1
                assert kwargs["limit_by"] == SpanLimitBy(columns=["environment"], limit=MAX_SLICES)
                assert config.filters == (("environment", (env,)),)
                assert config.named_dimension == dimension
        for call in rpc.call_args_list:
            (request,) = call.args[0]
            assert request.meta.organization_id == self.organization.id
            assert list(request.meta.project_ids) == [self.project.id]
            assert request.granularity_secs == 60
        assert len(rpc.call_args_list) == 5
        project = self.project.id
        requests, failed = Signal.REQUESTS, Signal.FAILED_REQUESTS
        assert SeriesRow(START, SeriesKey(project, env, requests, Metric.COUNT), 1000.0) in rows
        assert (
            SeriesRow(START, SeriesKey(project, env, requests, Metric.COUNT_SAMPLE), 100.0) in rows
        )
        for metric in (Metric.COUNT, Metric.COUNT_SAMPLE):
            assert SeriesRow(START, SeriesKey(project, env, failed, metric), 0.0) in rows
            assert SeriesRow(START + MINUTE, SeriesKey(project, env, requests, metric), 0.0) in rows
            assert (
                SeriesRow(START + 2 * MINUTE, SeriesKey(project, env, requests, metric), 0.0)
                in rows
            )
        assert all(ts == START for ts, key, _ in rows if key.signal == Signal.FAILED_REQUESTS)
        assert (
            SeriesRow(
                START,
                SeriesKey(
                    project, env, Signal.ENDPOINTS, Metric.FAILURE_RATE, dimensions["transaction"]
                ),
                0.0,
            )
            in rows
        )
        assert (
            SeriesRow(
                START,
                SeriesKey(project, env, Signal.OUTBOUND_DB, Metric.P95_DURATION, "primary"),
                30.0,
            )
            in rows
        )
        assert (
            SeriesRow(
                START + MINUTE,
                SeriesKey(project, env, Signal.OUTBOUND_HTTP, Metric.P95_DURATION, "example.com"),
                None,
            )
            in rows
        )
        # A covered slice with no traffic in a bucket counts 0, without latency or failures.
        empty = [
            (metric, value)
            for ts, (_, _, _, metric, dim), value in rows
            if ts in (START + MINUTE, START + 2 * MINUTE) and dim
        ]
        assert {metric for metric, _ in empty} == {
            Metric.COUNT,
            Metric.COUNT_SAMPLE,
            Metric.P95_DURATION,
            Metric.FAILURE_RATE,
        }
        assert all(value == (0.0 if metric.is_count else None) for metric, value in empty)

    def test_propagates_failure_and_rejects_overflowing_slice_partitions(self) -> None:
        with (
            mock.patch(
                RAW_SNQL,
                side_effect=[
                    {"data": [{"env": "prod"}]},
                    {"data": []},
                    {"data": []},
                    SnubaError("query failure"),
                ],
            ),
            mock.patch.object(Spans, "filter_project", return_value=False),
        ):
            with pytest.raises(SnubaError, match="query failure"):
                collect(self.organization, [self.project], START, START + MINUTE, "1m")

        # LIMIT BY caps null and empty environments as separate partitions, so
        # more rows than both partitions allow means the bound was not applied.
        slices = [
            {"environment": None, "transaction": f"/null-{i}"} for i in range(2 * MAX_SLICES + 1)
        ]
        with (
            mock.patch(RAW_SNQL, return_value={"data": []}),
            mock.patch.object(Spans, "filter_project", return_value=True),
            mock.patch.object(
                Spans,
                "run_table_query",
                side_effect=[{"data": [{"environment": None}]}, {"data": slices}],
            ),
            mock.patch.object(snuba_rpc, "timeseries_rpc", return_value=[TimeSeriesResponse()]),
        ):
            with pytest.raises(IncompleteCollection, match="partition limit"):
                collect(self.organization, [self.project], START, START + MINUTE, "1m")

    @with_feature("projects:anomaly-detector-ai-signals")
    def test_failed_ai_query_keeps_other_signals(self) -> None:
        def discover(*, query_string: str, **kwargs: object) -> dict[str, list[dict[str, Any]]]:
            if query_string == "gen_ai.operation.type:ai_client":
                raise SnubaError("query failure")
            if query_string == REQUEST_QUERY:
                return {"data": [{"environment": "prod", "transaction": "/a", "count()": 1}]}
            return {"data": []}

        with (
            mock.patch(RAW_SNQL, return_value={"data": []}),
            mock.patch.object(Spans, "filter_project", return_value=True),
            mock.patch.object(Spans, "run_table_query", side_effect=discover),
            mock.patch.object(snuba_rpc, "timeseries_rpc", return_value=[TimeSeriesResponse()]),
        ):
            rows = collect(self.organization, [self.project], START, START + MINUTE, "1m")

        assert {row.key.signal for row in rows} == {
            Signal.ERRORS,
            Signal.REQUESTS,
            Signal.ENDPOINTS,
        }

    def test_merges_null_and_empty_environment_slices(self) -> None:
        # Null and empty environments are separate LIMIT BY partitions of the ""
        # scope. Together they exceed its slice bound, so the busiest merged
        # slices are kept: "/null-9" ranks first on its combined count, and
        # "/empty" ties "/null-5" but sorts first, leaving out "/null-8".
        slices: list[dict[str, Any]] = [
            *(
                {"environment": None, "transaction": f"/null-{i}", "count()": 100 - i}
                for i in range(MAX_SLICES)
            ),
            {"environment": "", "transaction": "/null-9", "count()": 50},
            {"environment": "", "transaction": "/empty", "count()": 95},
        ]

        def discover(
            *, query_string: str, selected_columns: list[str], **kwargs: object
        ) -> dict[str, list[dict[str, Any]]]:
            if selected_columns == ["environment", "count()"]:
                if query_string == REQUEST_QUERY:
                    return {"data": [{"environment": None, "count()": 5}]}
                return {"data": []}
            return {"data": slices}

        with (
            mock.patch(RAW_SNQL, return_value={"data": []}),
            mock.patch.object(Spans, "filter_project", return_value=True),
            mock.patch.object(Spans, "run_table_query", side_effect=discover) as table,
            mock.patch.object(snuba_rpc, "timeseries_rpc", return_value=[TimeSeriesResponse()]),
        ):
            rows = collect(self.organization, [self.project], START, START + MINUTE, "1m")

        assert table.call_args_list[1].kwargs["limit"] == 2 * MAX_SLICES + 1
        endpoints = {row.key.dim_value for row in rows if row.key.signal == Signal.ENDPOINTS}
        assert endpoints == {f"/null-{i}" for i in range(MAX_SLICES) if i != 8} | {"/empty"}
        assert {row.key.env for row in rows if row.key.signal == Signal.ENDPOINTS} == {""}

    def test_null_and_empty_environments_leave_room_for_another_scope(self) -> None:
        ranked: list[dict[str, Any]] = [
            {"environment": None, "count()": 50},
            {"environment": "", "count()": 40},
            {"environment": "prod", "count()": 30},
            {"environment": "stage", "count()": 20},
        ]

        def discover(
            *, query_string: str, selected_columns: list[str], limit: int, **kwargs: object
        ) -> dict[str, list[dict[str, Any]]]:
            if query_string == REQUEST_QUERY and selected_columns == ["environment", "count()"]:
                return {"data": ranked[:limit]}
            return {"data": []}

        with (
            mock.patch.object(measurements, "MAX_ENVIRONMENTS", 2),
            mock.patch(RAW_SNQL, return_value={"data": []}),
            mock.patch.object(Spans, "filter_project", return_value=True),
            mock.patch.object(Spans, "run_table_query", side_effect=discover),
            mock.patch.object(snuba_rpc, "timeseries_rpc", return_value=[TimeSeriesResponse()]),
        ):
            rows = collect(self.organization, [self.project], START, START + MINUTE, "1m")

        assert {row.key.env for row in rows if row.key.signal == Signal.ERRORS} == {"", "prod"}

    def test_hourly_request_and_reject_foreign_project(self) -> None:
        foreign = self.create_project(organization=self.create_organization())
        with mock.patch(RAW_SNQL) as raw:
            with pytest.raises(ValueError, match="belong to the organization"):
                collect(
                    self.organization,
                    [self.project, foreign],
                    START,
                    START + timedelta(hours=1),
                    "1h",
                )
            raw.assert_not_called()
        with (
            mock.patch(
                RAW_SNQL,
                side_effect=[
                    {"data": [{"env": "test"}]},
                    {"data": []},
                    {"data": []},
                    {"data": []},
                ],
            ) as raw,
            mock.patch.object(Spans, "filter_project", return_value=False),
        ):
            rows = collect(
                self.organization, [self.project], START, START + timedelta(hours=1), "1h"
            )
        project = self.project.id
        assert rows == [
            SeriesRow(hour_of(START), SeriesKey(project, "test", Signal.ERRORS, Metric.COUNT), 0.0),
            SeriesRow(
                hour_of(START),
                SeriesKey(project, "test", Signal.ERRORS, Metric.COUNT_UNIQUE_USER),
                0.0,
            ),
        ]
        assert raw.call_args.args[0].query.granularity.granularity == 3600

    def test_environment_inventory_is_cached_and_merged_with_current_window(self) -> None:
        lookback = START - timedelta(days=1)

        def discover(
            *, params: Any, query_string: str, selected_columns: list[str], **kwargs: object
        ) -> dict[str, list[dict[str, Any]]]:
            if query_string != REQUEST_QUERY or selected_columns != ["environment", "count()"]:
                return {"data": []}
            if params.start == lookback:
                return {
                    "data": [
                        {"environment": "prod", "count()": 50},
                        {"environment": "stage", "count()": 5},
                    ]
                }
            return {"data": [{"environment": "preview", "count()": 10}]}

        with (
            mock.patch.object(measurements, "MAX_ENVIRONMENTS", 2),
            mock.patch(RAW_SNQL, return_value={"data": []}) as raw,
            mock.patch.object(Spans, "filter_project", return_value=True),
            mock.patch.object(Spans, "run_table_query", side_effect=discover) as table,
            mock.patch.object(snuba_rpc, "timeseries_rpc", return_value=[TimeSeriesResponse()]),
        ):
            first = collect(self.organization, [self.project], START, START + MINUTE, "1m")
            second = collect(
                self.organization, [self.project], START + MINUTE, START + 2 * MINUTE, "1m"
            )

        # Request scopes also keep their errors measurable, so errors show the ranking.
        assert {row.key.env for row in first if row.key.signal == Signal.ERRORS} == {
            "prod",
            "stage",
        }
        # The cached inventory is merged with the current window, busiest first.
        assert {row.key.env for row in second if row.key.signal == Signal.ERRORS} == {
            "prod",
            "preview",
        }
        request_windows = [
            (call.kwargs["params"].start, call.kwargs["params"].end)
            for call in table.call_args_list
            if call.kwargs["query_string"] == REQUEST_QUERY
            and len(call.kwargs["selected_columns"]) == 2
        ]
        assert request_windows == [
            (lookback, START + MINUTE),
            (START + MINUTE, START + 2 * MINUTE),
        ]
        # The errors inventory scans the lookback once.
        error_starts = [call.args[0].query.where[1].rhs for call in raw.call_args_list]
        assert [rhs for rhs in error_starts if rhs < START] == [lookback]
        # Inventories live in the organization's Redis slot and expire on their own.
        for dataset in ("errors", "spans"):
            key = (
                f"anomaly-detection:{{{self.organization.id}}}:environments:v2:"
                f"{self.project.id}:{dataset}:60"
            )
            assert 0 < client().ttl(key) <= 600

    def test_errors_inventory_is_not_shared_between_periods(self) -> None:
        past = START - timedelta(days=30)

        def discover(request: Any, **kwargs: object) -> dict[str, list[dict[str, Any]]]:
            start, end = (condition.rhs for condition in request.query.where[1:3])
            if end - start < timedelta(days=1):
                return {"data": []}  # Only the lookback has errors.
            return {"data": [{"env": "current" if end >= START else "past"}]}

        windows = [
            (past, past + 150 * MINUTE),
            (START, START + MINUTE),
            (past, past + 150 * MINUTE),
        ]
        with (
            mock.patch(RAW_SNQL, side_effect=discover),
            mock.patch.object(Spans, "filter_project", return_value=False),
        ):
            runs = [
                collect(self.organization, [self.project], start, end, "1m")
                for start, end in windows
            ]

        assert [{row.key.env for row in rows} for rows in runs] == [
            {"past"},
            {"current"},
            {"past"},
        ]

    def test_cached_request_inventory_counts_traffic_since_it_was_built(self) -> None:
        def discover(
            *, params: Any, query_string: str, selected_columns: list[str], **kwargs: object
        ) -> dict[str, list[dict[str, Any]]]:
            if query_string != REQUEST_QUERY or selected_columns != ["environment", "count()"]:
                return {"data": []}
            if params.end - params.start >= timedelta(days=1):
                return {
                    "data": [
                        {"environment": "prod", "count()": 5000},
                        {"environment": "stage", "count()": 50},
                    ]
                }
            # A new environment serving 20 requests a minute.
            minutes = (params.end - params.start) // MINUTE
            return {"data": [{"environment": "preview", "count()": 20 * minutes}]}

        windows = [(START, START + MINUTE), (START + 5 * MINUTE, START + 6 * MINUTE)]
        # Older than the cache allows: rebuilt from a fresh lookback.
        windows.append((START + 30 * MINUTE, START + 31 * MINUTE))
        with (
            mock.patch.object(measurements, "MAX_ENVIRONMENTS", 2),
            mock.patch(RAW_SNQL, return_value={"data": []}),
            mock.patch.object(Spans, "filter_project", return_value=True),
            mock.patch.object(Spans, "run_table_query", side_effect=discover) as table,
            mock.patch.object(snuba_rpc, "timeseries_rpc", return_value=[TimeSeriesResponse()]),
        ):
            runs = [
                collect(self.organization, [self.project], start, end, "1m")
                for start, end in windows
            ]

        # The cache hit counts preview's 5 minutes since the build, as a fresh scan
        # would, not just the current minute.
        assert [
            {row.key.env for row in rows if row.key.signal == Signal.ERRORS} for rows in runs
        ] == [
            {"prod", "stage"},
            {"prod", "preview"},
            {"prod", "stage"},
        ]
        request_windows = [
            (call.kwargs["params"].start, call.kwargs["params"].end)
            for call in table.call_args_list
            if call.kwargs["query_string"] == REQUEST_QUERY
            and len(call.kwargs["selected_columns"]) == 2
        ]
        assert request_windows == [
            (START - timedelta(days=1), START + MINUTE),
            (START + MINUTE, START + 6 * MINUTE),
            (START + 30 * MINUTE - timedelta(days=1), START + 31 * MINUTE),
        ]

    @with_feature("projects:anomaly-detector-ai-signals")
    def test_ai_environments_are_scanned_once_per_cache_period(self) -> None:
        with (
            mock.patch(RAW_SNQL, return_value={"data": []}),
            mock.patch.object(Spans, "filter_project", return_value=True),
            mock.patch.object(Spans, "run_table_query", return_value={"data": []}) as table,
        ):
            for minutes in (0, 1, 30):
                start = START + minutes * MINUTE
                collect(self.organization, [self.project], start, start + MINUTE, "1m")

        scans = [
            call.kwargs["params"].end
            for call in table.call_args_list
            if call.kwargs["query_string"] == measurements.AI_CALLS.query
            and call.kwargs["params"].end - call.kwargs["params"].start > timedelta(days=1)
        ]
        assert scans == [START + MINUTE, START + 31 * MINUTE]

    def test_bypassed_environment_cache_is_neither_read_nor_written(self) -> None:
        lookback = START - timedelta(days=1)
        keys = {
            dataset: (
                f"anomaly-detection:{{{self.organization.id}}}:environments:v2:"
                f"{self.project.id}:{dataset}:60"
            )
            for dataset in ("errors", "spans")
        }
        # Inventories a live run cached just before START, naming an environment that
        # only they know about.
        cached = {
            "errors": msgspec.msgpack.encode(ErrorInventory(START, ["stale"])),
            "spans": msgspec.msgpack.encode(RequestInventory(START, {"stale": 1e6})),
        }
        for dataset, blob in cached.items():
            client().set(keys[dataset], blob, ex=600)

        def discover(
            *, params: Any, query_string: str, selected_columns: list[str], **kwargs: object
        ) -> dict[str, list[dict[str, Any]]]:
            if query_string != REQUEST_QUERY or selected_columns != ["environment", "count()"]:
                return {"data": []}
            return {"data": [{"environment": "prod", "count()": 50}]}

        with (
            mock.patch(RAW_SNQL, return_value={"data": []}) as raw,
            mock.patch.object(Spans, "filter_project", return_value=True),
            mock.patch.object(Spans, "run_table_query", side_effect=discover) as table,
            mock.patch.object(snuba_rpc, "timeseries_rpc", return_value=[TimeSeriesResponse()]),
        ):
            with bypass_environment_cache():
                bypassed = collect(self.organization, [self.project], START, START + MINUTE, "1m")
            cached_run = collect(self.organization, [self.project], START, START + MINUTE, "1m")

        def error_envs(rows: list[SeriesRow[Minute]]) -> set[str]:
            return {row.key.env for row in rows if row.key.signal == Signal.ERRORS}

        assert error_envs(bypassed) == {"prod"}
        # The same window with the cache picks up the cached environment.
        assert "stale" in error_envs(cached_run)
        # The bypassed run scanned both lookbacks itself and left the cache untouched.
        request_starts = [
            call.kwargs["params"].start
            for call in table.call_args_list
            if call.kwargs["query_string"] == REQUEST_QUERY
            and len(call.kwargs["selected_columns"]) == 2
        ]
        assert request_starts[0] == lookback
        error_starts = [call.args[0].query.where[1].rhs for call in raw.call_args_list]
        assert lookback in error_starts
        for dataset, blob in cached.items():
            assert client().get(keys[dataset]) == blob


class TestTraceLookup(TestCase):
    def test_trace_footprint_joins_parent_only_in_same_trace(self) -> None:
        project = self.project.id
        key = SeriesKey(project, "prod", Signal.ENDPOINTS, Metric.P95_DURATION, "GET /x")
        episode = Episode(key, ChangeType.SLOWDOWN, START, 100, 10, 0.9)
        trace1, trace2 = "a" * 32, "b" * 32
        scope = {"project.id": self.project.id, "environment": "prod"}
        observation_end = START + MINUTE
        with (
            mock.patch.object(Spans, "filter_project", return_value=True),
            mock.patch.object(
                Spans,
                "run_bulk_table_queries",
                _bulk(
                    {"sample": [{"trace": trace1}, {"trace": trace2}]},
                    {
                        "slice-requests": [
                            {
                                **scope,
                                "count_unique(trace)": 1,
                                "count_sample()": 3,
                                "p95(span.duration)": 100,
                            }
                        ],
                        "calls": [
                            {
                                **scope,
                                "trace": trace1,
                                "span_id": "parent",
                                "span.domain": "backend",
                            }
                        ],
                        "transactions": [
                            {**scope, "trace": trace1, "span_id": "child", "parent_span": "parent"},
                            {**scope, "trace": trace2, "span_id": "child", "parent_span": "parent"},
                        ],
                    },
                ),
            ) as bulk,
        ):
            lookup = trace_lookup.TraceLookup(self.organization, [self.project])
            footprint = lookup.footprint(episode, START, observation_end)
            assert isinstance(footprint, TraceFootprint)
            assert lookup.footprint(episode, START, observation_end) is footprint
        (sample,), footprint_queries = (call.args[0] for call in bulk.call_args_list)
        queries = [sample, *footprint_queries]
        assert all(
            (query.resolver.params.start, query.resolver.params.end)
            == (START - MINUTE, observation_end)
            for query in queries
        )
        service = Service(project, "prod")
        assert footprint.slices[ServiceSlice(service, None, "")].trace_share == 0.5
        assert footprint.edges == {CallEdge(service, "backend", service): 1}
        # One sample, then the slices and both sides of the call join in one batch.
        assert len(footprint_queries) == 6
        assert sample.resolver.config.filters == (
            ("environment", ("prod",)),
            ("transaction", ("GET /x",)),
        )
        assert all(
            query.resolver.config.filters == (("trace", (trace1, trace2)),)
            for query in footprint_queries
        )

    def test_late_new_issue_samples_near_detection_with_typed_issue_ids(self) -> None:
        detected = START + 35 * MINUTE
        trace = "a" * 32
        episode = Episode(
            SeriesKey(self.project.id, "prod", Signal.NEW_ISSUE, Metric.COUNT_UNIQUE_USER, "11"),
            ChangeType.NEW_FAILURE_MODE,
            START,
            10,
            10,
            0.9,
            detected_at=detected,
            issue_ids=(11, 12),
        )
        with (
            mock.patch.object(Spans, "filter_project", return_value=True),
            mock.patch.object(
                trace_lookup, "run_errors", return_value=[{"contexts[trace.trace_id]": trace}]
            ) as errors,
            mock.patch.object(Spans, "run_bulk_table_queries", _bulk()) as spans,
        ):
            lookup = trace_lookup.TraceLookup(self.organization, [self.project])
            assert lookup.footprint(episode, detected, detected + MINUTE) is None

        errors.assert_called_once()
        snql = errors.call_args.args[1]
        first, last, *_ = snql.where[1:]
        assert first.rhs == detected - 15 * MINUTE
        assert last.rhs == detected
        assert last.op == Op.LT
        assert snql.where[-1].lhs == Column("group_id")
        assert snql.where[-1].rhs == [11, 12]
        (queries,) = spans.call_args.args
        assert len(queries) == 6
        assert all(query.resolver.params.end == detected for query in queries)
        assert all(query.resolver.config.filters == (("trace", (trace,)),) for query in queries)

    def test_untraced_error_does_not_sample_matching_transaction_names(self) -> None:
        episode = Episode(
            SeriesKey(self.project.id, "prod", Signal.ERRORS, Metric.COUNT),
            ChangeType.SPIKE,
            START,
            10,
            1,
            0.9,
        )
        with (
            mock.patch.object(Spans, "filter_project", return_value=True),
            mock.patch.object(trace_lookup, "run_errors", return_value=[{}]) as errors,
            mock.patch.object(Spans, "run_bulk_table_queries") as spans,
        ):
            lookup = trace_lookup.TraceLookup(self.organization, [self.project])
            assert lookup.footprint(episode, START, START + MINUTE) is None
        errors.assert_called_once()
        _, snql, referrer = errors.call_args.args
        assert Condition(Column("contexts[trace.trace_id]"), Op.IS_NOT_NULL) in snql.where
        assert referrer == Referrer.ANOMALY_DETECTION_ENRICH
        spans.assert_not_called()

    def test_rescored_episode_reuses_its_lookup(self) -> None:
        episode = Episode(
            SeriesKey(self.project.id, "prod", Signal.REQUESTS, Metric.COUNT),
            ChangeType.SPIKE,
            START,
            10,
            1,
            0.9,
        )
        rescored = episode.replace(confidence=0.5, actual=20)
        observation_end = START + 10 * MINUTE

        key = trace_lookup.footprint_key(episode, START, observation_end)
        assert key is not None
        assert trace_lookup.footprint_key(rescored, START, observation_end) == key
        # A later detection samples a longer window, so it is another lookup.
        assert trace_lookup.footprint_key(episode, START + 6 * MINUTE, observation_end) != key
        assert trace_lookup.footprint_key(episode, START, START - MINUTE) is None
        # Lookups TraceLookup never runs have no key.
        dropped = episode.replace(change_type=ChangeType.DROP)
        assert trace_lookup.footprint_key(dropped, START, observation_end) is None
        issue = Episode(
            SeriesKey(self.project.id, "prod", Signal.NEW_ISSUE, Metric.COUNT_UNIQUE_USER),
            ChangeType.SPIKE,
            START,
            10,
            1,
            0.9,
            detected_at=START + MINUTE,
        )
        assert trace_lookup.footprint_key(issue, START + MINUTE, observation_end) is None
        assert trace_lookup.footprint_key(
            issue.replace(issue_ids=(1,)), START + MINUTE, observation_end
        )
        with (
            mock.patch.object(Spans, "filter_project", return_value=True),
            mock.patch.object(Spans, "run_bulk_table_queries", _bulk()) as spans,
        ):
            lookup = trace_lookup.TraceLookup(self.organization, [self.project])
            assert lookup.footprint(episode, START, observation_end) is None
            assert lookup.footprint(rescored, START, observation_end) is None
        spans.assert_called_once()

    def test_exhausted_footprint_budget_does_not_cache_misses(self) -> None:
        episode = Episode(
            SeriesKey(self.project.id, "prod", Signal.REQUESTS, Metric.COUNT),
            ChangeType.SPIKE,
            START,
            10,
            1,
            0.9,
        )
        with (
            mock.patch.object(Spans, "filter_project", return_value=True),
            mock.patch.object(Spans, "run_bulk_table_queries", _bulk()) as spans,
            mock.patch.object(trace_lookup, "_MAX_LOOKUPS", 1),
        ):
            lookup = trace_lookup.TraceLookup(self.organization, [self.project])
            assert lookup.footprint(episode, START, START + MINUTE) is None
            assert lookup.footprint(episode, START, START + 2 * MINUTE) is FOOTPRINT_DEFERRED
            assert lookup.footprint(episode, START, START + MINUTE) is None
        spans.assert_called_once()


def test_failure_thresholds_scale_with_each_days_median_users() -> None:
    day = START + timedelta(days=1)
    prod, stage = Service(10, "prod"), Service(10, "stage")
    thresholds = new_failures.new_failure_thresholds(
        DailyShapes(
            day, frozenset({10}), {}, {START: {prod: 300.0}, day: {prod: 400.0, stage: 5.0}}
        )
    )
    # 5% of the day's median hourly users, at least 10.
    assert thresholds.at(prod, day - MINUTE) == 15.0
    assert thresholds.at(prod, day) == 20.0
    assert thresholds.at(stage, day + timedelta(hours=5)) == 10.0
    assert thresholds.at(Service(10, "unobserved"), day) == 10.0
    # Neither covered day: no audience to scale by.
    assert thresholds.at(prod, day + timedelta(days=1)) == 10.0
