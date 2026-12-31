import logging
import uuid
from collections import defaultdict
from dataclasses import replace
from datetime import datetime
from typing import Any, cast

from google.protobuf.timestamp_pb2 import Timestamp
from rest_framework.request import Request
from rest_framework.response import Response
from sentry_kafka_schemas.schema_types.snuba_uptime_results_v1 import (
    Assertion,
    CheckStatus,
    CheckStatusReasonType,
)
from sentry_protos.snuba.v1.downsampled_storage_pb2 import DownsampledStorageConfig
from sentry_protos.snuba.v1.endpoint_trace_item_table_pb2 import (
    Column,
    TraceItemTableRequest,
    TraceItemTableResponse,
)
from sentry_protos.snuba.v1.request_common_pb2 import PageToken, RequestMeta, TraceItemType
from sentry_protos.snuba.v1.trace_item_attribute_pb2 import (
    AttributeKey,
    AttributeValue,
    StrArray,
)
from sentry_protos.snuba.v1.trace_item_filter_pb2 import (
    AndFilter,
    ComparisonFilter,
    TraceItemFilter,
)

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.paginator import GenericOffsetPaginator
from sentry.api.serializers.base import serialize
from sentry.api.utils import get_date_range_from_params, handle_query_errors
from sentry.models.project import Project
from sentry.uptime.eap_utils import get_columns_for_uptime_result
from sentry.uptime.endpoints.bases import ProjectUptimeAlertEndpoint
from sentry.uptime.endpoints.serializers import EapCheckEntrySerializerResponse
from sentry.uptime.models import UptimeSubscription, get_uptime_subscription
from sentry.uptime.types import EapCheckEntry, IncidentStatus
from sentry.utils import json, snuba_rpc
from sentry.workflow_engine.models import Detector

logger = logging.getLogger(__name__)

# The uptime checker gives up once a check has made this many requests.
MAX_REQUESTS_PER_CHECK = 10


class UptimeCheckResponse(EapCheckEntrySerializerResponse):
    """
    `httpStatusCode` is the status of the final response, which is the one the
    checker evaluates. `redirectStatusCodes` has the statuses of the redirects
    that led to it, in order.
    """

    redirectStatusCodes: list[int]


@cell_silo_endpoint
class ProjectUptimeAlertCheckIndexEndpoint(ProjectUptimeAlertEndpoint):
    owner = ApiOwner.CRONS

    publish_status = {
        "GET": ApiPublishStatus.EXPERIMENTAL,
    }

    def get(
        self,
        request: Request,
        project: Project,
        uptime_detector: Detector,
    ) -> Response:
        uptime_subscription = get_uptime_subscription(uptime_detector)

        if uptime_subscription.subscription_id is None:
            return Response([])

        start, end = get_date_range_from_params(request.GET)

        def data_fn(offset: int, limit: int) -> Any:
            try:
                return self._make_eap_request(
                    project,
                    uptime_subscription,
                    offset,
                    limit,
                    start,
                    end,
                )
            except Exception:
                logger.exception("Error making EAP RPC request for uptime alert checks")
                return []

        with handle_query_errors():
            return self.paginate(
                request,
                paginator=GenericOffsetPaginator(data_fn=data_fn),
                default_per_page=10,
                max_per_page=100,
            )

    def _make_eap_request(
        self,
        project: Project,
        uptime_subscription: UptimeSubscription,
        offset: int,
        limit: int,
        start: datetime,
        end: datetime,
    ) -> list[UptimeCheckResponse]:
        start_timestamp = Timestamp()
        start_timestamp.FromDatetime(start)
        end_timestamp = Timestamp()
        end_timestamp.FromDatetime(end)

        subscription_id = uuid.UUID(uptime_subscription.subscription_id).hex

        subscription_filter = TraceItemFilter(
            comparison_filter=ComparisonFilter(
                key=AttributeKey(
                    name="subscription_id",
                    type=AttributeKey.Type.TYPE_STRING,
                ),
                op=ComparisonFilter.OP_EQUALS,
                value=AttributeValue(val_str=subscription_id),
            )
        )

        request_sequence_filter = TraceItemFilter(
            comparison_filter=ComparisonFilter(
                key=AttributeKey(
                    name="request_sequence",
                    type=AttributeKey.Type.TYPE_INT,
                ),
                op=ComparisonFilter.OP_EQUALS,
                value=AttributeValue(val_int=0),
            )
        )
        query_filter = TraceItemFilter(
            and_filter=AndFilter(filters=[subscription_filter, request_sequence_filter])
        )

        meta = RequestMeta(
            referrer="uptime_alert_checks_index",
            organization_id=project.organization.id,
            project_ids=[project.id],
            trace_item_type=TraceItemType.TRACE_ITEM_TYPE_UPTIME_RESULT,
            start_timestamp=start_timestamp,
            end_timestamp=end_timestamp,
            downsampled_storage_config=DownsampledStorageConfig(
                mode=DownsampledStorageConfig.MODE_HIGHEST_ACCURACY
            ),
        )

        rpc_request = TraceItemTableRequest(
            meta=meta,
            filter=query_filter,
            columns=get_columns_for_uptime_result(),
            order_by=[
                TraceItemTableRequest.OrderBy(
                    column=Column(
                        label="sentry.timestamp",
                        key=AttributeKey(
                            name="sentry.timestamp",
                            type=AttributeKey.Type.TYPE_DOUBLE,
                        ),
                    ),
                    descending=True,
                )
            ],
            limit=limit,
            page_token=PageToken(offset=offset),
        )
        entries = self._parse_response(snuba_rpc.table_rpc([rpc_request])[0])

        redirected_check_ids = [
            entry.uptime_check_id
            for entry in entries
            if entry.http_status_code is not None and 300 <= entry.http_status_code < 400
        ]
        followed_status_codes = (
            self._get_followed_status_codes(meta, subscription_filter, redirected_check_ids)
            if redirected_check_ids
            else {}
        )

        return [
            self._serialize_entry(entry, followed_status_codes.get(entry.uptime_check_id, []))
            for entry in entries
        ]

    def _get_followed_status_codes(
        self,
        meta: RequestMeta,
        subscription_filter: TraceItemFilter,
        check_ids: list[str],
    ) -> dict[str, list[int]]:
        """
        Get the status codes of the requests each check made after its first one,
        in the order they were made, keyed by check id.
        """
        check_id_key = AttributeKey(name="check_id", type=AttributeKey.Type.TYPE_STRING)
        sequence_key = AttributeKey(name="request_sequence", type=AttributeKey.Type.TYPE_INT)
        status_key = AttributeKey(name="http_status_code", type=AttributeKey.Type.TYPE_INT)
        sequence_column = Column(label="request_sequence", key=sequence_key)

        rpc_request = TraceItemTableRequest(
            meta=meta,
            filter=TraceItemFilter(
                and_filter=AndFilter(
                    filters=[
                        subscription_filter,
                        TraceItemFilter(
                            comparison_filter=ComparisonFilter(
                                key=check_id_key,
                                op=ComparisonFilter.OP_IN,
                                value=AttributeValue(val_str_array=StrArray(values=check_ids)),
                            )
                        ),
                        TraceItemFilter(
                            comparison_filter=ComparisonFilter(
                                key=sequence_key,
                                op=ComparisonFilter.OP_GREATER_THAN,
                                value=AttributeValue(val_int=0),
                            )
                        ),
                    ]
                )
            ),
            columns=[
                Column(label="check_id", key=check_id_key),
                sequence_column,
                Column(label="http_status_code", key=status_key),
            ],
            order_by=[TraceItemTableRequest.OrderBy(column=sequence_column)],
            limit=len(check_ids) * MAX_REQUESTS_PER_CHECK,
        )
        columns = {
            cv.attribute_name: cv.results
            for cv in snuba_rpc.table_rpc([rpc_request])[0].column_values
        }

        status_codes: defaultdict[str, list[int]] = defaultdict(list)
        for check_id, status_code in zip(
            columns.get("check_id", []), columns.get("http_status_code", [])
        ):
            if not status_code.is_null:
                status_codes[check_id.val_str].append(status_code.val_int)
        return status_codes

    def _serialize_entry(
        self, entry: EapCheckEntry, followed_status_codes: list[int]
    ) -> UptimeCheckResponse:
        redirect_status_codes: list[int] = []
        if entry.http_status_code is not None and followed_status_codes:
            *redirect_status_codes, final_status_code = [
                entry.http_status_code,
                *followed_status_codes,
            ]
            entry = replace(entry, http_status_code=final_status_code)

        serialized: EapCheckEntrySerializerResponse = serialize(entry)
        return {**serialized, "redirectStatusCodes": redirect_status_codes}

    def _parse_response(self, rpc_response: TraceItemTableResponse) -> list[EapCheckEntry]:
        """
        Parse the response from the EAP into a list of entries, one per uptime check.
        """
        column_values = rpc_response.column_values
        if not column_values:
            return []

        column_names = [cv.attribute_name for cv in column_values]
        return [
            self._transform_row(row_idx, column_values, column_names)
            for row_idx in range(len(column_values[0].results))
        ]

    def _transform_row(
        self,
        row_idx: int,
        column_values: Any,
        column_names: list[str],
    ) -> EapCheckEntry:
        row_dict: dict[str, AttributeValue] = {
            col_name: column_values[col_idx].results[row_idx]
            for col_idx, col_name in enumerate(column_names)
        }
        uptime_check_id = row_dict["check_id"].val_str
        scheduled_check_time = datetime.fromtimestamp(
            row_dict["scheduled_check_time_us"].val_int / 1_000_000
        )
        duration_val = row_dict.get("check_duration_us")
        duration_ms = (
            (duration_val.val_int // 1000) if duration_val and not duration_val.is_null else 0
        )

        trace_id = row_dict["sentry.trace_id"].val_str
        trace_item_id = row_dict["sentry.item_id"].val_str

        assertion_failure_data = self._extract_assertion_failure_data(
            row_dict.get("assertion_failure_data")
        )

        return EapCheckEntry(
            uptime_check_id=uptime_check_id,
            timestamp=datetime.fromtimestamp(row_dict["sentry.timestamp"].val_double),
            scheduled_check_time=scheduled_check_time,
            check_status=cast(CheckStatus, row_dict["check_status"].val_str),
            check_status_reason=self._extract_check_status_reason(
                row_dict.get("check_status_reason")
            ),
            http_status_code=(
                None
                if row_dict["http_status_code"].is_null
                else row_dict["http_status_code"].val_int
            ),
            duration_ms=duration_ms,
            trace_id=trace_id,
            trace_item_id=trace_item_id,
            incident_status=IncidentStatus(row_dict["incident_status"].val_int),
            environment=row_dict.get("environment", AttributeValue(val_str="")).val_str,
            region=row_dict["region"].val_str,
            assertion_failure_data=assertion_failure_data,
        )

    def _extract_assertion_failure_data(self, val: AttributeValue | None) -> Assertion | None:
        """
        Extract assertion failure data from attribute value.

        This field is stored in EAP as a JSON-encoded string; return the decoded JSON value.
        If missing/null/empty or invalid JSON, return None.
        """
        if not val or val.is_null:
            return None

        raw = val.val_str
        if raw == "":
            return None

        try:
            return json.loads(raw)
        except (TypeError, ValueError):
            return None

    def _extract_check_status_reason(
        self, check_status_reason_val: AttributeValue | None
    ) -> CheckStatusReasonType | None:
        """Extract check status reason from attribute value, handling null/empty cases."""
        if not check_status_reason_val or check_status_reason_val.is_null:
            return None
        val_str = check_status_reason_val.val_str
        return cast(CheckStatusReasonType, val_str) if val_str != "" else None
