"""Reads of sessions v2: lists of sessions with their latest state, and a session's telemetry.

A session is a short series of EAP rows sharing `sentry.session_id` (Relay writes one per
update). Lists group by session id and take the state of the row with the highest
`session.sequence`. Like Conversations, a list is two queries: one finds the page of session
ids that match, the next reads those sessions whole.
"""

from __future__ import annotations

import logging
import uuid
from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, Literal, TypedDict

from google.protobuf.timestamp_pb2 import Timestamp
from sentry_protos.snuba.v1.endpoint_trace_items_pb2 import ExportTraceItemsRequest
from sentry_protos.snuba.v1.request_common_pb2 import RequestMeta, TraceItemType
from sentry_protos.snuba.v1.trace_item_attribute_pb2 import AttributeKey, AttributeValue, StrArray
from sentry_protos.snuba.v1.trace_item_filter_pb2 import ComparisonFilter, TraceItemFilter
from sentry_protos.snuba.v1.trace_item_pb2 import TraceItem

from sentry.search.eap.occurrences.query_utils import build_escaped_term_filter
from sentry.search.eap.rpc_utils import anyvalue_to_python
from sentry.search.eap.sessions.attributes import UNHEALTHY_SESSION_STATUSES
from sentry.search.eap.sessions.classifiers import (
    CLASSIFIER_NAME,
    CLASSIFIER_SUMMARY_ATTRIBUTES,
)
from sentry.search.eap.types import FieldsACL, SearchResolverConfig
from sentry.search.events.types import SnubaParams
from sentry.sessions_v2.marker_evaluation import fetch_session_marker_hits
from sentry.snuba.occurrences_rpc import Occurrences
from sentry.snuba.referrer import Referrer
from sentry.snuba.sessions_rpc import Sessions
from sentry.snuba.spans_rpc import Spans
from sentry.utils import json
from sentry.utils.eap import item_id_to_hex
from sentry.utils.snuba_rpc import export_logs_rpc

logger = logging.getLogger(__name__)

# Sort keys of the list endpoints, to the aggregate each orders by.
SESSION_SORTS: dict[str, str] = {
    "started": "min(session.started)",
    "lastSeen": "max(session.timestamp)",
    "duration": "max(session.duration)",
    "errors": "max(session.errors)",
}
DEFAULT_SESSION_SORT = "-started"

# Statuses in the order they override each other; a session's status is its newest row's, but
# a session that ever crashed stays crashed even when an `exited` row arrives later.
_STATUS_PRECEDENCE = ("crashed", "abnormal", "unhandled", "errored", "exited", "ok")

_SESSION_ATTRIBUTE_COLUMNS = {
    "release": "release",
    "environment": "environment",
    "lifecycle": "session.lifecycle",
    "endReason": "session.end_reason",
    "replayId": "replay_id",
    "sdkName": "sentry.sdk.name",
    "osName": "os.name",
    "browserName": "browser.name",
    "country": "user.geo.country_code",
    "mcpSessionId": "mcp.session.id",
    "mcpClientName": "mcp.client.name",
    "mcpClientVersion": "mcp.client.version",
    "parentId": "session.parent_id",
}
_USER_COLUMNS = {
    "id": "user.id",
    "email": "user.email",
    "username": "user.name",
}

_LIST_CONFIG = SearchResolverConfig(
    auto_fields=False,
    disable_aggregate_extrapolation=True,
    fields_acl=FieldsACL(functions={"last", "first", "collect_unique"}),
)

SessionStatus = Literal["ok", "exited", "errored", "crashed", "abnormal", "unhandled"]


class SessionUser(TypedDict):
    id: str | None
    email: str | None
    username: str | None


class SessionAttributes(TypedDict):
    release: str | None
    environment: str | None
    lifecycle: str | None
    endReason: str | None
    replayId: str | None
    sdkName: str | None
    osName: str | None
    browserName: str | None
    country: str | None
    mcpSessionId: str | None
    mcpClientName: str | None
    mcpClientVersion: str | None
    parentId: str | None


class SessionRow(SessionAttributes):
    sessionId: str
    projectId: int | None
    status: SessionStatus | str
    healthy: bool
    errors: int
    startedAt: str | None
    lastSeenAt: str | None
    duration: float | None
    user: SessionUser | None
    errorEventCount: int
    issueIds: list[int]
    conversationIds: list[str]
    flags: dict[str, Any]
    # Ids of the health markers the session matched: defaults (`crashed`, ...), saved markers
    # (numeric ids as strings) and enabled classifiers (`classifier:<attribute>`).
    markers: list[str]
    # The classifiers' verdicts about the session's conversations, newest first.
    classifiers: list[SessionVerdict]


def normalize_session_id(value: str) -> str | None:
    """The dashed form of a session id, or None when it is not a UUID."""
    try:
        return str(uuid.UUID(value))
    except (ValueError, AttributeError, TypeError):
        return None


def session_status(statuses: Sequence[str | None], latest: str | None) -> str:
    """A session's status: the worst it ever had, else its latest."""
    seen = {status for status in statuses if status}
    for status in _STATUS_PRECEDENCE[:4]:
        if status in seen:
            return status
    return latest or "ok"


def is_healthy(status: str, errors: int) -> bool:
    return status not in UNHEALTHY_SESSION_STATUSES and errors == 0


def _iso(seconds: Any) -> str | None:
    if seconds in (None, ""):
        return None
    try:
        return datetime.fromtimestamp(float(seconds), UTC).isoformat()
    except (TypeError, ValueError, OverflowError):
        return None


def _str_or_none(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def fetch_session_ids(
    snuba_params: SnubaParams,
    query: str,
    sort: str,
    offset: int,
    limit: int,
) -> list[str]:
    """One page of the ids of sessions with a row matching `query`, sorted by `sort`."""
    descending = sort.startswith("-")
    sort_column = SESSION_SORTS[sort.removeprefix("-")]
    results = Sessions.run_table_query(
        params=snuba_params,
        query_string=query,
        selected_columns=["session.id", sort_column],
        orderby=[("-" if descending else "") + sort_column, "session.id"],
        offset=offset,
        limit=limit,
        referrer=Referrer.API_SESSIONS_V2_LIST_IDS.value,
        config=_LIST_CONFIG,
        sampling_mode="HIGHEST_ACCURACY",
    )
    return [
        session_id
        for row in results.get("data", [])
        if (session_id := normalize_session_id(row.get("session.id") or ""))
    ]


def fetch_sessions(
    snuba_params: SnubaParams,
    session_ids: Sequence[str],
    flag_keys: Sequence[str] = (),
) -> list[SessionRow]:
    """The sessions with these ids, whole, in the order given, with their errors and
    conversations. Sessions with no rows in range are left out."""
    if not session_ids:
        return []

    latest = "session.sequence"
    attribute_columns = {
        name: f"last({column},{latest})" for name, column in _SESSION_ATTRIBUTE_COLUMNS.items()
    }
    user_columns = {name: f"last({column},{latest})" for name, column in _USER_COLUMNS.items()}
    flag_columns = {key: f"last(flags.{key},{latest})" for key in flag_keys}
    columns = [
        "session.id",
        "min(project_id)",
        f"last(session.status,{latest})",
        "collect_unique(session.status)",
        "max(session.errors)",
        "min(session.started)",
        "max(session.timestamp)",
        "max(session.duration)",
        *attribute_columns.values(),
        *user_columns.values(),
        *flag_columns.values(),
    ]
    results = Sessions.run_table_query(
        params=snuba_params,
        query_string=build_escaped_term_filter("session.id", list(session_ids)),
        selected_columns=columns,
        orderby=None,
        offset=0,
        limit=len(session_ids),
        referrer=Referrer.API_SESSIONS_V2_LIST.value,
        config=_LIST_CONFIG,
        sampling_mode="HIGHEST_ACCURACY",
    )
    errors_by_session = fetch_session_errors(snuba_params, session_ids)
    conversations_by_session = fetch_session_conversations(snuba_params, session_ids)

    rows: dict[str, SessionRow] = {}
    for row in results.get("data", []):
        session_id = normalize_session_id(row.get("session.id") or "")
        if session_id is None:
            continue
        errors = int(row.get("max(session.errors)") or 0)
        status = session_status(
            row.get("collect_unique(session.status)") or [],
            _str_or_none(row.get(f"last(session.status,{latest})")),
        )
        user: SessionUser = {
            "id": _str_or_none(row.get(user_columns["id"])),
            "email": _str_or_none(row.get(user_columns["email"])),
            "username": _str_or_none(row.get(user_columns["username"])),
        }
        project_id = row.get("min(project_id)")
        error_events = errors_by_session.get(session_id, {"count": 0, "issueIds": []})
        session: SessionRow = {
            "sessionId": session_id,
            "projectId": int(project_id) if project_id is not None else None,
            "status": status,
            "healthy": is_healthy(status, errors),
            "errors": errors,
            "startedAt": _iso(row.get("min(session.started)")),
            "lastSeenAt": _iso(row.get("max(session.timestamp)")),
            "duration": (
                float(row["max(session.duration)"])
                if row.get("max(session.duration)") is not None
                else None
            ),
            "user": user if any(user.values()) else None,
            "errorEventCount": error_events["count"],
            "issueIds": error_events["issueIds"],
            "conversationIds": conversations_by_session.get(session_id, []),
            "markers": [],
            "classifiers": [],
            "flags": {
                key: row.get(column)
                for key, column in flag_columns.items()
                if row.get(column) not in (None, "")
            },
            "release": None,
            "environment": None,
            "lifecycle": None,
            "endReason": None,
            "replayId": None,
            "sdkName": None,
            "osName": None,
            "browserName": None,
            "country": None,
            "mcpSessionId": None,
            "mcpClientName": None,
            "mcpClientVersion": None,
            "parentId": None,
        }
        for name, column in attribute_columns.items():
            session[name] = _str_or_none(row.get(column))  # type: ignore[literal-required]
        rows[session_id] = session

    if rows:
        try:
            hits = fetch_session_marker_hits(
                snuba_params,
                list(rows),
                {session_id: session["projectId"] for session_id, session in rows.items()},
            )
        except Exception:
            # Sessions are still useful without their markers.
            logger.exception("sessions_v2.fetch_session_markers_failed")
            hits = {}
        for session_id, session in rows.items():
            session["markers"] = hits.get(session_id, [])
        verdicts = fetch_session_verdicts(snuba_params, list(rows))
        for session_id, session in rows.items():
            session["classifiers"] = verdicts.get(session_id, [])

    return [rows[session_id] for session_id in session_ids if session_id in rows]


class SessionVerdict(TypedDict):
    """A classifier's verdict about one of the session's conversations."""

    attribute: str
    label: str
    matched: bool
    probability: float | None
    threshold: float | None
    # `negative` (the session went badly) or `positive` (it went well, e.g. praise).
    polarity: str
    # `seer`, or `local-rules` for local development's rule-based stand-ins.
    model: str | None
    conversationId: str | None
    traceId: str | None
    spanId: str | None
    timestamp: str | None
    # `{"kind": "message", "role", "excerpt"}`, `{"kind": "tool_calls", "calls": [...]}` or
    # `{"kind": "conversation"}`.
    evidence: dict[str, Any] | None


_VERDICT_COLUMNS = {
    "attribute": "classifier.name",
    "label": "classifier.label",
    "matched": "classifier.matched",
    "probability": "tags[classifier.probability,number]",
    "threshold": "tags[classifier.threshold,number]",
    "polarity": "classifier.polarity",
    "model": "classifier.model",
    "evidence": "classifier.evidence",
    "spanId": "classifier.span_id",
    "conversationId": "gen_ai.conversation.id",
}


def _float_or_none(value: Any) -> float | None:
    try:
        return float(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _evidence(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = json.loads(value)
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) else None


def serialize_verdict(row: dict[str, Any], columns: dict[str, str]) -> SessionVerdict | None:
    """A verdict from a verdict row's columns (by `columns`' keys), or None when it is none."""
    attribute = _str_or_none(row.get(columns["attribute"]))
    if attribute is None:
        return None
    return {
        "attribute": attribute,
        "label": _str_or_none(row.get(columns["label"])) or attribute,
        "matched": row.get(columns["matched"]) in ("true", True),
        "probability": _float_or_none(row.get(columns["probability"])),
        "threshold": _float_or_none(row.get(columns["threshold"])),
        "polarity": _str_or_none(row.get(columns["polarity"])) or "negative",
        "model": _str_or_none(row.get(columns["model"])),
        "conversationId": _str_or_none(row.get(columns["conversationId"])),
        "traceId": _str_or_none(row.get(columns.get("traceId", "trace"))),
        "spanId": _str_or_none(row.get(columns["spanId"])),
        "timestamp": _str_or_none(row.get(columns.get("timestamp", "timestamp"))),
        "evidence": _evidence(row.get(columns["evidence"])),
    }


def fetch_session_verdicts(
    snuba_params: SnubaParams, session_ids: Sequence[str], limit_per_session: int = 20
) -> dict[str, list[SessionVerdict]]:
    """The classifier verdicts about each session, newest first: one per classifier and
    conversation, the newest when a conversation was classified again."""
    if not session_ids:
        return {}
    try:
        results = Sessions.run_table_query(
            params=snuba_params,
            query_string=f"{build_escaped_term_filter('session.id', list(session_ids))} "
            "has:classifier.name",
            selected_columns=["session.id", "timestamp", "trace", *_VERDICT_COLUMNS.values()],
            orderby=["-timestamp"],
            offset=0,
            limit=len(session_ids) * limit_per_session,
            referrer=Referrer.API_SESSIONS_V2_LIST_CLASSIFIERS.value,
            config=SearchResolverConfig(auto_fields=False),
            sampling_mode="HIGHEST_ACCURACY",
        )
    except Exception:
        # Sessions are still useful without their verdicts.
        logger.exception("sessions_v2.fetch_session_verdicts_failed")
        return {}

    out: dict[str, list[SessionVerdict]] = defaultdict(list)
    seen: set[tuple[str, str, str | None]] = set()
    for row in results.get("data", []):
        session_id = normalize_session_id(row.get("session.id") or "")
        verdict = serialize_verdict(row, _VERDICT_COLUMNS)
        if session_id is None or verdict is None:
            continue
        key = (session_id, verdict["attribute"], verdict["conversationId"])
        if key in seen:
            continue
        seen.add(key)
        out[session_id].append(verdict)
    return dict(out)


class _ErrorSummary(TypedDict):
    count: int
    issueIds: list[int]


def fetch_session_errors(
    snuba_params: SnubaParams, session_ids: Sequence[str]
) -> dict[str, _ErrorSummary]:
    """Error events and the issues they are in, per session, from the occurrences dataset."""
    try:
        results = Occurrences.run_table_query(
            params=snuba_params,
            query_string=build_escaped_term_filter("session.id", list(session_ids)),
            selected_columns=["session.id", "group_id", "count()"],
            orderby=None,
            offset=0,
            limit=len(session_ids) * 50,
            referrer=Referrer.API_SESSIONS_V2_LIST_ERRORS.value,
            config=SearchResolverConfig(disable_aggregate_extrapolation=True),
            sampling_mode="HIGHEST_ACCURACY",
        )
    except Exception:
        # Sessions are still useful without their errors.
        logger.exception("sessions_v2.fetch_session_errors_failed")
        return {}

    counts: dict[str, int] = defaultdict(int)
    issue_ids: dict[str, set[int]] = defaultdict(set)
    for row in results.get("data", []):
        session_id = normalize_session_id(row.get("session.id") or "")
        if session_id is None:
            continue
        counts[session_id] += int(row.get("count()") or 0)
        if row.get("group_id") not in (None, ""):
            issue_ids[session_id].add(int(row["group_id"]))
    return {
        session_id: {"count": count, "issueIds": sorted(issue_ids[session_id])}
        for session_id, count in counts.items()
    }


def fetch_session_conversations(
    snuba_params: SnubaParams, session_ids: Sequence[str]
) -> dict[str, list[str]]:
    """The AI conversations whose spans carry each session's id."""
    try:
        results = Spans.run_table_query(
            params=snuba_params,
            query_string=f"{_session_id_filter(session_ids)} has:gen_ai.conversation.id",
            selected_columns=["sentry.session_id", "gen_ai.conversation.id", "count()"],
            orderby=None,
            offset=0,
            limit=len(session_ids) * 20,
            referrer=Referrer.API_SESSIONS_V2_LIST_CONVERSATIONS.value,
            config=SearchResolverConfig(
                disable_aggregate_extrapolation=True,
                fields_acl=FieldsACL(attributes={"sentry.session_id"}),
            ),
            sampling_mode="HIGHEST_ACCURACY",
        )
    except Exception:
        logger.exception("sessions_v2.fetch_session_conversations_failed")
        return {}

    out: dict[str, set[str]] = defaultdict(set)
    for row in results.get("data", []):
        session_id = normalize_session_id(row.get("sentry.session_id") or "")
        conversation_id = row.get("gen_ai.conversation.id")
        if session_id and conversation_id:
            out[session_id].add(conversation_id)
    return {session_id: sorted(ids) for session_id, ids in out.items()}


def _session_id_filter(session_ids: Sequence[str]) -> str:
    # EAP's session_id column holds the dashed form; Snuba compares it as a string.
    return build_escaped_term_filter("sentry.session_id", list(session_ids))


# Telemetry of one session.

TelemetryKind = Literal[
    "session", "span", "log", "metric", "error", "classifier", "enrichment", "other"
]

_ITEM_TYPE_TO_KIND: dict[int, TelemetryKind] = {
    TraceItemType.TRACE_ITEM_TYPE_USER_SESSION: "session",
    TraceItemType.TRACE_ITEM_TYPE_SPAN: "span",
    TraceItemType.TRACE_ITEM_TYPE_LOG: "log",
    TraceItemType.TRACE_ITEM_TYPE_METRIC: "metric",
    TraceItemType.TRACE_ITEM_TYPE_OCCURRENCE: "error",
    TraceItemType.TRACE_ITEM_TYPE_ENRICHMENT_ATTRIBUTES: "enrichment",
}
TELEMETRY_KINDS: tuple[TelemetryKind, ...] = (
    "session",
    "span",
    "log",
    "metric",
    "error",
    "classifier",
    "enrichment",
)
# A few readable fields per kind, so a timeline does not need every attribute.
_SUMMARY_ATTRIBUTES: dict[TelemetryKind, tuple[str, ...]] = {
    "session": ("session.status", "session.errors", "session.sequence", "session.end_reason"),
    # A classifier's verdict about the session: a session item with `classifier.name`, see
    # `sentry.telemetry_classifiers.sessions`.
    "classifier": CLASSIFIER_SUMMARY_ATTRIBUTES,
    "span": (
        "sentry.op",
        "sentry.description",
        "sentry.raw_description",
        "sentry.transaction",
        "sentry.status",
        "sentry.duration_ms",
        "sentry.is_segment",
        "gen_ai.conversation.id",
        "gen_ai.operation.type",
        "gen_ai.tool.name",
    ),
    "log": ("sentry.body", "sentry.severity_text"),
    "metric": ("sentry.metric_name", "sentry.metric_type", "sentry.value"),
    "error": ("title", "level", "group_id", "culprit", "transaction"),
    "enrichment": ("gen_ai.conversation.id",),
    "other": (),
}


class TelemetryItem(TypedDict):
    kind: TelemetryKind
    itemId: str
    projectId: int
    traceId: str
    timestamp: str
    summary: dict[str, Any]
    attributes: dict[str, Any] | None


class SessionTelemetry(TypedDict):
    sessionId: str
    items: list[TelemetryItem]
    counts: dict[str, int]
    traceIds: list[str]
    conversationIds: list[str]
    replayIds: list[str]
    issueIds: list[int]
    truncated: bool


def _timestamp(value: datetime) -> Timestamp:
    timestamp = Timestamp()
    timestamp.FromDatetime(value)
    return timestamp


def _item_attributes(item: TraceItem) -> dict[str, Any]:
    return {
        key: anyvalue_to_python(value)
        for key, value in item.attributes.items()
        if not key.startswith("sentry._internal")
    }


def _kind(item: TraceItem) -> TelemetryKind:
    kind = _ITEM_TYPE_TO_KIND.get(item.item_type, "other")
    if kind == "session" and CLASSIFIER_NAME in item.attributes:
        return "classifier"
    return kind


def _serialize_telemetry_item(item: TraceItem, include_attributes: bool) -> TelemetryItem:
    kind = _kind(item)
    attributes = _item_attributes(item)
    timestamp = item.timestamp.ToDatetime(tzinfo=UTC)
    start_precise = attributes.get("sentry.start_timestamp_precise")
    precise = start_precise or attributes.get("sentry.timestamp_precise")
    if isinstance(precise, (int, float)) and precise > 0:
        if start_precise:
            # Span start timestamps are seconds since the epoch.
            timestamp = datetime.fromtimestamp(precise, UTC)
        else:
            # Other precise timestamps are nanoseconds since the epoch.
            timestamp = datetime.fromtimestamp(precise / 1e9, UTC)
    summary = {
        key.removeprefix("sentry."): attributes[key]
        for key in _SUMMARY_ATTRIBUTES[kind]
        if key in attributes
    }
    if kind == "error":
        summary = {
            key.removeprefix("attr[").removesuffix("]"): value for key, value in summary.items()
        }
    return {
        "kind": kind,
        "itemId": item_id_to_hex(item.item_id),
        "projectId": item.project_id,
        "traceId": item.trace_id,
        "timestamp": timestamp.isoformat(),
        "summary": summary,
        "attributes": attributes if include_attributes else None,
    }


def fetch_session_telemetry(
    snuba_params: SnubaParams,
    session_id: str,
    kinds: Sequence[TelemetryKind] = TELEMETRY_KINDS,
    limit: int = 1000,
    include_attributes: bool = False,
) -> SessionTelemetry:
    """Every item carrying the session's id, of every item type, oldest first.

    One export RPC with no item type reads spans, logs, metrics, errors, enrichment rows and
    the session's own rows together; `limit` caps how many come back.
    """
    organization = snuba_params.organization
    assert organization is not None
    assert snuba_params.start is not None and snuba_params.end is not None

    items: list[TraceItem] = []
    page_token = None
    while len(items) < limit:
        request = ExportTraceItemsRequest(
            meta=RequestMeta(
                organization_id=organization.id,
                project_ids=snuba_params.project_ids,
                referrer=Referrer.API_SESSIONS_V2_TELEMETRY.value,
                start_timestamp=_timestamp(snuba_params.start),
                end_timestamp=_timestamp(snuba_params.end),
                trace_item_type=TraceItemType.TRACE_ITEM_TYPE_UNSPECIFIED,
            ),
            limit=min(limit - len(items), 1000),
            filter=TraceItemFilter(
                comparison_filter=ComparisonFilter(
                    key=AttributeKey(name="sentry.session_id", type=AttributeKey.TYPE_STRING),
                    op=ComparisonFilter.OP_IN,
                    value=AttributeValue(val_str_array=StrArray(values=[session_id])),
                )
            ),
        )
        if page_token is not None:
            request.page_token.CopyFrom(page_token)
        response = export_logs_rpc(request)
        items.extend(response.trace_items)
        if (
            not response.trace_items
            or not response.HasField("page_token")
            or response.page_token.end_pagination
        ):
            page_token = None
            break
        page_token = response.page_token
    truncated = page_token is not None and len(items) >= limit

    wanted = set(kinds)
    serialized = [
        _serialize_telemetry_item(item, include_attributes)
        for item in items
        if _kind(item) in wanted
    ]
    serialized.sort(key=lambda item: (item["timestamp"], item["kind"]))

    counts: dict[str, int] = {kind: 0 for kind in kinds}
    trace_ids: set[str] = set()
    conversation_ids: set[str] = set()
    replay_ids: set[str] = set()
    issue_ids: set[int] = set()
    for item, entry in zip(items, map(_item_attributes, items)):
        kind = _kind(item)
        if kind not in wanted:
            continue
        counts[kind] = counts.get(kind, 0) + 1
        if kind not in ("session", "classifier", "enrichment") and item.trace_id:
            trace_ids.add(item.trace_id)
        if conversation_id := entry.get("gen_ai.conversation.id"):
            conversation_ids.add(str(conversation_id))
        for replay_key in ("replay_id", "sentry.replay_id", "attr[replay_id]"):
            if replay_id := entry.get(replay_key):
                replay_ids.add(str(replay_id))
        # EAP returns integer attributes as doubles, so group_id arrives as 7.0.
        group_id = entry.get("group_id")
        if kind == "error" and isinstance(group_id, (int, float)) and group_id > 0:
            issue_ids.add(int(group_id))

    return {
        "sessionId": session_id,
        "items": serialized,
        "counts": counts,
        "traceIds": sorted(trace_ids),
        "conversationIds": sorted(conversation_ids),
        "replayIds": sorted(replay_ids),
        "issueIds": sorted(issue_ids),
        "truncated": truncated,
    }


def flag_keys_from_query(query: str) -> list[str]:
    """`flags.<key>` names in a query, so the list returns those flags' values."""
    keys = []
    for token in query.replace("(", " ").replace(")", " ").split():
        token = token.lstrip("!")
        if token.startswith("flags.") and ":" in token:
            keys.append(token.split(":", 1)[0].removeprefix("flags."))
    return sorted(set(keys))
