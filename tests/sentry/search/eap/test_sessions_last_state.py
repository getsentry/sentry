"""Grouped sessions queries read Snuba's last-state item type (16): one request, every session
once, no cap. Snuba is mocked: these check the requests Sentry builds, never ClickHouse."""

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import patch

import pytest
from sentry_protos.snuba.v1.endpoint_time_series_pb2 import TimeSeriesResponse
from sentry_protos.snuba.v1.request_common_pb2 import (
    JoinAggregationComparisonFilter,
    TraceItemFilterWithType,
    TraceItemType,
)
from sentry_protos.snuba.v1.trace_item_attribute_pb2 import ExtrapolationMode, Function
from sentry_protos.snuba.v1.trace_item_filter_pb2 import TraceItemFilter

from sentry.search.eap.sessions import grouping
from sentry.search.eap.sessions.state import (
    FALLBACK_OPTION,
    TRACE_ITEM_TYPE_USER_SESSION_STATE,
    active_window,
    combine_joined,
    joined_columns,
    joined_condition,
)
from sentry.search.eap.types import AdditionalQueries, SearchResolverConfig
from sentry.search.events.types import SnubaParams
from sentry.snuba import rpc_dataset_common
from sentry.snuba.sessions_rpc import (
    SessionAdditionalQueries,
    Sessions,
    UnjoinableHaving,
    UserJoin,
    _NeedsRows,
    _split_query,
    join_aggregation_filter,
)
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.options import override_options

HEALTH = ["count_unique(session.id)", "count_unique(user.id)", "healthy_rate()"]


def _filter_has(item_filter: TraceItemFilter | None, name: str) -> bool:
    return item_filter is not None and name in str(item_filter)


class LastStateTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.params = SnubaParams(
            start=datetime.now(UTC) - timedelta(days=7),
            end=datetime.now(UTC),
            organization=self.organization,
            projects=[self.project],
        )
        self.config = SearchResolverConfig()
        self.calls: list[rpc_dataset_common.TableQuery] = []
        self.answers: list[list[dict[str, Any]]] = []

    def fake(self, query: rpc_dataset_common.TableQuery, debug: Any = False) -> dict[str, Any]:
        self.calls.append(query)
        data = self.answers.pop(0) if self.answers else []
        return {"data": data, "meta": {"fields": {}}, "confidence": [{} for _ in data]}

    def table(self, columns: list[str], **kwargs: Any) -> Any:
        with patch.object(Sessions, "_run_table_query", side_effect=self.fake):
            return Sessions.run_table_query(
                params=self.params,
                query_string=kwargs.pop("query", ""),
                selected_columns=columns,
                orderby=kwargs.pop("orderby", ["-count_unique(session.id)"]),
                offset=kwargs.pop("offset", 0),
                limit=kwargs.pop("limit", 10),
                referrer="test",
                config=self.config,
                **kwargs,
            )

    def request(self, call: rpc_dataset_common.TableQuery) -> Any:
        return Sessions.get_table_rpc_request(call).rpc_request

    def test_grouped_query_is_one_request_on_the_last_state(self) -> None:
        self.answers = [[{"release": "1.0", "count_unique(session.id)": 3.0}]]
        response = self.table(["release", *HEALTH], query="os.name:Linux")
        assert len(self.calls) == 1
        call = self.calls[0]
        assert call.selected_columns == ["release", *HEALTH]
        assert call.limit == 10
        request = self.request(call)
        assert request.meta.trace_item_type == TRACE_ITEM_TYPE_USER_SESSION_STATE
        # Every row is a session update: no row filter, and never a sampled tier.
        assert not _filter_has(request.filter, "classifier.name")
        assert call.sampling_mode == "HIGHEST_ACCURACY"
        assert response["data"][0]["release"] == "1.0"

    def test_no_cap_on_sessions(self) -> None:
        # The fallback's cap is never reached: no per-session pages are read.
        self.answers = [[{"release": "1.0", "count_unique(session.id)": 5_000_000.0}]]
        with patch.object(grouping, "read_sessions") as two_step:
            response = self.table(["release", "count_unique(session.id)"])
        two_step.assert_not_called()
        assert response["data"][0]["count_unique(session.id)"] == 5_000_000.0

    def test_ungrouped_and_row_level_queries_stay_on_the_rows(self) -> None:
        for columns in (
            ["count_unique(session.id)"],
            ["session.id", "max(session.timestamp)"],
            ["release", "count()"],
            ["release", "last(session.status,session.sequence)"],
        ):
            self.calls.clear()
            self.table(columns, orderby=None)
            request = self.request(self.calls[0])
            assert request.meta.trace_item_type == TraceItemType.TRACE_ITEM_TYPE_USER_SESSION, (
                columns
            )
            assert _filter_has(request.filter, "session.status")

    def test_fallback_option_reads_the_rows_in_two_steps(self) -> None:
        with override_options({FALLBACK_OPTION: True}):
            self.table(["release", *HEALTH])
        request = self.request(self.calls[0])
        assert request.meta.trace_item_type == TraceItemType.TRACE_ITEM_TYPE_USER_SESSION
        assert "session.id" in self.calls[0].selected_columns

    def test_verdict_terms_join_the_sessions_rows(self) -> None:
        self.table(["release", *HEALTH], query="classifier.user_frustrated:true release:1.0")
        call = self.calls[0]
        assert call.query_string == ""
        assert isinstance(call.additional_queries, SessionAdditionalQueries)
        assert call.additional_queries.session == ["classifier.user_frustrated:true release:1.0"]
        request = self.request(call)
        assert request.meta.trace_item_type == TRACE_ITEM_TYPE_USER_SESSION_STATE
        [join] = request.trace_filters
        assert join.item_type == TraceItemType.TRACE_ITEM_TYPE_USER_SESSION
        assert _filter_has(join.filter, "classifier.user_frustrated")

    def test_classifier_rate_is_two_joined_counts(self) -> None:
        self.answers = [
            [
                {"release": "1.0", "count_unique(session.id)": 10.0},
                {"release": "2.0", "count_unique(session.id)": 4.0},
            ],
            [{"release": "1.0", "count_unique(session.id)": 2.0}],
            [
                {"release": "1.0", "count_unique(session.id)": 5.0},
                {"release": "2.0", "count_unique(session.id)": 4.0},
            ],
        ]
        response = self.table(
            ["release", "count_unique(session.id)", "classifier_rate(user_frustrated)"]
        )
        assert len(self.calls) == 3
        matched, looked_at = (call.additional_queries for call in self.calls[1:])
        assert isinstance(matched, SessionAdditionalQueries)
        assert matched.session == ["classifier.user_frustrated:true"]
        assert isinstance(looked_at, SessionAdditionalQueries)
        assert looked_at.session == ["has:classifier.user_frustrated"]
        rates = {
            row["release"]: row["classifier_rate(user_frustrated)"] for row in response["data"]
        }
        assert rates == {"1.0": 0.4, "2.0": 0.0}

    def test_cross_item_queries_keep_their_own_filters(self) -> None:
        additional = SessionAdditionalQueries(
            occurrences=["error.type:TypeError"], session=["has:classifier.name"]
        )
        filters = Sessions.get_cross_trace_queries(additional, self.config, self.params)
        assert [f.item_type for f in filters] == [
            TraceItemType.TRACE_ITEM_TYPE_OCCURRENCE,
            TraceItemType.TRACE_ITEM_TYPE_USER_SESSION,
        ]

    def test_cross_item_queries_name_their_join_key(self) -> None:
        # Never Snuba's default: errors join the user, the session's own rows the session.
        additional = SessionAdditionalQueries(
            occurrences=["error.type:TypeError"], session=["has:classifier.name"]
        )
        filters = Sessions.get_cross_trace_queries(additional, self.config, self.params)
        assert [f.join_key for f in filters] == [
            TraceItemFilterWithType.JOIN_KEY_USER,
            TraceItemFilterWithType.JOIN_KEY_SESSION,
        ]
        assert not any(f.HasField("aggregation_filter") for f in filters)

    def test_user_join_carries_the_per_user_condition(self) -> None:
        join = UserJoin("sessions", "release:1.0", "count_unique(session.id):>5", 100.0, 200.0)
        additional = SessionAdditionalQueries(users=[join])
        (joined,) = Sessions.get_cross_trace_queries(additional, self.config, self.params)
        # Each session once, as per-user counts read them: the last state.
        assert joined.item_type == TRACE_ITEM_TYPE_USER_SESSION_STATE
        assert joined.join_key == TraceItemFilterWithType.JOIN_KEY_USER
        text = str(joined.filter)
        assert "release" in text and "user.id" in text
        # Its own window, whatever the request's range.
        assert "sentry.timestamp" in text and "100" in text and "200" in text
        comparison = joined.aggregation_filter.comparison_filter
        assert comparison.op == JoinAggregationComparisonFilter.OP_GREATER_THAN
        assert comparison.val == 5
        # One row per session on the last state: a count of rows, never extrapolated.
        assert comparison.aggregation.aggregate == Function.FUNCTION_COUNT
        assert comparison.aggregation.key.name == "sentry.session_id"
        assert (
            comparison.aggregation.extrapolation_mode == ExtrapolationMode.EXTRAPOLATION_MODE_NONE
        )

    def test_user_join_on_errors(self) -> None:
        join = UserJoin("occurrences", "level:fatal", "count():>=2")
        (joined,) = Sessions.get_cross_trace_queries(
            SessionAdditionalQueries(users=[join]), self.config, self.params
        )
        assert joined.item_type == TraceItemType.TRACE_ITEM_TYPE_OCCURRENCE
        assert joined.join_key == TraceItemFilterWithType.JOIN_KEY_USER
        # Error events only: no session-row filter on them.
        assert "level" in str(joined.filter)
        assert "session.status" not in str(joined.filter)
        comparison = joined.aggregation_filter.comparison_filter
        assert comparison.op == JoinAggregationComparisonFilter.OP_GREATER_THAN_OR_EQUALS
        assert comparison.aggregation.aggregate == Function.FUNCTION_COUNT

    def test_user_join_without_a_condition_is_any_match(self) -> None:
        (joined,) = Sessions.get_cross_trace_queries(
            SessionAdditionalQueries(users=[UserJoin("sessions", "", "", 1.0, 2.0)]),
            self.config,
            self.params,
        )
        assert not joined.HasField("aggregation_filter")

    def test_join_aggregation_filter_keeps_the_tree(self) -> None:
        resolver = Sessions.last_state_resolver(self.params, self.config)
        _, having, _ = resolver.resolve_query(
            "count_unique(session.id):>5 count_unique(session.id):<9"
        )
        joined = join_aggregation_filter(having)
        assert [c.comparison_filter.val for c in joined.and_filter.filters] == [5, 9]
        _, conditional, _ = resolver.resolve_query(
            "count_unique_if(`session.status:crashed`,session.id):>0"
        )
        with pytest.raises(UnjoinableHaving):
            join_aggregation_filter(conditional)

    def test_unknown_user_join_dataset(self) -> None:
        with pytest.raises(ValueError):
            Sessions.get_cross_trace_queries(
                SessionAdditionalQueries(users=[UserJoin("spans")]), self.config, self.params
            )

    def test_split_query(self) -> None:
        assert _split_query("release:1.0", "") == ("release:1.0", "")
        # Verdict terms go to the join as written: `has:` survives.
        assert _split_query("has:classifier.name release:1.0", "") == (
            "",
            "has:classifier.name release:1.0",
        )
        with pytest.raises(_NeedsRows):
            _split_query("classifier.x:true count_unique(session.id):>5", "")

    def test_verdicts_with_an_aggregate_filter_keep_the_rows(self) -> None:
        with override_options({FALLBACK_OPTION: False}):
            self.table(
                ["release", *HEALTH],
                query="classifier.x:true count_unique(session.id):>5",
            )
        request = self.request(self.calls[0])
        assert request.meta.trace_item_type == TraceItemType.TRACE_ITEM_TYPE_USER_SESSION

    def test_joined_columns(self) -> None:
        assert joined_columns("healthy_rate()") is None
        assert joined_columns("marker_rate(`session.status:crashed`)") is None
        assert joined_columns("marker_rate(`classifier.x:true`)") == (
            "count_unique_if(`classifier.x:true`,session.id)",
        )
        assert joined_condition("count_unique_if(`classifier.x:true`,user.id)") == (
            "classifier.x:true",
            "user.id",
        )
        row = {
            "count_unique(session.id)": 8.0,
            "count_unique_if(`classifier.x:true`,session.id)": 2.0,
        }
        assert (
            combine_joined(
                "marker_rate(`classifier.x:true`)",
                ("count_unique_if(`classifier.x:true`,session.id)",),
                row,
            )
            == 0.25
        )

    def test_active_window(self) -> None:
        start = datetime(2026, 12, 1, tzinfo=UTC)
        read_from, condition = active_window(start)
        assert read_from == start - timedelta(days=1)
        assert condition == f"session.last_seen:>={start.timestamp():.0f}"


class LastStateTopEventsTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.params = SnubaParams(
            start=datetime.now(UTC) - timedelta(days=1),
            end=datetime.now(UTC),
            granularity_secs=3600,
            organization=self.organization,
            projects=[self.project],
        )

    def test_one_timeseries_request_on_the_last_state(self) -> None:
        top = {"data": [{"os.name": "Linux", "count_unique(session.id)": 3.0}], "meta": {}}
        with (
            patch.object(Sessions, "run_last_state_table_query", return_value=top) as table,
            patch(
                "sentry.utils.snuba_rpc.timeseries_rpc",
                return_value=[TimeSeriesResponse(), TimeSeriesResponse()],
            ) as rpc,
        ):
            Sessions.run_top_events_timeseries_query(
                params=self.params,
                query_string="release:1.0",
                y_axes=["healthy_rate()"],
                raw_groupby=["os.name"],
                orderby=["-count_unique(session.id)"],
                limit=5,
                include_other=True,
                referrer="test",
                config=SearchResolverConfig(),
                sampling_mode=None,
            )
        # The rate is plotted and the groups ranked by sessions: both are read.
        assert table.call_args.kwargs["selected_columns"] == [
            "os.name",
            "healthy_rate()",
            "count_unique(session.id)",
        ]
        [requests] = rpc.call_args.args
        assert len(requests) == 2
        for request in requests:
            assert request.meta.trace_item_type == TRACE_ITEM_TYPE_USER_SESSION_STATE
            assert not _filter_has(request.filter, "classifier.name")
        assert [k.name for k in requests[0].group_by] == ["os.name"]
        assert not requests[1].group_by

    def test_additional_queries_merge(self) -> None:
        from sentry.snuba.sessions_rpc import _with_session_join

        merged = _with_session_join(AdditionalQueries(span=["a"]), "classifier.x:true")
        assert isinstance(merged, SessionAdditionalQueries)
        assert merged.span == ["a"]
        assert merged.session == ["classifier.x:true"]

    def test_additional_queries_merge_keeps_user_joins(self) -> None:
        from sentry.snuba.sessions_rpc import _with_session_join

        join = UserJoin("sessions", "", "count_unique(session.id):>1")
        merged = _with_session_join(SessionAdditionalQueries(users=[join]), "classifier.x:true")
        assert isinstance(merged, SessionAdditionalQueries)
        assert merged.users == [join]
        assert merged.session == ["classifier.x:true"]


def test_rate_over_an_empty_bucket_is_no_value() -> None:
    """EAP divides an empty bucket to 0; a quiet hour is no value, not 0% healthy."""
    from google.protobuf.timestamp_pb2 import Timestamp
    from sentry_protos.snuba.v1.endpoint_time_series_pb2 import DataPoint, TimeSeries

    buckets = [Timestamp(seconds=3600 * i) for i in range(2)]
    rate = TimeSeries(
        label="healthy_rate()",
        buckets=buckets,
        data_points=[
            DataPoint(data=0.5, data_present=True, sample_count=10),
            DataPoint(data=0.0, data_present=True, sample_count=0),
        ],
    )
    count = TimeSeries(
        label="count_unique(session.id)",
        buckets=buckets,
        data_points=[
            DataPoint(data=10, data_present=True, sample_count=10),
            DataPoint(data=0, data_present=True, sample_count=0),
        ],
    )
    result = Sessions.process_timeseries_list(
        [rate, count], SearchResolverConfig(zerofill_timeseries=True)
    )
    assert [row["healthy_rate()"] for row in result.timeseries] == [0.5, None]
    assert [row["count_unique(session.id)"] for row in result.timeseries] == [10, 0]
