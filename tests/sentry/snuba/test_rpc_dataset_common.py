from datetime import datetime, timedelta, timezone
from typing import Any
from unittest import mock
from unittest.mock import MagicMock

import pytest
from google.protobuf.timestamp_pb2 import Timestamp
from sentry_conventions.attributes import ATTRIBUTE
from sentry_protos.snuba.v1.downsampled_storage_pb2 import DownsampledStorageConfig
from sentry_protos.snuba.v1.endpoint_time_series_pb2 import (
    DataPoint,
    TimeSeries,
    TimeSeriesResponse,
)
from sentry_protos.snuba.v1.endpoint_trace_item_table_pb2 import (
    TraceItemColumnValues,
    TraceItemTableRequest,
    TraceItemTableResponse,
)
from sentry_protos.snuba.v1.request_common_pb2 import PageToken
from sentry_protos.snuba.v1.trace_item_attribute_pb2 import AttributeKey, AttributeValue
from sentry_protos.snuba.v1.trace_item_filter_pb2 import (
    AndFilter,
    ComparisonFilter,
    OrFilter,
    TraceItemFilter,
)

from sentry.api.helpers.timeseries_transformations import SmaSmoothTransformation
from sentry.exceptions import InvalidSearchQuery
from sentry.search.eap.columns import ResolvedAttribute
from sentry.search.eap.ourlogs.definitions import OURLOG_DEFINITIONS
from sentry.search.eap.resolver import SearchResolver
from sentry.search.eap.types import SearchResolverConfig, SupportedTraceItemType
from sentry.search.events.types import SAMPLING_MODES, SnubaParams
from sentry.snuba.occurrences_rpc import Occurrences
from sentry.snuba.ourlogs import OurLogs
from sentry.snuba.rpc_dataset_common import (
    LimitBy,
    RPCBase,
    TableQuery,
    TableRequest,
    record_table_result_size,
)
from sentry.snuba.spans_rpc import Spans
from sentry.testutils.cases import TestCase
from sentry.testutils.factories import Factories
from sentry.testutils.helpers.datetime import before_now, freeze_time
from sentry.testutils.pytest.fixtures import django_db_all


def test_timeseries_smooths_requested_interval() -> None:
    start = datetime(2024, 1, 1, tzinfo=timezone.utc)
    timestamps = [int(start.timestamp()), int(start.timestamp()) + 60]
    response = TimeSeriesResponse(
        result_timeseries=[
            TimeSeries(
                label="avg(span.duration)",
                buckets=[Timestamp(seconds=timestamp) for timestamp in timestamps],
                data_points=[
                    DataPoint(data=30, data_present=True),
                    DataPoint(data=130, data_present=True),
                ],
            )
        ]
    )
    with mock.patch("sentry.utils.snuba_rpc.timeseries_rpc", return_value=[response]) as rpc:
        result = Spans.run_timeseries_query(
            params=SnubaParams(
                start=start,
                end=start + timedelta(minutes=2),
                granularity_secs=60,
                organization=mock.Mock(id=1),
            ),
            query_string="",
            y_axes=["avg(span.duration)"],
            referrer="test",
            config=SearchResolverConfig(),
            sampling_mode=None,
            transformations={0: [SmaSmoothTransformation(mode="sma", window_size=2)]},
        )

    assert [row["__transformed_y_axis_0"] for row in result.data["data"]] == [30, 80]
    assert [
        request.granularity_secs for call in rpc.call_args_list for request in call.args[0]
    ] == [60]


@pytest.mark.parametrize("routing_hint", ["", "opaque+/=="])
@pytest.mark.parametrize("values", [[], ["span-id"]])
def test_process_table_response_routing_hint(routing_hint: str, values: list[str]) -> None:
    response = TraceItemTableResponse(
        routing_hint=routing_hint,
        column_values=[
            TraceItemColumnValues(
                attribute_name="id", results=[AttributeValue(val_str=value) for value in values]
            )
        ],
    )
    request = TableRequest(
        rpc_request=TraceItemTableRequest(),
        columns=[
            ResolvedAttribute(
                public_alias="id", internal_name="sentry.item_id", search_type="string"
            )
        ],
    )

    result = RPCBase.process_table_response(response, request)

    assert result["data"] == [{"id": value} for value in values]
    assert result["meta"].get("routing_hint", "") == routing_hint
    assert ("routing_hint" in result["meta"]) == bool(routing_hint)
    assert result["meta"]["fields"] == {"id": "string"}


def _make_column_value(string_values: list[str]) -> MagicMock:
    column_value = MagicMock()
    results = []
    for val in string_values:
        av = AttributeValue()
        av.val_str = val
        results.append(av)
    column_value.results = results
    return column_value


def _identity_column() -> MagicMock:
    resolved_column = MagicMock()
    resolved_column.process_column = lambda v: v
    return resolved_column


def test_record_table_result_size_handles_protobuf_values() -> None:
    query = MagicMock(offset=0, page_token=None, referrer="api.explore.logs-table")
    result: Any = {
        "data": [{"message": "hello"}],
        "meta": {},
        "confidence": [],
        "page_token": PageToken(end_pagination=True),
    }

    with (
        mock.patch("sentry.snuba.rpc_dataset_common.sentry_sdk") as sdk,
        mock.patch("sentry.snuba.rpc_dataset_common.logger") as logger,
    ):
        record_table_result_size("OurLogs", query, result)

    logger.exception.assert_not_called()
    sdk.set_attribute.assert_called_once_with("query.table.result_bytes", mock.ANY)


def test_refresh_params_rounds_the_window_and_moves_only_the_start() -> None:
    start = datetime(2024, 1, 2, 6, 0, 30, tzinfo=timezone.utc)
    end = datetime(2024, 1, 2, 12, 0, 30, tzinfo=timezone.utc)
    refresh_start = datetime(2024, 1, 2, 11, 55, tzinfo=timezone.utc)
    params = SnubaParams(start=start, end=end, granularity_secs=60)
    resolver = Spans.get_resolver(params, SearchResolverConfig())

    refreshed = Spans.refresh_params(params, resolver, refresh_start)

    rounded_end = datetime(2024, 1, 2, 12, 1, tzinfo=timezone.utc)
    assert params.start_date.timestamp() == datetime(2024, 1, 2, 6, tzinfo=timezone.utc).timestamp()
    assert params.end_date.timestamp() == rounded_end.timestamp()
    assert refreshed.start == refresh_start
    assert refreshed.end == rounded_end


def test_refresh_params_covers_at_least_one_bucket() -> None:
    start = datetime(2024, 1, 2, 6, 0, 30, tzinfo=timezone.utc)
    end = datetime(2024, 1, 2, 12, 0, 30, tzinfo=timezone.utc)
    # A stored series written by a later window already holds the bucket at the rounded end.
    refresh_start = datetime(2024, 1, 2, 12, 1, tzinfo=timezone.utc)
    params = SnubaParams(start=start, end=end, granularity_secs=60)
    resolver = Spans.get_resolver(params, SearchResolverConfig())

    refreshed = Spans.refresh_params(params, resolver, refresh_start)

    assert refreshed.start == datetime(2024, 1, 2, 12, 0, tzinfo=timezone.utc)
    assert refreshed.end == datetime(2024, 1, 2, 12, 1, tzinfo=timezone.utc)


def test_top_event_conditions_match_case_when_ignoring_case() -> None:
    resolver = SearchResolver(
        params=SnubaParams(case_insensitive=True),
        config=SearchResolverConfig(),
        definitions=OURLOG_DEFINITIONS,
    )
    body = AttributeKey(name="sentry.body", type=AttributeKey.Type.TYPE_STRING)

    top, other = RPCBase.build_top_event_conditions(
        resolver,
        {"data": [{"message": "Foo"}], "meta": {"fields": {}}, "confidence": []},
        ["message"],
    )

    assert (top, other) == (
        TraceItemFilter(
            or_filter=OrFilter(
                filters=[
                    TraceItemFilter(
                        and_filter=AndFilter(
                            filters=[
                                TraceItemFilter(
                                    comparison_filter=ComparisonFilter(
                                        key=body,
                                        op=ComparisonFilter.OP_EQUALS,
                                        value=AttributeValue(val_str="Foo"),
                                    )
                                )
                            ]
                        )
                    )
                ]
            )
        ),
        TraceItemFilter(
            and_filter=AndFilter(
                filters=[
                    TraceItemFilter(
                        or_filter=OrFilter(
                            filters=[
                                TraceItemFilter(
                                    comparison_filter=ComparisonFilter(
                                        key=body,
                                        op=ComparisonFilter.OP_NOT_EQUALS,
                                        value=AttributeValue(val_str="Foo"),
                                    )
                                )
                            ]
                        )
                    )
                ]
            )
        ),
    )


def test_top_event_conditions_without_groupby() -> None:
    resolver = SearchResolver(
        params=SnubaParams(),
        config=SearchResolverConfig(),
        definitions=OURLOG_DEFINITIONS,
    )

    # No group-by columns means one aggregate row for the whole query; the
    # conditions must be None rather than empty and/or filters Snuba rejects.
    assert RPCBase.build_top_event_conditions(
        resolver,
        {"data": [{"count()": 2}], "meta": {"fields": {}}, "confidence": []},
        [],
    ) == (None, None)


class TestProcessColumnValuesTruncation(TestCase):
    def test_truncates_long_strings(self) -> None:
        long_str = "x" * 100
        final_data: list[dict[str, object]] = [{}]
        RPCBase.process_column_values(
            _make_column_value([long_str]),
            final_data,
            "attr",
            _identity_column(),
            max_string_length=10,
        )
        assert final_data[0]["attr"] == "x" * 10 + "..."

    def test_no_truncation_without_param(self) -> None:
        long_str = "x" * 100
        final_data: list[dict[str, object]] = [{}]
        RPCBase.process_column_values(
            _make_column_value([long_str]),
            final_data,
            "attr",
            _identity_column(),
        )
        assert final_data[0]["attr"] == long_str

    def test_does_not_truncate_non_string_values(self) -> None:
        av = AttributeValue()
        av.val_int = 42
        column_value = MagicMock()
        column_value.results = [av]
        final_data: list[dict[str, object]] = [{}]
        RPCBase.process_column_values(
            column_value,
            final_data,
            "attr",
            _identity_column(),
            max_string_length=1,
        )
        assert final_data[0]["attr"] == 42

    def test_null_values_are_unchanged(self) -> None:
        av = AttributeValue()
        av.is_null = True
        column_value = MagicMock()
        column_value.results = [av]
        final_data: list[dict[str, object]] = [{}]
        RPCBase.process_column_values(
            column_value,
            final_data,
            "attr",
            _identity_column(),
            max_string_length=1,
        )
        assert final_data[0]["attr"] is None


class TestBulkTableQueries(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.snuba_params = SnubaParams()
        self.config = SearchResolverConfig()
        self.resolver = Spans.get_resolver(self.snuba_params, self.config)

    def test_preserves_each_responses_routing_hint(self) -> None:
        params = SnubaParams(
            start=before_now(days=1),
            end=before_now(minutes=1),
            organization=self.organization,
            projects=[self.project],
        )
        resolver = Spans.get_resolver(params, self.config)
        queries = [
            TableQuery("", ["id"], None, 0, 1, "TestReferrer", None, resolver, name=name)
            for name in ["first", "second"]
        ]
        with mock.patch(
            "sentry.utils.snuba_rpc.table_rpc",
            return_value=[
                TraceItemTableResponse(routing_hint="first-hint"),
                TraceItemTableResponse(routing_hint="second-hint"),
            ],
        ):
            results = Spans.run_bulk_table_queries(queries)

        assert results["first"]["meta"]["routing_hint"] == "first-hint"
        assert results["second"]["meta"]["routing_hint"] == "second-hint"

    def test_missing_name(self) -> None:
        with pytest.raises(ValueError):
            RPCBase.run_bulk_table_queries(
                [
                    TableQuery("test", ["test"], None, 0, 1, "TestReferrer", None, self.resolver),
                    TableQuery(
                        "test",
                        ["test"],
                        None,
                        0,
                        1,
                        "TestReferrer",
                        None,
                        self.resolver,
                        name="test",
                    ),
                ]
            )

    def test_duplicate_name(self) -> None:
        with pytest.raises(ValueError):
            RPCBase.run_bulk_table_queries(
                [
                    TableQuery(
                        "test",
                        ["test"],
                        None,
                        0,
                        1,
                        "TestReferrer",
                        None,
                        self.resolver,
                        name="test",
                    ),
                    TableQuery(
                        "test1",
                        ["test1"],
                        None,
                        0,
                        1,
                        "TestReferrer",
                        None,
                        self.resolver,
                        name="test",
                    ),
                ]
            )


trace_id_test_cases = (
    ["query", "mode"],
    [
        pytest.param("", DownsampledStorageConfig.MODE_NORMAL),
        pytest.param("foo:bar", DownsampledStorageConfig.MODE_NORMAL),
        pytest.param(
            "!trace:00000000000000000000000000000000", DownsampledStorageConfig.MODE_NORMAL
        ),
        pytest.param(
            "trace:00000000000000000000000000000000 foo:bar",
            DownsampledStorageConfig.MODE_HIGHEST_ACCURACY,
        ),
        pytest.param(
            "trace:00000000000000000000000000000000 AND foo:bar",
            DownsampledStorageConfig.MODE_HIGHEST_ACCURACY,
        ),
        pytest.param(
            "trace:00000000000000000000000000000000 AND trace:11111111111111111111111111111111",
            DownsampledStorageConfig.MODE_HIGHEST_ACCURACY,
        ),
        pytest.param(
            "trace:00000000000000000000000000000000 OR foo:bar",
            DownsampledStorageConfig.MODE_NORMAL,
        ),
        pytest.param(
            "trace:00000000000000000000000000000000 OR trace:11111111111111111111111111111111",
            DownsampledStorageConfig.MODE_HIGHEST_ACCURACY,
        ),
        pytest.param(
            "trace:00000000000000000000000000000000", DownsampledStorageConfig.MODE_HIGHEST_ACCURACY
        ),
    ],
)


@pytest.mark.parametrize(
    ["dataset"],
    [
        pytest.param(Spans, id="spans"),
        pytest.param(OurLogs, id="ourlogs"),
        pytest.param(Occurrences, id="occurrences"),
    ],
)
@pytest.mark.parametrize(trace_id_test_cases[0], trace_id_test_cases[1])
@django_db_all
def test_force_sampling_mode_in_table(dataset: type[RPCBase], query: str, mode: int) -> None:
    owner = Factories.create_user()
    organization = Factories.create_organization(owner=owner)

    end = datetime.now(timezone.utc)
    start = end - timedelta(days=1)
    snuba_params = SnubaParams(start=start, end=end, organization=organization)
    config = SearchResolverConfig()
    resolver = dataset.get_resolver(snuba_params, config)

    table_query = TableQuery(query, ["test"], None, 0, 1, "TestReferrer", None, resolver)
    rpc_request = RPCBase.get_table_rpc_request(table_query)

    assert rpc_request.rpc_request.meta.downsampled_storage_config.mode == mode


@django_db_all
def test_table_orderby_rejects_hidden_api_attribute() -> None:
    owner = Factories.create_user()
    organization = Factories.create_organization(owner=owner)
    project = Factories.create_project(organization=organization)
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=1)
    snuba_params = SnubaParams(start=start, end=end, organization=organization, projects=[project])
    config = SearchResolverConfig(api_attribute_visibility_item_type=SupportedTraceItemType.SPANS)
    resolver = Spans.get_resolver(snuba_params, config)
    hidden_attribute = f"tags[{ATTRIBUTE.SENTRY_DSC_TRACE_ID.removeprefix('sentry.')}]"

    table_query = TableQuery(
        "",
        [hidden_attribute],
        [hidden_attribute],
        0,
        1,
        "TestReferrer",
        None,
        resolver,
    )

    with pytest.raises(
        InvalidSearchQuery, match="orderby must also be in the selected columns or groupby"
    ):
        RPCBase.get_table_rpc_request(table_query)


@django_db_all
@pytest.mark.parametrize("orderby", ([""], ["-"], ["", "-count()"]))
def test_table_empty_orderby_is_ignored(orderby: list[str]) -> None:
    """An empty orderby means "no sort", not "sort by the column named ''".

    Dashboard widgets default to an empty orderby, which reaches us as [""] rather than None.
    """
    owner = Factories.create_user()
    organization = Factories.create_organization(owner=owner)
    project = Factories.create_project(organization=organization)
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=1)
    snuba_params = SnubaParams(start=start, end=end, organization=organization, projects=[project])
    resolver = Spans.get_resolver(snuba_params, SearchResolverConfig())

    table_query = TableQuery(
        "", ["span.description", "count()"], orderby, 0, 1, "TestReferrer", None, resolver
    )

    rpc_request = RPCBase.get_table_rpc_request(table_query)

    # Only the non-empty entries survive, so [""] and ["-"] produce no ordering at all.
    assert len(rpc_request.rpc_request.order_by) == len(
        [entry for entry in orderby if entry.lstrip("-").strip()]
    )


@django_db_all
def test_table_orderby_still_rejects_unselected_column() -> None:
    """Dropping empty entries must not make genuinely-invalid orderbys pass."""
    owner = Factories.create_user()
    organization = Factories.create_organization(owner=owner)
    project = Factories.create_project(organization=organization)
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=1)
    snuba_params = SnubaParams(start=start, end=end, organization=organization, projects=[project])
    resolver = Spans.get_resolver(snuba_params, SearchResolverConfig())

    table_query = TableQuery(
        "",
        ["span.description", "count()"],
        ["-sum(span.self_time)"],
        0,
        1,
        "TestReferrer",
        None,
        resolver,
    )

    with pytest.raises(
        InvalidSearchQuery, match="orderby must also be in the selected columns or groupby"
    ):
        RPCBase.get_table_rpc_request(table_query)


def test_table_orderby_rejects_hidden_remapped_virtual_context_sort_attribute() -> None:
    organization = mock.Mock(id=1)
    project = mock.Mock(id=1, slug="project-slug", organization=organization)
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=1)
    snuba_params = SnubaParams(start=start, end=end, organization=organization, projects=[project])
    config = SearchResolverConfig(api_attribute_visibility_item_type=SupportedTraceItemType.SPANS)
    resolver = Spans.get_resolver(snuba_params, config)

    table_query = TableQuery(
        "",
        ["device.class", "count()"],
        ["device.class"],
        0,
        1,
        "TestReferrer",
        None,
        resolver,
    )

    def can_expose(attribute: str, *_args: Any, **_kwargs: Any) -> bool:
        return attribute != "sentry.device.class"

    with (
        mock.patch("sentry.search.eap.utils.can_expose_attribute_to_api", can_expose),
        pytest.raises(
            InvalidSearchQuery, match="orderby must also be in the selected columns or groupby"
        ),
    ):
        RPCBase.get_table_rpc_request(table_query)


@django_db_all
def test_table_limit_by_builds_rpc_request() -> None:
    owner = Factories.create_user()
    organization = Factories.create_organization(owner=owner)
    project = Factories.create_project(organization=organization)
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=1)
    snuba_params = SnubaParams(start=start, end=end, organization=organization, projects=[project])
    resolver = Spans.get_resolver(snuba_params, SearchResolverConfig())

    table_query = TableQuery(
        "",
        ["span.op", "count()"],
        None,
        0,
        50,
        "TestReferrer",
        None,
        resolver,
        limit_by=LimitBy(columns=["span.op"], limit=5),
    )
    rpc_request = RPCBase.get_table_rpc_request(table_query).rpc_request

    assert rpc_request.HasField("limit_by")
    assert rpc_request.limit_by.limit == 5
    expected_key = resolver.resolve_column("span.op")[0].proto_definition
    assert [column.key for column in rpc_request.limit_by.columns] == [expected_key]


@pytest.mark.parametrize(
    ["limit_by", "sampling_mode", "match"],
    [
        pytest.param(
            LimitBy(columns=["span.description"], limit=5),
            None,
            "must be a selected non-aggregate column",
            id="not-selected",
        ),
        pytest.param(
            LimitBy(columns=["count()"], limit=5),
            None,
            "must be a selected non-aggregate column",
            id="aggregate",
        ),
        pytest.param(
            LimitBy(columns=["span.op"], limit=0),
            None,
            "greater than 0",
            id="zero-limit",
        ),
        pytest.param(
            LimitBy(columns=[], limit=5),
            None,
            "at least one column",
            id="no-columns",
        ),
        pytest.param(
            LimitBy(columns=["span.op"], limit=5),
            "HIGHEST_ACCURACY_FLEX_TIME",
            "flextime",
            id="flextime",
        ),
    ],
)
@django_db_all
def test_table_limit_by_rejects_invalid_input(
    limit_by: LimitBy, sampling_mode: SAMPLING_MODES | None, match: str
) -> None:
    owner = Factories.create_user()
    organization = Factories.create_organization(owner=owner)
    project = Factories.create_project(organization=organization)
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=1)
    snuba_params = SnubaParams(start=start, end=end, organization=organization, projects=[project])
    resolver = Spans.get_resolver(snuba_params, SearchResolverConfig())

    table_query = TableQuery(
        "",
        ["span.op", "count()"],
        None,
        0,
        50,
        "TestReferrer",
        sampling_mode,
        resolver,
        limit_by=limit_by,
    )

    with pytest.raises(InvalidSearchQuery, match=match):
        RPCBase.get_table_rpc_request(table_query)


@django_db_all
def test_flextime_orderby_must_be_descending_timestamp() -> None:
    owner = Factories.create_user()
    organization = Factories.create_organization(owner=owner)
    project = Factories.create_project(organization=organization)
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=1)
    snuba_params = SnubaParams(start=start, end=end, organization=organization, projects=[project])
    resolver = Spans.get_resolver(snuba_params, SearchResolverConfig())

    table_query = TableQuery(
        "",
        ["span.op", "timestamp"],
        ["-span.op"],
        0,
        50,
        "TestReferrer",
        "HIGHEST_ACCURACY_FLEX_TIME",
        resolver,
    )

    with pytest.raises(InvalidSearchQuery, match=r"first orderby must be -timestamp"):
        RPCBase.get_table_rpc_request(table_query)


@django_db_all
def test_flextime_orderby_appends_descending_id() -> None:
    owner = Factories.create_user()
    organization = Factories.create_organization(owner=owner)
    project = Factories.create_project(organization=organization)
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=1)
    snuba_params = SnubaParams(start=start, end=end, organization=organization, projects=[project])
    resolver = Spans.get_resolver(snuba_params, SearchResolverConfig())
    selected_columns = ["span.op", "timestamp"]
    orderby = ["-timestamp"]

    table_query = TableQuery(
        "",
        selected_columns,
        orderby,
        0,
        50,
        "TestReferrer",
        "HIGHEST_ACCURACY_FLEX_TIME",
        resolver,
    )

    rpc_request = RPCBase.get_table_rpc_request(table_query).rpc_request

    assert [(column.column.label, column.descending) for column in rpc_request.order_by] == [
        ("timestamp", True),
        ("id", True),
    ]
    assert selected_columns == ["span.op", "timestamp"]
    assert orderby == ["-timestamp"]


@django_db_all
def test_flextime_orderby_moves_id_to_the_end() -> None:
    owner = Factories.create_user()
    organization = Factories.create_organization(owner=owner)
    project = Factories.create_project(organization=organization)
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=1)
    snuba_params = SnubaParams(start=start, end=end, organization=organization, projects=[project])
    resolver = Spans.get_resolver(snuba_params, SearchResolverConfig())
    selected_columns = ["id", "span.op", "timestamp"]
    orderby = ["-timestamp", "id", "-span.op"]

    table_query = TableQuery(
        "",
        selected_columns,
        orderby,
        0,
        50,
        "TestReferrer",
        "HIGHEST_ACCURACY_FLEX_TIME",
        resolver,
    )

    rpc_request = RPCBase.get_table_rpc_request(table_query).rpc_request

    assert [(column.column.label, column.descending) for column in rpc_request.order_by] == [
        ("timestamp", True),
        ("span.op", True),
        ("id", True),
    ]
    assert orderby == ["-timestamp", "id", "-span.op"]


@django_db_all
def test_flextime_orderby_rejects_ascending_tiebreaker() -> None:
    owner = Factories.create_user()
    organization = Factories.create_organization(owner=owner)
    project = Factories.create_project(organization=organization)
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=1)
    snuba_params = SnubaParams(start=start, end=end, organization=organization, projects=[project])
    resolver = Spans.get_resolver(snuba_params, SearchResolverConfig())

    table_query = TableQuery(
        "",
        ["span.op", "timestamp"],
        ["-timestamp", "span.op"],
        0,
        50,
        "TestReferrer",
        "HIGHEST_ACCURACY_FLEX_TIME",
        resolver,
    )

    with pytest.raises(InvalidSearchQuery, match=r"orderby must be descending"):
        RPCBase.get_table_rpc_request(table_query)


@django_db_all
def test_timeseries_groupby_rejects_hidden_api_attribute() -> None:
    owner = Factories.create_user()
    organization = Factories.create_organization(owner=owner)
    project = Factories.create_project(organization=organization)
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=1)
    snuba_params = SnubaParams(
        start=start,
        end=end,
        granularity_secs=60,
        organization=organization,
        projects=[project],
    )
    config = SearchResolverConfig(api_attribute_visibility_item_type=SupportedTraceItemType.SPANS)
    resolver = Spans.get_resolver(snuba_params, config)
    hidden_attribute = f"tags[{ATTRIBUTE.SENTRY_DSC_TRACE_ID.removeprefix('sentry.')}]"

    with pytest.raises(InvalidSearchQuery, match="Could not parse"):
        RPCBase.get_timeseries_query(
            search_resolver=resolver,
            params=snuba_params,
            query_string="",
            y_axes=["count()"],
            groupby=[hidden_attribute],
            referrer="TestReferrer",
            sampling_mode=None,
        )


def test_timeseries_groupby_rejects_hidden_remapped_virtual_context_attribute() -> None:
    organization = mock.Mock(id=1)
    project = mock.Mock(id=1, slug="project-slug", organization=organization)
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=1)
    snuba_params = SnubaParams(
        start=start,
        end=end,
        granularity_secs=60,
        organization=organization,
        projects=[project],
    )
    config = SearchResolverConfig(api_attribute_visibility_item_type=SupportedTraceItemType.SPANS)
    resolver = Spans.get_resolver(snuba_params, config)

    def can_expose(attribute: str, *_args: Any, **_kwargs: Any) -> bool:
        return attribute != "sentry.category"

    with (
        mock.patch("sentry.search.eap.utils.can_expose_attribute_to_api", can_expose),
        pytest.raises(InvalidSearchQuery, match="Could not parse"),
    ):
        RPCBase.get_timeseries_query(
            search_resolver=resolver,
            params=snuba_params,
            query_string="",
            y_axes=["count()"],
            groupby=["span.module"],
            referrer="TestReferrer",
            sampling_mode=None,
        )


@pytest.mark.parametrize(
    ["dataset"],
    [
        pytest.param(Spans, id="spans"),
        pytest.param(OurLogs, id="ourlogs"),
        pytest.param(Occurrences, id="occurrences"),
    ],
)
@pytest.mark.parametrize(trace_id_test_cases[0], trace_id_test_cases[1])
@django_db_all
def test_force_sampling_mode_in_timeseries(dataset: type[RPCBase], query: str, mode: int) -> None:
    owner = Factories.create_user()
    organization = Factories.create_organization(owner=owner)

    end = datetime.now(timezone.utc)
    start = end - timedelta(days=1)
    snuba_params = SnubaParams(start=start, end=end, granularity_secs=60, organization=organization)
    config = SearchResolverConfig()
    resolver = dataset.get_resolver(snuba_params, config)

    rpc_request, _, _, _ = RPCBase.get_timeseries_query(
        search_resolver=resolver,
        params=snuba_params,
        query_string=query,
        y_axes=["avg(tags[foo,number])"],
        groupby=[],
        referrer="TestReferrer",
        sampling_mode=None,
    )

    assert rpc_request.meta.downsampled_storage_config.mode == mode


@django_db_all
@freeze_time()
def test_table_caps_end_at_now_when_end_is_in_the_future() -> None:
    organization = Factories.create_organization(owner=Factories.create_user())
    now = datetime.now(timezone.utc)
    snuba_params = SnubaParams(
        start=now - timedelta(minutes=10),
        end=now + timedelta(minutes=10),
        organization=organization,
    )
    resolver = OurLogs.get_resolver(snuba_params, SearchResolverConfig())
    table_query = TableQuery("", ["message"], None, 0, 1, "TestReferrer", None, resolver)

    rpc_request = RPCBase.get_table_rpc_request(table_query)

    assert rpc_request.rpc_request.meta.end_timestamp.ToDatetime(tzinfo=timezone.utc) == now


@django_db_all
@freeze_time()
def test_table_keeps_end_when_end_is_in_the_past() -> None:
    organization = Factories.create_organization(owner=Factories.create_user())
    end = datetime.now(timezone.utc) - timedelta(minutes=5)
    snuba_params = SnubaParams(
        start=end - timedelta(minutes=10),
        end=end,
        organization=organization,
    )
    resolver = OurLogs.get_resolver(snuba_params, SearchResolverConfig())
    table_query = TableQuery("", ["message"], None, 0, 1, "TestReferrer", None, resolver)

    rpc_request = RPCBase.get_table_rpc_request(table_query)

    assert rpc_request.rpc_request.meta.end_timestamp.ToDatetime(tzinfo=timezone.utc) == end


@django_db_all
@freeze_time(before_now(days=1).replace(minute=5, second=0, microsecond=0))
def test_timeseries_caps_filter_end_at_now_when_end_is_in_the_future() -> None:
    organization = Factories.create_organization(owner=Factories.create_user())
    now = datetime.now(timezone.utc)
    snuba_params = SnubaParams(
        start=now - timedelta(minutes=5),
        end=now + timedelta(minutes=5),
        granularity_secs=3600,
        organization=organization,
    )
    resolver = OurLogs.get_resolver(snuba_params, SearchResolverConfig())

    timeseries_filter, params = RPCBase.update_timestamps(snuba_params, resolver)

    assert timeseries_filter is not None
    assert timeseries_filter.and_filter.filters[1].comparison_filter.value.val_int == int(
        now.timestamp()
    )
    assert params.end == now.replace(minute=0, tzinfo=None) + timedelta(hours=1)
