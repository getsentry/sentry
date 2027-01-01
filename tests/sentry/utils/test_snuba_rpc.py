from datetime import datetime, timedelta
from typing import Any
from unittest import mock

import pytest
from google.protobuf.timestamp_pb2 import Timestamp
from rest_framework.exceptions import NotFound
from sentry_protos.snuba.v1.endpoint_create_subscription_pb2 import (
    CreateSubscriptionRequest,
    CreateSubscriptionResponse,
)
from sentry_protos.snuba.v1.endpoint_delete_trace_items_pb2 import (
    DeleteTraceItemsRequest,
    DeleteTraceItemsResponse,
)
from sentry_protos.snuba.v1.endpoint_get_trace_pb2 import GetTraceRequest, GetTraceResponse
from sentry_protos.snuba.v1.endpoint_get_traces_pb2 import GetTracesRequest, GetTracesResponse
from sentry_protos.snuba.v1.endpoint_time_series_pb2 import TimeSeriesRequest, TimeSeriesResponse
from sentry_protos.snuba.v1.endpoint_trace_item_attributes_pb2 import (
    TraceItemAttributeNamesRequest,
    TraceItemAttributeNamesResponse,
    TraceItemAttributeValuesRequest,
    TraceItemAttributeValuesResponse,
)
from sentry_protos.snuba.v1.endpoint_trace_item_details_pb2 import (
    TraceItemDetailsRequest,
    TraceItemDetailsResponse,
)
from sentry_protos.snuba.v1.endpoint_trace_item_stats_pb2 import (
    TraceItemStatsRequest,
    TraceItemStatsResponse,
)
from sentry_protos.snuba.v1.endpoint_trace_item_table_pb2 import (
    Column,
    TraceItemTableRequest,
    TraceItemTableResponse,
)
from sentry_protos.snuba.v1.endpoint_trace_items_pb2 import (
    ExportTraceItemsRequest,
    ExportTraceItemsResponse,
)
from sentry_protos.snuba.v1.error_pb2 import Error as ErrorProto
from sentry_protos.snuba.v1.request_common_pb2 import (
    RequestMeta,
    TraceItemFilterWithType,
    TraceItemType,
)
from sentry_protos.snuba.v1.trace_item_attribute_pb2 import AttributeKey, AttributeValue
from sentry_protos.snuba.v1.trace_item_filter_pb2 import ComparisonFilter, TraceItemFilter
from urllib3.response import HTTPResponse

from sentry.models.organization import Organization
from sentry.search.eap.types import SearchResolverConfig
from sentry.search.events.types import SnubaParams
from sentry.snuba.ourlogs import OurLogs
from sentry.snuba.referrer import Referrer
from sentry.testutils.cases import OurLogTestCase, SnubaTestCase, TestCase
from sentry.testutils.helpers.features import with_feature
from sentry.utils import snuba_rpc


@pytest.mark.parametrize(
    "status, message, exception",
    [
        (400, "invalid routing_hint", snuba_rpc.SnubaRPCBadRequest),
        (
            400,
            "Code: 427. DB::Exception: cannot compile re2: (?<=a)b (CANNOT_COMPILE_REGEXP)",
            snuba_rpc.SnubaRPCInvalidRegex,
        ),
        (
            400,
            "group_by is not supported on array attributes: http.request.header.cf-connecting-ip",
            snuba_rpc.SnubaRPCUnsupportedArrayGroupBy,
        ),
        (400, "Too many simultaneous queries", snuba_rpc.SnubaRPCTooManySimultaneous),
        (404, "not found", NotFound),
        (429, "rate limited", snuba_rpc.SnubaRPCRateLimitExceeded),
        (500, "internal error", snuba_rpc.SnubaRPCError),
        (503, "unavailable", snuba_rpc.SnubaRPCUnavailable),
    ],
)
def test_rpc_http_errors(status: int, message: str, exception: type[Exception]) -> None:
    error = ErrorProto(message=message)
    response = HTTPResponse(status=status, body=error.SerializeToString())
    with (
        mock.patch("sentry.utils.snuba_rpc._snuba_pool.urlopen", return_value=response),
        pytest.raises(exception) as raised,
    ):
        snuba_rpc.trace_item_details_rpc(TraceItemDetailsRequest(meta=_meta()))

    assert type(raised.value) is exception
    if issubclass(exception, snuba_rpc.SnubaRPCBadRequest):
        assert str(raised.value) == message


def test_rpc_raises_unavailable_for_unparseable_503() -> None:
    unavailable_response = HTTPResponse(status=503, body=b"no healthy upstream")

    with (
        mock.patch(
            "sentry.utils.snuba_rpc._snuba_pool.urlopen", return_value=unavailable_response
        ) as mock_urlopen,
        pytest.raises(snuba_rpc.SnubaRPCUnavailable) as raised,
    ):
        snuba_rpc.trace_item_details_rpc(TraceItemDetailsRequest(meta=_meta()))

    error = raised.value.args[0]
    assert isinstance(error, ErrorProto)
    assert error.message == "Snuba RPC returned HTTP 503: no healthy upstream"
    mock_urlopen.assert_called_once()


def _meta() -> RequestMeta:
    return RequestMeta(
        organization_id=123,
        referrer="test.referrer",
        trace_item_type=TraceItemType.TRACE_ITEM_TYPE_LOG,
    )


def _request() -> TraceItemTableRequest:
    return TraceItemTableRequest(meta=_meta())


def test_logs_referrer_and_row_count_when_rows_provided() -> None:
    with (
        mock.patch.object(snuba_rpc.logger, "info") as mock_info,
        mock.patch("sentry.utils.snuba_rpc.metrics.distribution") as mock_distribution,
    ):
        snuba_rpc._log_rpc_response("EndpointTraceItemDetails", _request(), 5)

    extra = mock_info.call_args.kwargs["extra"]

    assert extra["rpc_rows"] == 5
    assert extra["referrer"] == "test.referrer"
    assert extra["organization_id"] == 123
    assert mock_distribution.call_args == mock.call(
        "snuba_rpc.response.length", 5, tags={"endpoint": "EndpointTraceItemDetails"}
    )


def test_skips_metric_when_row_count_is_none() -> None:
    with (
        mock.patch.object(snuba_rpc.logger, "info") as mock_info,
        mock.patch("sentry.utils.snuba_rpc.metrics.distribution") as mock_distribution,
    ):
        snuba_rpc._log_rpc_response("EndpointGetTrace", _request(), None)

    extra = mock_info.call_args.kwargs["extra"]

    assert extra["rpc_rows"] is None
    assert mock_distribution.call_count == 0


def test_includes_debug_message_when_debug_is_a_string() -> None:
    with (
        mock.patch.object(snuba_rpc.logger, "info") as mock_info,
        mock.patch("sentry.utils.snuba_rpc.metrics.distribution"),
    ):
        snuba_rpc._log_rpc_response("EndpointGetTrace", _request(), 0, debug="why")

    extra = mock_info.call_args.kwargs["extra"]

    assert extra["debug"] is True
    assert extra["debug_msg"] == "why"


def _get_trace_response() -> GetTraceResponse:
    response = GetTraceResponse()
    first_group = response.item_groups.add()
    first_group.items.add()
    first_group.items.add()
    second_group = response.item_groups.add()
    second_group.items.add()
    return response


def _attribute_names_response() -> TraceItemAttributeNamesResponse:
    response = TraceItemAttributeNamesResponse()
    response.attributes.add()
    response.attributes.add()
    return response


def _attribute_values_response() -> TraceItemAttributeValuesResponse:
    response = TraceItemAttributeValuesResponse()
    response.values.extend(["a", "b", "c"])
    return response


def _get_traces_response() -> GetTracesResponse:
    response = GetTracesResponse()
    response.traces.add()
    response.traces.add()
    return response


def _trace_item_stats_response() -> TraceItemStatsResponse:
    response = TraceItemStatsResponse()
    response.results.add()
    return response


def _trace_item_details_response() -> TraceItemDetailsResponse:
    response = TraceItemDetailsResponse()
    for _ in range(4):
        response.attributes.add()
    return response


def _delete_trace_items_response() -> DeleteTraceItemsResponse:
    return DeleteTraceItemsResponse(matching_items_count=7)


def _export_logs_response() -> ExportTraceItemsResponse:
    response = ExportTraceItemsResponse()
    response.trace_items.add()
    response.trace_items.add()
    return response


@pytest.mark.parametrize(
    "helper, request_obj, response_obj, expected_endpoint, expected_rows",
    [
        (
            snuba_rpc.get_trace_rpc,
            GetTraceRequest(meta=_meta()),
            _get_trace_response(),
            "EndpointGetTrace",
            3,
        ),
        (
            snuba_rpc.attribute_names_rpc,
            TraceItemAttributeNamesRequest(meta=_meta()),
            _attribute_names_response(),
            "EndpointTraceItemAttributeNames",
            2,
        ),
        (
            snuba_rpc.attribute_values_rpc,
            TraceItemAttributeValuesRequest(meta=_meta()),
            _attribute_values_response(),
            "AttributeValuesRequest",
            3,
        ),
        (
            snuba_rpc.get_traces_rpc,
            GetTracesRequest(meta=_meta()),
            _get_traces_response(),
            "EndpointGetTraces",
            2,
        ),
        (
            snuba_rpc.trace_item_stats_rpc,
            TraceItemStatsRequest(meta=_meta()),
            _trace_item_stats_response(),
            "EndpointTraceItemStats",
            1,
        ),
        (
            snuba_rpc.trace_item_details_rpc,
            TraceItemDetailsRequest(meta=_meta()),
            _trace_item_details_response(),
            "EndpointTraceItemDetails",
            4,
        ),
        (
            snuba_rpc.delete_trace_items_rpc,
            DeleteTraceItemsRequest(meta=_meta()),
            _delete_trace_items_response(),
            "EndpointDeleteTraceItems",
            7,
        ),
        (
            snuba_rpc.export_logs_rpc,
            ExportTraceItemsRequest(meta=_meta()),
            _export_logs_response(),
            "EndpointExportTraceItems",
            2,
        ),
    ],
)
def test_single_request_helper_logs_response_row_count(
    helper: Any,
    request_obj: Any,
    response_obj: Any,
    expected_endpoint: str,
    expected_rows: int,
) -> None:
    http_response = mock.Mock()
    http_response.data = response_obj.SerializeToString()

    with (
        mock.patch.object(snuba_rpc, "_make_rpc_request", return_value=http_response),
        mock.patch.object(snuba_rpc.logger, "info") as mock_info,
        mock.patch("sentry.utils.snuba_rpc.metrics.distribution") as mock_distribution,
    ):
        helper(request_obj)

    extra = mock_info.call_args.kwargs["extra"]

    assert mock_info.call_args.args[1] == expected_endpoint
    assert extra["rpc_rows"] == expected_rows
    assert mock_distribution.call_args == mock.call(
        "snuba_rpc.response.length", expected_rows, tags={"endpoint": expected_endpoint}
    )


def _table_response() -> TraceItemTableResponse:
    response = TraceItemTableResponse()
    column = response.column_values.add()
    column.results.add()
    column.results.add()
    return response


def _timeseries_response() -> TimeSeriesResponse:
    response = TimeSeriesResponse()
    response.result_timeseries.add().data_points.add()
    return response


def test_table_rpc_logs_trace_item_type_and_row_count() -> None:
    http_response = mock.Mock()
    http_response.data = _table_response().SerializeToString()

    with (
        mock.patch.object(snuba_rpc, "_make_rpc_request", return_value=http_response),
        mock.patch.object(snuba_rpc.logger, "info") as mock_info,
        mock.patch("sentry.utils.snuba_rpc.metrics.distribution") as mock_distribution,
    ):
        snuba_rpc.table_rpc([TraceItemTableRequest(meta=_meta())])

    extra = mock_info.call_args.kwargs["extra"]

    assert mock_info.call_args.args[0] == "Table RPC query response"
    assert extra["rpc_rows"] == 2
    assert extra["trace_item_type"] == TraceItemType.TRACE_ITEM_TYPE_LOG
    assert mock_distribution.call_args == mock.call("snuba_rpc.table_response.length", 2)


def test_timeseries_rpc_logs_trace_item_type_and_row_count() -> None:
    http_response = mock.Mock()
    http_response.data = _timeseries_response().SerializeToString()

    with (
        mock.patch.object(snuba_rpc, "_make_rpc_request", return_value=http_response),
        mock.patch.object(snuba_rpc.logger, "info") as mock_info,
        mock.patch("sentry.utils.snuba_rpc.metrics.distribution") as mock_distribution,
    ):
        snuba_rpc.timeseries_rpc([TimeSeriesRequest(meta=_meta())])

    extra = mock_info.call_args.kwargs["extra"]

    assert mock_info.call_args.args[0] == "Timeseries RPC query response"
    assert extra["rpc_rows"] == 1
    assert extra["trace_item_type"] == TraceItemType.TRACE_ITEM_TYPE_LOG
    assert mock_distribution.call_args == mock.call("snuba_rpc.timeseries_response.length", 1)


@pytest.mark.parametrize(
    ("query", "feature_enabled", "expected_referrer"),
    [
        pytest.param(
            "*:timeout", True, Referrer.API_LOGS_CROSS_ATTRIBUTE_SEARCH, id="cross-attribute"
        ),
        pytest.param(
            "severity:error AND (message:retry OR !*://timeout//)",
            True,
            Referrer.API_LOGS_CROSS_ATTRIBUTE_SEARCH,
            id="nested-negated-regex",
        ),
        pytest.param("*:timeout", False, "test.referrer", id="flag-disabled"),
        pytest.param('message:"*:timeout"', True, "test.referrer", id="body-only"),
    ],
)
def test_log_search_rpc_referrer(query: str, feature_enabled: bool, expected_referrer: str) -> None:
    resolver = OurLogs.get_resolver(
        SnubaParams(organization=Organization(id=123, slug="org-slug")), SearchResolverConfig()
    )
    with with_feature({"organizations:ourlogs-cross-attribute-searches": feature_enabled}):
        where, _, _ = resolver.resolve_query(query)

    with mock.patch(
        "sentry.utils.snuba_rpc._snuba_pool.urlopen", return_value=mock.Mock(status=200, data=b"")
    ) as urlopen:
        snuba_rpc._make_rpc_requests(
            table_requests=[TraceItemTableRequest(meta=_meta(), filter=where)],
            timeseries_requests=[TimeSeriesRequest(meta=_meta(), filter=where)],
        )
        snuba_rpc.attribute_names_rpc(
            TraceItemAttributeNamesRequest(meta=_meta(), intersecting_attributes_filter=where)
        )
        snuba_rpc.export_logs_rpc(ExportTraceItemsRequest(meta=_meta(), filter=where))

    requests = {call.args[1]: call.kwargs for call in urlopen.call_args_list}
    assert {path: req["headers"]["referer"] for path, req in requests.items()} == {
        "/rpc/EndpointTraceItemTable/v1": expected_referrer,
        "/rpc/EndpointTimeSeries/v1": expected_referrer,
        "/rpc/EndpointTraceItemAttributeNames/v1": expected_referrer,
        "/rpc/EndpointExportTraceItems/v1": expected_referrer,
    }
    assert (
        TraceItemTableRequest.FromString(
            requests["/rpc/EndpointTraceItemTable/v1"]["body"]
        ).meta.referrer
        == expected_referrer
    )
    assert (
        TimeSeriesRequest.FromString(requests["/rpc/EndpointTimeSeries/v1"]["body"]).meta.referrer
        == expected_referrer
    )


def test_cross_trace_log_search_rpc_referrer() -> None:
    resolver = OurLogs.get_resolver(
        SnubaParams(organization=Organization(id=123, slug="org-slug")), SearchResolverConfig()
    )
    with with_feature("organizations:ourlogs-cross-attribute-searches"):
        where, _, _ = resolver.resolve_query("*:timeout")
    request = TraceItemTableRequest(
        meta=RequestMeta(
            referrer="test.referrer", trace_item_type=TraceItemType.TRACE_ITEM_TYPE_SPAN
        ),
        trace_filters=[
            TraceItemFilterWithType(filter=where, item_type=TraceItemType.TRACE_ITEM_TYPE_LOG)
        ],
    )

    with mock.patch(
        "sentry.utils.snuba_rpc._snuba_pool.urlopen", return_value=mock.Mock(status=200, data=b"")
    ) as urlopen:
        snuba_rpc.table_rpc([request])

    assert urlopen.call_args.kwargs["headers"] == {
        "referer": Referrer.API_LOGS_CROSS_ATTRIBUTE_SEARCH.value
    }


def test_create_subscription_logs_response() -> None:
    http_response = mock.Mock()
    http_response.data = CreateSubscriptionResponse(subscription_id="sub-1").SerializeToString()
    request = CreateSubscriptionRequest(time_series_request=TimeSeriesRequest(meta=_meta()))

    with (
        mock.patch.object(snuba_rpc, "_make_rpc_request", return_value=http_response),
        mock.patch.object(snuba_rpc.logger, "info") as mock_info,
        mock.patch("sentry.utils.snuba_rpc.metrics.distribution") as mock_distribution,
    ):
        snuba_rpc.create_subscription(request)

    extra = mock_info.call_args.kwargs["extra"]

    assert mock_info.call_args.args[1] == "CreateSubscriptionRequest"
    assert extra["rpc_rows"] is None
    assert extra["referrer"] == "test.referrer"
    assert mock_distribution.call_count == 0


class TestRegexRpcErrors(TestCase, SnubaTestCase, OurLogTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.store_eap_items([self.create_ourlog({"body": "hello world!"})])

    def _regex_request(self, pattern: str) -> TraceItemTableRequest:
        start, end = Timestamp(), Timestamp()
        start.FromDatetime(datetime.now() - timedelta(hours=1))
        end.FromDatetime(datetime.now() + timedelta(minutes=5))
        key = AttributeKey(type=AttributeKey.TYPE_STRING, name="sentry.body")
        return TraceItemTableRequest(
            meta=RequestMeta(
                organization_id=self.organization.id,
                project_ids=[self.project.id],
                referrer="test.referrer",
                cogs_category="test",
                start_timestamp=start,
                end_timestamp=end,
                trace_item_type=TraceItemType.TRACE_ITEM_TYPE_LOG,
            ),
            columns=[Column(key=key)],
            filter=TraceItemFilter(
                comparison_filter=ComparisonFilter(
                    key=key,
                    op=ComparisonFilter.OP_REGEXP,
                    value=AttributeValue(val_str=pattern),
                )
            ),
            limit=1,
        )

    def test_raises_invalid_regex_when_clickhouse_cannot_compile_the_pattern(self) -> None:
        with pytest.raises(snuba_rpc.SnubaRPCInvalidRegex):
            snuba_rpc.table_rpc([self._regex_request("(?<=hello) world")])

    def test_raises_plain_bad_request_when_snuba_rejects_the_request(self) -> None:
        with pytest.raises(snuba_rpc.SnubaRPCBadRequest) as raised:
            snuba_rpc.table_rpc([self._regex_request("")])

        assert type(raised.value) is snuba_rpc.SnubaRPCBadRequest
