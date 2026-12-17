"""How far behind Snuba is at storing spans.

Spans are counted as they're handed to Snuba, so a delay inside Snuba leaves those counts normal.
This asks storage for the newest span it holds instead. Queries cover one organization, so it has
to be one busy enough that its newest span is always recent.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from google.protobuf.timestamp_pb2 import Timestamp
from sentry_protos.snuba.v1.attribute_conditional_aggregation_pb2 import (
    AttributeConditionalAggregation,
)
from sentry_protos.snuba.v1.downsampled_storage_pb2 import DownsampledStorageConfig
from sentry_protos.snuba.v1.endpoint_trace_item_table_pb2 import Column, TraceItemTableRequest
from sentry_protos.snuba.v1.request_common_pb2 import RequestMeta, TraceItemType
from sentry_protos.snuba.v1.trace_item_attribute_pb2 import (
    AttributeKey,
    ExtrapolationMode,
    Function,
)

from sentry.constants import ObjectStatus
from sentry.ingestion_delay.query import RECEIVED_AT_ATTRIBUTE
from sentry.models.project import Project
from sentry.snuba.referrer import Referrer
from sentry.utils import snuba_rpc

# A lag longer than this is reported as this long.
MAX_LAG = timedelta(hours=1)

_LABEL = "newest_received_at"


def get_span_storage_lag(organization_id: int, now: datetime) -> timedelta | None:
    """The age of the organization's newest stored span, by when Relay received it.

    None if the organization has no projects here, as in regions it doesn't live in.
    """
    project_ids = list(
        Project.objects.filter(
            organization_id=organization_id, status=ObjectStatus.ACTIVE
        ).values_list("id", flat=True)
    )
    if not project_ids:
        return None

    [response] = snuba_rpc.table_rpc([_newest_span_request(organization_id, project_ids, now)])
    for column in response.column_values:
        if column.attribute_name == _LABEL and column.results and column.results[0].val_double:
            newest = datetime.fromtimestamp(column.results[0].val_double, tz=UTC)
            return min(max(now - newest, timedelta(0)), MAX_LAG)
    return MAX_LAG


def _newest_span_request(
    organization_id: int, project_ids: list[int], now: datetime
) -> TraceItemTableRequest:
    return TraceItemTableRequest(
        meta=RequestMeta(
            organization_id=organization_id,
            project_ids=project_ids,
            referrer=Referrer.INGEST_HEALTH_SPAN_STORAGE_LAG.value,
            start_timestamp=Timestamp(seconds=int((now - MAX_LAG).timestamp())),
            end_timestamp=Timestamp(seconds=int(now.timestamp())),
            trace_item_type=TraceItemType.TRACE_ITEM_TYPE_SPAN,
            # A downsampled answer could miss the newest span.
            downsampled_storage_config=DownsampledStorageConfig(
                mode=DownsampledStorageConfig.MODE_HIGHEST_ACCURACY
            ),
        ),
        columns=[
            Column(
                label=_LABEL,
                conditional_aggregation=AttributeConditionalAggregation(
                    aggregate=Function.FUNCTION_MAX,
                    key=AttributeKey(type=AttributeKey.TYPE_DOUBLE, name=RECEIVED_AT_ATTRIBUTE),
                    label=_LABEL,
                    extrapolation_mode=ExtrapolationMode.EXTRAPOLATION_MODE_NONE,
                ),
            )
        ],
    )
