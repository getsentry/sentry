"""Session health data from EAP.

Without `organizations:sessions-v2` this is a double-read: it queries EAP besides metrics,
compares the results and always returns metrics. With `organizations:sessions-v2`, the
release health endpoint returns what `get_series_eap` reads.

Two kinds of rows share the user session item type:
- Relay's release health buckets (`session_count`, `user_id_hash`, `status` tags), one per
  metric bucket. They count every session, aggregates included, but carry only project,
  release and environment.
- Sessions v2 rows, one per update of one session, with `session.status`, `user.id` and every
  session attribute. Grouping by anything else (`os.name`, `browser.name`, `flags.<key>`,
  `user.geo.country_code`, ...) reads these, counting distinct session and user ids.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, cast

from google.protobuf.timestamp_pb2 import Timestamp
from sentry_protos.snuba.v1.attribute_conditional_aggregation_pb2 import (
    AttributeConditionalAggregation,
)
from sentry_protos.snuba.v1.endpoint_time_series_pb2 import (
    Expression,
    TimeSeriesRequest,
    TimeSeriesResponse,
)
from sentry_protos.snuba.v1.request_common_pb2 import RequestMeta, TraceItemType
from sentry_protos.snuba.v1.trace_item_attribute_pb2 import (
    AttributeAggregation,
    AttributeKey,
    AttributeValue,
    Function,
    StrArray,
)
from sentry_protos.snuba.v1.trace_item_filter_pb2 import (
    AndFilter,
    ComparisonFilter,
    ExistsFilter,
    NotFilter,
    OrFilter,
    TraceItemFilter,
)

from sentry.snuba.sessions_v2 import isoformat_z
from sentry.utils import metrics
from sentry.utils.snuba_rpc import timeseries_rpc

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from sentry.snuba.metrics.query import DeprecatingMetricsQuery

logger = logging.getLogger(__name__)

_SESSION_STATUSES = ("healthy", "crashed", "errored", "abnormal", "unhandled")

# All status values used in conditional aggregations for session counts
_SESSION_COUNT_STATUSES = ("init", "crashed", "errored_preaggr", "abnormal", "unhandled")


@dataclass(frozen=True)
class _FieldSpec:
    """Describes what a session MRI field needs from EAP."""

    kind: str  # "session_count", "user_count", "session_rate", "user_rate"
    status: str = ""
    inverted: bool = False


_MRI_TO_FIELD: dict[str, _FieldSpec] = {
    "e:sessions/all@none": _FieldSpec("session_count"),
    "e:sessions/crash_free_rate@ratio": _FieldSpec("session_rate", "crashed", True),
    "e:sessions/crash_rate@ratio": _FieldSpec("session_rate", "crashed"),
    # `errored` holds every unhealthy session: errored, unhandled, crashed and abnormal.
    "e:sessions/unhealthy_rate@ratio": _FieldSpec("session_rate", "errored"),
    "e:sessions/abnormal_rate@ratio": _FieldSpec("session_rate", "abnormal"),
    "e:sessions/unhandled_rate@ratio": _FieldSpec("session_rate", "unhandled"),
    "s:sessions/user@none": _FieldSpec("user_count"),
    "e:sessions/user.all@none": _FieldSpec("user_count"),
    "e:sessions/user.crash_free_rate@ratio": _FieldSpec("user_rate", "crashed", True),
    "e:sessions/user.crash_rate@ratio": _FieldSpec("user_rate", "crashed"),
    "e:sessions/user.abnormal_rate@ratio": _FieldSpec("user_rate", "abnormal"),
    "e:sessions/user.unhandled_rate@ratio": _FieldSpec("user_rate", "unhandled"),
}

_GROUPBY_TO_EAP: dict[str, tuple[str, AttributeKey.Type.ValueType]] = {
    "project_id": ("sentry.project_id", AttributeKey.Type.TYPE_INT),
    "project": ("sentry.project_id", AttributeKey.Type.TYPE_INT),
    "release": ("release", AttributeKey.Type.TYPE_STRING),
    "environment": ("environment", AttributeKey.Type.TYPE_STRING),
}

_EAP_ATTR_TO_OUTPUT_KEY: dict[str, str] = {
    "sentry.project_id": "project_id",
    "release": "release",
    "environment": "environment",
}

# Group-bys that only sessions v2 rows carry; grouping by one reads those rows.
_SESSION_ROW_GROUPBYS: frozenset[str] = frozenset(
    {
        "os.name",
        "os.version",
        "browser.name",
        "device.family",
        "device.model",
        "user.geo.country_code",
        "session.lifecycle",
        "mcp.client.name",
        "mcp.client.version",
        "sdk",
        "sdk.name",
        "user.id",
        # Accounts: the customer or tenant a session belongs to, as SDKs set it.
        "plan",
        "account",
    }
)
_SESSION_ROW_GROUPBY_TO_ATTRIBUTE: dict[str, str] = {
    "sdk": "sentry.sdk.name",
    "sdk.name": "sentry.sdk.name",
}
_FLAG_GROUPBY_PREFIX = "flags."
# Any attribute under these is a session attribute, e.g. `account.id`, `organization.slug`,
# `user.geo.region`, `browser.version`.
_SESSION_ROW_GROUPBY_PREFIXES = (
    _FLAG_GROUPBY_PREFIX,
    "account.",
    "organization.",
    "user.",
    "os.",
    "browser.",
    "device.",
    "mcp.",
    "app.",
)

_SESSION_ID_KEY = ("sentry.session_id", AttributeKey.Type.TYPE_STRING)
_USER_ID_KEY = ("user.id", AttributeKey.Type.TYPE_STRING)
_UNHEALTHY_STATUSES = ["errored", "crashed", "abnormal", "unhandled"]


def _is_session_row_groupby(name: str) -> bool:
    return name in _SESSION_ROW_GROUPBYS or name.startswith(_SESSION_ROW_GROUPBY_PREFIXES)


def _groupby_attribute(name: str) -> tuple[str, AttributeKey.Type.ValueType] | None:
    if name in _GROUPBY_TO_EAP:
        return _GROUPBY_TO_EAP[name]
    if _is_session_row_groupby(name):
        return (_SESSION_ROW_GROUPBY_TO_ATTRIBUTE.get(name, name), AttributeKey.Type.TYPE_STRING)
    return None


def _output_key(attr_name: str, raw_groupby: Sequence[str]) -> str | None:
    if attr_name in _EAP_ATTR_TO_OUTPUT_KEY:
        return _EAP_ATTR_TO_OUTPUT_KEY[attr_name]
    for name in raw_groupby:
        attribute = _groupby_attribute(name)
        if attribute is not None and attribute[0] == attr_name:
            return name
    return None


_FILTER_COLUMNS: dict[str, AttributeKey.Type.ValueType] = {
    "release": AttributeKey.Type.TYPE_STRING,
    "environment": AttributeKey.Type.TYPE_STRING,
}


def _eq_filter(
    attr_name: str, attr_type: AttributeKey.Type.ValueType, value: str
) -> TraceItemFilter:
    return TraceItemFilter(
        comparison_filter=ComparisonFilter(
            key=AttributeKey(name=attr_name, type=attr_type),
            op=ComparisonFilter.OP_EQUALS,
            value=AttributeValue(val_str=value),
        )
    )


def _in_filter(
    attr_name: str, attr_type: AttributeKey.Type.ValueType, values: list[str]
) -> TraceItemFilter:
    return TraceItemFilter(
        comparison_filter=ComparisonFilter(
            key=AttributeKey(name=attr_name, type=attr_type),
            op=ComparisonFilter.OP_IN,
            value=AttributeValue(val_str_array=StrArray(values=values)),
        )
    )


def _agg_expr(
    func: Function.ValueType,
    attr_name: str,
    attr_type: AttributeKey.Type.ValueType,
    label: str,
    filt: TraceItemFilter | None = None,
) -> Expression:
    if filt is not None:
        return Expression(
            conditional_aggregation=AttributeConditionalAggregation(
                aggregate=func,
                key=AttributeKey(name=attr_name, type=attr_type),
                filter=filt,
                label=label,
            ),
            label=label,
        )
    return Expression(
        aggregation=AttributeAggregation(
            aggregate=func,
            key=AttributeKey(name=attr_name, type=attr_type),
            label=label,
        ),
        label=label,
    )


def _translate_where(where: Sequence[object]) -> list[TraceItemFilter]:
    """Translate snuba_sdk conditions to TraceItemFilters."""
    filters: list[TraceItemFilter] = []
    try:
        from snuba_sdk import Column, Condition, Op

        for cond in where:
            if not isinstance(cond, Condition) or not isinstance(cond.lhs, Column):
                continue
            attr_type = _FILTER_COLUMNS.get(cond.lhs.name)
            if attr_type is None:
                continue
            if cond.op == Op.EQ:
                filters.append(_eq_filter(cond.lhs.name, attr_type, str(cond.rhs)))
            elif cond.op == Op.IN:
                filters.append(_in_filter(cond.lhs.name, attr_type, [str(v) for v in cond.rhs]))
    except Exception:
        logger.exception("eap_sessions.filter_translation_failed")
    return filters


def _condition_attribute(lhs: object) -> tuple[str, AttributeKey.Type.ValueType] | None:
    """The session row attribute a condition's left side reads: a filter column, or a tag
    (`ifNull(tags[os.name], '')`), which on session rows is an attribute of the same name."""
    from snuba_sdk import Column, Function

    if isinstance(lhs, Column):
        if lhs.name in _FILTER_COLUMNS:
            return lhs.name, _FILTER_COLUMNS[lhs.name]
        if lhs.subscriptable == "tags" and lhs.key:
            return _groupby_attribute(lhs.key) or (lhs.key, AttributeKey.Type.TYPE_STRING)
        return None
    if isinstance(lhs, Function) and lhs.function == "ifNull" and lhs.parameters:
        return _condition_attribute(lhs.parameters[0])
    return None


def _session_row_condition(cond: object) -> TraceItemFilter | None:
    """A snuba_sdk condition as a filter on session rows, or None when it can't be."""
    from snuba_sdk import And, Condition, Op, Or

    if isinstance(cond, (And, Or)):
        children = [_session_row_condition(child) for child in cond.conditions]
        if any(child is None for child in children):
            return None
        filters = [child for child in children if child is not None]
        if isinstance(cond, And):
            return TraceItemFilter(and_filter=AndFilter(filters=filters))
        return TraceItemFilter(or_filter=OrFilter(filters=filters))
    if not isinstance(cond, Condition):
        return None
    attribute = _condition_attribute(cond.lhs)
    if attribute is None:
        return None
    name, attr_type = attribute
    key = AttributeKey(name=name, type=attr_type)
    if cond.op in (Op.IN, Op.NOT_IN) and isinstance(cond.rhs, (list, tuple)):
        values = [str(value) for value in cond.rhs]
        return TraceItemFilter(
            comparison_filter=ComparisonFilter(
                key=key,
                op=ComparisonFilter.OP_IN if cond.op == Op.IN else ComparisonFilter.OP_NOT_IN,
                value=AttributeValue(val_str_array=StrArray(values=values)),
            )
        )
    if cond.op in (Op.EQ, Op.NEQ):
        value = str(cond.rhs)
        if value == "":
            # `has:x` and `!has:x` arrive as comparisons with an empty string.
            exists = TraceItemFilter(exists_filter=ExistsFilter(key=key))
            if cond.op == Op.NEQ:
                return exists
            return TraceItemFilter(not_filter=NotFilter(filters=[exists]))
        return TraceItemFilter(
            comparison_filter=ComparisonFilter(
                key=key,
                op=ComparisonFilter.OP_EQUALS
                if cond.op == Op.EQ
                else ComparisonFilter.OP_NOT_EQUALS,
                value=AttributeValue(val_str=value),
            )
        )
    return None


def _translate_session_row_where(where: Sequence[object]) -> list[TraceItemFilter] | None:
    """Every condition as a filter on session rows, or None when one can't be translated: a
    filter left out would count sessions it should not."""
    filters = []
    for cond in where:
        translated = _session_row_condition(cond)
        if translated is None:
            return None
        filters.append(translated)
    return filters


def _filters_session_attributes(where: Sequence[object]) -> bool:
    """Whether a condition reads a tag, which only session rows carry."""
    from snuba_sdk import And, Condition, Or

    for cond in where:
        if isinstance(cond, (And, Or)):
            if _filters_session_attributes(cond.conditions):
                return True
        elif isinstance(cond, Condition):
            attribute = _condition_attribute(cond.lhs)
            if attribute is not None and attribute[0] not in _FILTER_COLUMNS:
                return True
    return False


def _session_rows_filter() -> TraceItemFilter:
    return TraceItemFilter(
        exists_filter=ExistsFilter(
            key=AttributeKey(name="session.status", type=AttributeKey.Type.TYPE_STRING)
        )
    )


def _unhealthy_filter() -> TraceItemFilter:
    return TraceItemFilter(
        or_filter=OrFilter(
            filters=[
                _in_filter("session.status", AttributeKey.Type.TYPE_STRING, _UNHEALTHY_STATUSES),
                TraceItemFilter(
                    comparison_filter=ComparisonFilter(
                        key=AttributeKey(name="session.errors", type=AttributeKey.Type.TYPE_DOUBLE),
                        op=ComparisonFilter.OP_GREATER_THAN,
                        value=AttributeValue(val_double=0),
                    )
                ),
            ]
        )
    )


def _session_row_expressions(fields: list[_FieldSpec], raw_groupby: list[str]) -> list[Expression]:
    """The bucket path's labels, counted as distinct session and user ids of v2 rows.

    `sum_session_errored_preaggr` holds every unhealthy session (errored, unhandled, crashed
    and abnormal, or any with errors), which is what the bucket path's
    `errored_preaggr + errored_set_count` adds up to, so the extraction code is shared.
    """
    kinds = {f.kind for f in fields}
    has_status_groupby = "session.status" in raw_groupby
    expressions: list[Expression] = []
    if has_status_groupby or kinds & {"session_count", "session_rate"}:
        expressions.append(_agg_expr(Function.FUNCTION_UNIQ, *_SESSION_ID_KEY, "sum_session_init"))
        expressions.append(
            _agg_expr(
                Function.FUNCTION_UNIQ,
                *_SESSION_ID_KEY,
                "sum_session_errored_preaggr",
                _unhealthy_filter(),
            )
        )
        for status in ("crashed", "abnormal", "unhandled"):
            expressions.append(
                _agg_expr(
                    Function.FUNCTION_UNIQ,
                    *_SESSION_ID_KEY,
                    f"sum_session_{status}",
                    _eq_filter("session.status", AttributeKey.Type.TYPE_STRING, status),
                )
            )
    if has_status_groupby or kinds & {"user_count", "user_rate"}:
        expressions.append(_agg_expr(Function.FUNCTION_UNIQ, *_USER_ID_KEY, "uniq_user_all"))
        expressions.append(
            _agg_expr(
                Function.FUNCTION_UNIQ, *_USER_ID_KEY, "uniq_user_errored", _unhealthy_filter()
            )
        )
        for status in ("crashed", "abnormal", "unhandled"):
            expressions.append(
                _agg_expr(
                    Function.FUNCTION_UNIQ,
                    *_USER_ID_KEY,
                    f"uniq_user_{status}",
                    _eq_filter("session.status", AttributeKey.Type.TYPE_STRING, status),
                )
            )
    return expressions


def _build_eap_timeseries_request(
    org_id: int,
    project_ids: Sequence[int],
    fields: list[_FieldSpec],
    raw_groupby: list[str],
    start: datetime,
    end: datetime,
    rollup: int,
    where: Sequence[object],
    session_rows: bool = False,
) -> TimeSeriesRequest:
    """Build a TimeSeriesRequest protobuf from explicit parameters.

    With `session_rows`, it reads sessions v2 rows instead of release health buckets."""
    start_timestamp = Timestamp()
    start_timestamp.FromDatetime(start)
    end_timestamp = Timestamp()
    end_timestamp.FromDatetime(end)

    kinds = {f.kind for f in fields}
    has_status_groupby = "session.status" in raw_groupby
    need_session_counts = not session_rows and bool(
        has_status_groupby or kinds & {"session_count", "session_rate"}
    )
    need_user_counts = not session_rows and bool(
        has_status_groupby or kinds & {"user_count", "user_rate"}
    )

    expressions: list[Expression] = (
        _session_row_expressions(fields, raw_groupby) if session_rows else []
    )

    if need_session_counts:
        for status in _SESSION_COUNT_STATUSES:
            label = f"sum_session_{status}"
            expressions.append(
                _agg_expr(
                    Function.FUNCTION_SUM,
                    "session_count",
                    AttributeKey.Type.TYPE_INT,
                    label,
                    _eq_filter("status", AttributeKey.Type.TYPE_STRING, status),
                )
            )
        expressions.append(
            _agg_expr(
                Function.FUNCTION_UNIQ,
                "errored_session_id_hash",
                AttributeKey.Type.TYPE_ARRAY,
                "errored_set_count",
            )
        )

    if need_user_counts:
        expressions.append(
            _agg_expr(
                Function.FUNCTION_UNIQ,
                "user_id_hash",
                AttributeKey.Type.TYPE_ARRAY,
                "uniq_user_all",
            )
        )
        for status in ("errored", "crashed", "abnormal", "unhandled"):
            label = f"uniq_user_{status}"
            expressions.append(
                _agg_expr(
                    Function.FUNCTION_UNIQ,
                    "user_id_hash",
                    AttributeKey.Type.TYPE_ARRAY,
                    label,
                    _eq_filter("status", AttributeKey.Type.TYPE_STRING, status),
                )
            )

    # Group-by translation
    group_by: list[AttributeKey] = []
    for gb in raw_groupby:
        eap = _groupby_attribute(gb)
        if eap:
            group_by.append(AttributeKey(name=eap[0], type=eap[1]))

    # Filter translation
    if session_rows:
        filters = _translate_session_row_where(where) or []
        filters.append(_session_rows_filter())
    else:
        filters = _translate_where(where)
    query_filter = None
    if filters:
        query_filter = (
            filters[0]
            if len(filters) == 1
            else TraceItemFilter(and_filter=AndFilter(filters=filters))
        )

    request = TimeSeriesRequest(
        meta=RequestMeta(
            organization_id=org_id,
            project_ids=list(project_ids),
            trace_item_type=TraceItemType.TRACE_ITEM_TYPE_USER_SESSION,
            start_timestamp=start_timestamp,
            end_timestamp=end_timestamp,
        ),
        expressions=expressions,
        granularity_secs=rollup,
        group_by=group_by,
    )
    if query_filter is not None:
        request.filter.CopyFrom(query_filter)

    return request


def _safe_rate(
    numerator: float | None, denominator: float | None, invert: bool = False
) -> float | None:
    """Compute a rate, returning None for division by zero."""
    if denominator is None or denominator == 0 or numerator is None:
        return None
    rate = numerator / denominator
    if invert:
        rate = 1.0 - rate
    if not math.isfinite(rate):
        return None
    return rate


def _extract(
    spec: _FieldSpec,
    label_data: dict[str, list[float]],
    n: int,
) -> tuple[list[float | None], float | None]:
    """Extract series and total for a non-status-grouped field."""
    zeros = [0.0] * n

    if spec.kind == "session_count":
        values = label_data.get("sum_session_init", zeros)
        result: list[float | None] = [int(v) for v in values]
        return result, int(sum(values))

    if spec.kind == "user_count":
        values = label_data.get("uniq_user_all", zeros)
        result_u: list[float | None] = [int(v) for v in values]
        return result_u, int(sum(values))

    if spec.kind == "session_rate":
        init_values = label_data.get("sum_session_init", zeros)
        if spec.status == "errored":
            preaggr = label_data.get("sum_session_errored_preaggr", zeros)
            eset = label_data.get("errored_set_count", zeros)
            status_values = [preaggr[i] + eset[i] for i in range(n)]
        else:
            status_values = label_data.get(f"sum_session_{spec.status}", zeros)
        series = [_safe_rate(status_values[i], init_values[i], spec.inverted) for i in range(n)]
        total = _safe_rate(sum(status_values), sum(init_values), spec.inverted)
        return series, total

    if spec.kind == "user_rate":
        all_values = label_data.get("uniq_user_all", zeros)
        status_values = label_data.get(f"uniq_user_{spec.status}", zeros)
        series = [_safe_rate(status_values[i], all_values[i], spec.inverted) for i in range(n)]
        total = _safe_rate(sum(status_values), sum(all_values), spec.inverted)
        return series, total

    fallback: list[float | None] = [0.0] * n
    return fallback, 0.0


def _extract_for_status(
    spec: _FieldSpec,
    status: str,
    label_data: dict[str, list[float]],
    n: int,
) -> tuple[list[float | None], float | None]:
    """Extract series/total for a field within a session.status group."""
    if spec.kind == "session_count":
        return _session_count_for_status(status, label_data, n)
    if spec.kind == "user_count":
        return _user_count_for_status(status, label_data, n)
    # Rates are not status-dependent
    return _extract(spec, label_data, n)


def _session_count_for_status(
    status: str,
    label_data: dict[str, list[float]],
    n: int,
) -> tuple[list[float | None], float | None]:
    """Get session count for a specific status."""
    zeros = [0.0] * n
    if status == "healthy":
        init = label_data.get("sum_session_init", zeros)
        errored_preaggr = label_data.get("sum_session_errored_preaggr", zeros)
        errored_set = label_data.get("errored_set_count", zeros)
        result: list[float | None] = [
            int(max(init[i] - errored_preaggr[i] - errored_set[i], 0)) for i in range(n)
        ]
        return result, sum(v for v in result if v is not None)

    if status == "errored":
        errored_preaggr = label_data.get("sum_session_errored_preaggr", zeros)
        errored_set = label_data.get("errored_set_count", zeros)
        crashed = label_data.get("sum_session_crashed", zeros)
        abnormal = label_data.get("sum_session_abnormal", zeros)
        result_e: list[float | None] = [
            int(max(errored_preaggr[i] + errored_set[i] - crashed[i] - abnormal[i], 0))
            for i in range(n)
        ]
        return result_e, sum(v for v in result_e if v is not None)

    key = f"sum_session_{status}"
    raw = label_data.get(key, zeros)
    result_s: list[float | None] = [int(v) for v in raw]
    return result_s, int(sum(raw))


def _user_count_for_status(
    status: str,
    label_data: dict[str, list[float]],
    n: int,
) -> tuple[list[float | None], float | None]:
    """Get user count for a specific status."""
    zeros = [0.0] * n
    if status == "healthy":
        all_users = label_data.get("uniq_user_all", zeros)
        errored = label_data.get("uniq_user_errored", zeros)
        result: list[float | None] = [int(max(all_users[i] - errored[i], 0)) for i in range(n)]
        return result, sum(v for v in result if v is not None)

    if status == "errored":
        errored = label_data.get("uniq_user_errored", zeros)
        crashed = label_data.get("uniq_user_crashed", zeros)
        abnormal = label_data.get("uniq_user_abnormal", zeros)
        result_e: list[float | None] = [
            int(max(errored[i] - crashed[i] - abnormal[i], 0)) for i in range(n)
        ]
        return result_e, sum(v for v in result_e if v is not None)

    key = f"uniq_user_{status}"
    raw = label_data.get(key, zeros)
    result_s: list[float | None] = [int(v) for v in raw]
    return result_s, int(sum(raw))


def _transform_eap_response(
    response: TimeSeriesResponse,
    fields: list[_FieldSpec],
    field_alias_map: dict[_FieldSpec, str],
    raw_groupby: list[str],
    start: datetime,
    end: datetime,
    rollup: int,
    include_totals: bool,
    include_series: bool,
) -> dict[str, object]:
    """Convert a TimeSeriesResponse into the final get_series output format."""
    start_ts = int(start.timestamp())
    end_ts = int(end.timestamp())
    intervals = [
        isoformat_z(start.fromtimestamp(ts, tz=start.tzinfo))
        for ts in range(start_ts, end_ts, rollup)
    ]
    num_buckets = len(intervals)
    has_status_groupby = "session.status" in raw_groupby

    # Collect timeseries data by (group_key, label)
    grouped: dict[frozenset[tuple[str, str]], dict[str, list[float]]] = {}

    for ts in response.result_timeseries:
        group_key = frozenset(ts.group_by_attributes.items())
        label = ts.label
        if group_key not in grouped:
            grouped[group_key] = {}

        values: list[float] = []
        for dp in ts.data_points:
            values.append(dp.data if dp.data_present else 0.0)
        while len(values) < num_buckets:
            values.append(0.0)
        grouped[group_key][label] = values[:num_buckets]

    result_groups: list[dict[str, object]] = []

    other_groupbys = [gb for gb in raw_groupby if gb != "session.status"]
    if not grouped and has_status_groupby and not other_groupbys:
        grouped[frozenset()] = {}

    for group_key, label_data in grouped.items():
        by: dict[str, str | int] = {}
        for attr_name, attr_value in group_key:
            out_key = _output_key(attr_name, raw_groupby)
            if out_key:
                by[out_key] = int(attr_value) if out_key == "project_id" else attr_value

        statuses = _SESSION_STATUSES if has_status_groupby else (None,)
        for status in statuses:
            series_data: dict[_FieldSpec, list[float | None]] = {}
            totals_data: dict[_FieldSpec, float | None] = {}
            for spec in fields:
                if status is not None:
                    s, t = _extract_for_status(spec, status, label_data, num_buckets)
                else:
                    s, t = _extract(spec, label_data, num_buckets)
                series_data[spec] = s
                totals_data[spec] = t

            group: dict[str, object] = {}
            if include_series:
                group["series"] = {
                    field_alias_map[spec]: [float(v) if v is not None else None for v in vals]
                    for spec, vals in series_data.items()
                }
            if include_totals:
                group["totals"] = {
                    field_alias_map[spec]: float(v) if v is not None else None
                    for spec, v in totals_data.items()
                }
            group["by"] = {**by, "session.status": status} if status is not None else by
            result_groups.append(group)

    return {
        "start": isoformat_z(start),
        "end": isoformat_z(end),
        "intervals": intervals,
        "groups": result_groups,
        "query": "",
    }


def is_session_metrics_query(metrics_query: DeprecatingMetricsQuery) -> bool:
    """Check if a DeprecatingMetricsQuery targets session metrics."""
    return any(field.metric_mri in _MRI_TO_FIELD for field in metrics_query.select)


def get_series_eap(
    metrics_query: DeprecatingMetricsQuery,
    org_id: int,
) -> dict[str, object] | None:
    """Query EAP for session data matching a metrics/data endpoint query.

    Returns the result in the same format as get_series() with field names
    matching the metric aliases, or None if the query can't be translated.
    """
    fields: list[_FieldSpec] = []
    field_alias_map: dict[_FieldSpec, str] = {}

    for field in metrics_query.select:
        spec = _MRI_TO_FIELD.get(field.metric_mri)
        if spec is None:
            return None
        if spec not in field_alias_map:
            fields.append(spec)
            field_alias_map[spec] = field.alias

    raw_groupby: list[str] = []
    if metrics_query.groupby:
        for gb in metrics_query.groupby:
            gb_name = gb.name if hasattr(gb, "name") else str(gb.field)
            if gb_name == "session.status":
                raw_groupby.append("session.status")
            elif gb_name in _GROUPBY_TO_EAP or _is_session_row_groupby(gb_name):
                raw_groupby.append(gb_name)
            else:
                return None
    project_ids = list(metrics_query.project_ids)
    where = list(metrics_query.where) if metrics_query.where else []
    # Grouping or filtering by a session attribute reads sessions v2 rows.
    session_rows = any(_is_session_row_groupby(gb) for gb in raw_groupby) or (
        _filters_session_attributes(where)
    )
    if session_rows and _translate_session_row_where(where) is None:
        return None
    rollup = metrics_query.granularity.granularity

    if metrics_query.start is None or metrics_query.end is None:
        return None

    start = metrics_query.start
    end = metrics_query.end

    request = _build_eap_timeseries_request(
        org_id=org_id,
        project_ids=project_ids,
        fields=fields,
        raw_groupby=raw_groupby,
        start=start,
        end=end,
        rollup=rollup,
        where=where,
        session_rows=session_rows,
    )
    responses = timeseries_rpc([request])
    assert len(responses) == 1

    return _transform_eap_response(
        response=responses[0],
        fields=fields,
        field_alias_map=field_alias_map,
        raw_groupby=raw_groupby,
        start=start,
        end=end,
        rollup=rollup,
        include_totals=metrics_query.include_totals,
        include_series=metrics_query.include_series,
    )


_FRESHNESS_BUFFER = timedelta(minutes=30)


def _safe_bucket_cutoff(intervals: list[str | datetime]) -> int:
    """Return the number of leading buckets old enough to compare."""
    cutoff = datetime.now(timezone.utc) - _FRESHNESS_BUFFER
    count = 0
    for ts in intervals:
        if isinstance(ts, str):
            bucket_time = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        else:
            bucket_time = ts
        if bucket_time >= cutoff:
            break
        count += 1
    return count


def _groups_match(
    control_groups: list[dict[str, object]],
    exp_groups: list[dict[str, object]],
    cutoff: int,
) -> bool:
    """Compare groups, only looking at the first ``cutoff`` series values."""
    if len(control_groups) != len(exp_groups):
        return False

    def _sort_key(g: dict[str, object]) -> list[tuple[str, str]]:
        by = cast("Mapping[str, object]", g.get("by", {}))
        return sorted((k, str(v)) for k, v in by.items())

    control_sorted = sorted(control_groups, key=_sort_key)
    exp_sorted = sorted(exp_groups, key=_sort_key)

    for cg, eg in zip(control_sorted, exp_sorted):
        if cg.get("by") != eg.get("by"):
            return False
        c_series = cast("Mapping[str, list[object]]", cg.get("series", {}))
        e_series = cast("Mapping[str, list[object]]", eg.get("series", {}))
        if c_series.keys() != e_series.keys():
            return False
        for field in c_series:
            if c_series[field][:cutoff] != e_series[field][:cutoff]:
                return False
    return True


def compare_get_series_results(control: dict[str, object], experimental: dict[str, object]) -> None:
    """Shadow-compare get_series results from legacy metrics and EAP."""
    control_groups = cast("list[dict[str, object]]", control.get("groups", []))
    exp_groups = cast("list[dict[str, object]]", experimental.get("groups", []))
    intervals = cast("list[str | datetime]", control.get("intervals", []))
    is_null = len(exp_groups) == 0

    cutoff = _safe_bucket_cutoff(intervals)
    if cutoff == 0:
        metrics.incr(
            "eap_sessions.get_series_compare",
            tags={"match": "skipped", "is_null_result": str(is_null)},
            sample_rate=1.0,
        )
        return

    match = _groups_match(control_groups, exp_groups, cutoff)

    if not match:
        logger.warning(
            "eap_sessions.get_series_mismatch",
            extra={
                "control_groups": control_groups,
                "eap_groups": exp_groups,
                "cutoff": cutoff,
                "total_buckets": len(intervals),
            },
        )

    metrics.incr(
        "eap_sessions.get_series_compare",
        tags={
            "match": str(match),
            "is_null_result": str(is_null),
        },
        sample_rate=1.0,
    )
