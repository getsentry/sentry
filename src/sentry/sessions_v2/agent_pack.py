"""The AI agent health pack: preset health markers, classifiers, monitors and a dashboard for AI
agent and MCP sessions, enabled per project in one click.

Two parts:

- **Agent session summaries.** Once an agent session (a conversation, or an MCP client's
  connection) has been quiet for `COOLDOWN`, its spans are summed into one more row of the
  session (`agent.summary`, see `sentry.search.eap.sessions.agent`): tool calls, tool errors and
  their rate, loops (the same tool with the same arguments called again and again), retries (a
  tool called again right after it failed), tool latency, LLM calls, tokens and cost, the model
  and the tools. The row copies the session's own attributes (release, user, MCP client,
  account), like a classifier verdict, so `agent.tool_errors:>0 mcp.client.name:cursor` matches
  on one row and every number groups by model, MCP client or account.
- **The pack.** `enable_pack` creates, for one project, what the pack is made of, from Sentry's
  own building blocks: the conversation classifiers (not helpful, frustrated, refused, repeated
  tool failures), health markers on the summaries (tool failures, loops, retries, expensive
  sessions), session health monitors (anomaly alerts on the not-helpful rate and on healthy
  sessions per model, a threshold alert on tool failures per MCP client) and a dashboard of
  session rates (healthy, not helpful) and tool, model and MCP client spans. What it created is kept in a project option, so disabling
  removes exactly that and nothing a person made.
"""

from __future__ import annotations

import logging
import uuid
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, TypedDict, cast

from django.db import router, transaction
from django.utils import timezone
from google.protobuf.timestamp_pb2 import Timestamp
from sentry_protos.snuba.v1.endpoint_trace_items_pb2 import ExportTraceItemsRequest
from sentry_protos.snuba.v1.request_common_pb2 import RequestMeta, TraceItemType
from sentry_protos.snuba.v1.trace_item_attribute_pb2 import AttributeKey, AttributeValue
from sentry_protos.snuba.v1.trace_item_filter_pb2 import ComparisonFilter, TraceItemFilter

from sentry import quotas
from sentry.constants import SESSION_ITEM_DATA_CATEGORY, DataCategory, ObjectStatus
from sentry.deletions.models.scheduleddeletion import CellScheduledDeletion
from sentry.models.dashboard import Dashboard, DashboardProject
from sentry.models.dashboard_widget import (
    DashboardWidget,
    DashboardWidgetDisplayTypes,
    DashboardWidgetQuery,
    DashboardWidgetTypes,
)
from sentry.models.project import Project
from sentry.search.eap.occurrences.query_utils import build_escaped_term_filter
from sentry.search.eap.rpc_utils import anyvalue_to_python
from sentry.search.eap.sessions.agent import AGENT_SUMMARY
from sentry.search.eap.types import SearchResolverConfig
from sentry.search.events.types import SnubaParams
from sentry.sessions_v2.models import HealthMarker, HealthMarkerKind
from sentry.snuba.referrer import Referrer
from sentry.snuba.spans_rpc import Spans
from sentry.telemetry_classifiers.eap.producer import (
    EnrichmentAttributeValue,
    produce_enrichment_attributes,
)
from sentry.telemetry_classifiers.models import TelemetryClassifier
from sentry.telemetry_classifiers.prebuilt import PREBUILT_CLASSIFIERS
from sentry.telemetry_classifiers.types import Dataset, TelemetryClassifierStatus
from sentry.utils import metrics
from sentry.utils.snuba_rpc import export_logs_rpc
from sentry.workflow_engine.models import DataConditionGroup, Detector
from sentry.workflow_engine.models.data_condition import Condition, DataCondition
from sentry.workflow_engine.types import DetectorPriorityLevel, DetectorType

logger = logging.getLogger(__name__)

# The project option holding what the pack created: {"enabled": bool, "markers": [...], ...}.
PACK_OPTION = "sentry:agent-health-pack"

# An agent session is summed up once it has been quiet this long, like the classifiers.
COOLDOWN = timedelta(minutes=20)
# Each run looks at sessions that went quiet in this window, so consecutive runs overlap.
SELECT_WINDOW = timedelta(minutes=15)
# Sessions summed up per project per run, the most recently quiet first.
MAX_SESSIONS_PER_RUN = 500
# Spans read per session.
MAX_SPANS = 2000
# The same tool with the same arguments this many times in a row is a loop.
LOOP_REPEATS = 3

# The spans of an agent session that count: tool calls, model calls and MCP requests.
AGENT_SPANS_QUERY = "(has:gen_ai.operation.type OR span.op:mcp.server)"
_SPAN_COLUMNS = [
    "session.id",
    "trace",
    "timestamp",
    "precise.start_ts",
    "span.op",
    "span.status",
    "span.duration",
    "gen_ai.operation.type",
    "gen_ai.tool.name",
    "mcp.tool.name",
    "mcp.method.name",
    "gen_ai.tool.call.arguments",
    "gen_ai.request.model",
    "tags[gen_ai.usage.input_tokens,number]",
    "tags[gen_ai.usage.output_tokens,number]",
    "tags[gen_ai.usage.total_tokens,number]",
    "tags[gen_ai.cost.total_tokens,number]",
    "gen_ai.conversation.id",
]
_SPAN_CONFIG = SearchResolverConfig(auto_fields=False)
_OK_STATUSES = frozenset({"", "ok", "unknown"})

# Session attributes a summary row never copies: the session's status and how it ended are what
# its own rows say.
_NOT_COPIED = frozenset(
    {
        "session.status",
        "session.init",
        "session.end_reason",
        "session.sequence",
        "session.abnormal_mechanism",
        "session.errors",
    }
)
_SESSION_LOOKBACK = timedelta(days=8)
_MAX_SESSION_ROWS = 200


# Summing up a session.


@dataclass
class AgentSummary:
    tool_calls: int = 0
    tool_errors: int = 0
    tool_max_repeats: int = 0
    tool_retries: int = 0
    tool_duration_max: float = 0.0
    tool_duration_total: float = 0.0
    llm_calls: int = 0
    input_tokens: float = 0.0
    output_tokens: float = 0.0
    total_tokens: float = 0.0
    cost: float = 0.0
    models: Counter[str] = field(default_factory=Counter)
    tools: Counter[str] = field(default_factory=Counter)
    conversation_id: str | None = None

    def attributes(self) -> dict[str, EnrichmentAttributeValue]:
        out: dict[str, EnrichmentAttributeValue] = {
            AGENT_SUMMARY: "true",
            "agent.tool_calls": float(self.tool_calls),
            "agent.tool_errors": float(self.tool_errors),
            "agent.tool_error_rate": (
                self.tool_errors / self.tool_calls if self.tool_calls else 0.0
            ),
            "agent.tool_max_repeats": float(self.tool_max_repeats),
            "agent.tool_retries": float(self.tool_retries),
            "agent.tool_duration_max": round(self.tool_duration_max, 3),
            "agent.tool_duration_avg": (
                round(self.tool_duration_total / self.tool_calls, 3) if self.tool_calls else 0.0
            ),
            "agent.llm_calls": float(self.llm_calls),
            "agent.input_tokens": self.input_tokens,
            "agent.output_tokens": self.output_tokens,
            "agent.total_tokens": self.total_tokens or self.input_tokens + self.output_tokens,
            "agent.cost": round(self.cost, 8),
        }
        if self.tools:
            out["agent.tools"] = ",".join(name for name, _ in self.tools.most_common(20))[:500]
        if self.models:
            # The model the session used most: the one a "per model" split puts it under.
            # `agent.model` is only on this row, so a split by it reads the session's rows.
            model = self.models.most_common(1)[0][0]
            out["agent.model"] = model
            out["gen_ai.request.model"] = model
        if self.conversation_id:
            out["gen_ai.conversation.id"] = self.conversation_id
        return out


def _number(value: Any) -> float:
    try:
        return float(value) if value not in (None, "") else 0.0
    except (TypeError, ValueError):
        return 0.0


def is_tool_call(span: Mapping[str, Any]) -> bool:
    if span.get("gen_ai.operation.type") == "tool":
        return True
    return span.get("span.op") == "mcp.server" and span.get("mcp.method.name") == "tools/call"


def summarize_spans(spans: Sequence[Mapping[str, Any]]) -> AgentSummary:
    """An agent session's numbers, from its spans oldest first. Pure: no queries."""
    summary = AgentSummary()
    previous_call: tuple[str, str] | None = None
    repeats = 0
    last_failed: dict[str, bool] = {}
    previous_tool: str | None = None
    for span in spans:
        if summary.conversation_id is None and span.get("gen_ai.conversation.id"):
            summary.conversation_id = str(span["gen_ai.conversation.id"])
        if is_tool_call(span):
            name = str(span.get("gen_ai.tool.name") or span.get("mcp.tool.name") or "unknown")
            failed = str(span.get("span.status") or "").lower() not in _OK_STATUSES
            duration = _number(span.get("span.duration"))
            summary.tool_calls += 1
            summary.tool_errors += int(failed)
            summary.tool_duration_total += duration
            summary.tool_duration_max = max(summary.tool_duration_max, duration)
            summary.tools[name] += 1
            if previous_tool == name and last_failed.get(name):
                summary.tool_retries += 1
            call = (name, str(span.get("gen_ai.tool.call.arguments") or ""))
            repeats = repeats + 1 if call == previous_call else 1
            summary.tool_max_repeats = max(summary.tool_max_repeats, repeats)
            previous_call = call
            previous_tool = name
            last_failed[name] = failed
            continue
        if span.get("gen_ai.request.model") or span.get("gen_ai.operation.type") == "ai_client":
            summary.llm_calls += 1
            if model := span.get("gen_ai.request.model"):
                summary.models[str(model)] += 1
            summary.input_tokens += _number(span.get("tags[gen_ai.usage.input_tokens,number]"))
            summary.output_tokens += _number(span.get("tags[gen_ai.usage.output_tokens,number]"))
            summary.total_tokens += _number(span.get("tags[gen_ai.usage.total_tokens,number]"))
            summary.cost += _number(span.get("tags[gen_ai.cost.total_tokens,number]"))
    return summary


def _timestamp(value: datetime) -> Timestamp:
    timestamp = Timestamp()
    timestamp.FromDatetime(value)
    return timestamp


def _scalar(value: Any) -> EnrichmentAttributeValue | None:
    if isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str) and value:
        return value
    return None


def fetch_session_attributes(
    project: Project, session_id: str, at: datetime
) -> tuple[dict[str, EnrichmentAttributeValue], float] | None:
    """The session's latest row's attributes, and its sequence. None when it has no rows."""
    end = min(at + timedelta(days=1), timezone.now())
    request = ExportTraceItemsRequest(
        meta=RequestMeta(
            organization_id=project.organization_id,
            project_ids=[project.id],
            referrer=Referrer.SESSIONS_V2_AGENT_SESSION_SUMMARY.value,
            start_timestamp=_timestamp(at - _SESSION_LOOKBACK),
            end_timestamp=_timestamp(end),
            trace_item_type=TraceItemType.TRACE_ITEM_TYPE_USER_SESSION,
        ),
        limit=_MAX_SESSION_ROWS,
        filter=TraceItemFilter(
            comparison_filter=ComparisonFilter(
                key=AttributeKey(name="sentry.session_id", type=AttributeKey.Type.TYPE_STRING),
                op=ComparisonFilter.OP_EQUALS,
                value=AttributeValue(val_str=session_id),
            )
        ),
    )
    try:
        response = export_logs_rpc(request)
    except Exception:
        logger.exception("sessions_v2.agent_pack.session_attributes_failed")
        return None
    rows = []
    for item in response.trace_items:
        row = {key: anyvalue_to_python(value) for key, value in item.attributes.items()}
        if "session.status" in row:
            rows.append(row)
    if not rows:
        return None
    latest = max(rows, key=lambda row: float(row.get("session.sequence") or 0))
    copied: dict[str, EnrichmentAttributeValue] = {}
    for key, value in latest.items():
        if key in _NOT_COPIED or key.startswith(("classifier.", "agent.", "sentry._internal")):
            continue
        if (scalar := _scalar(value)) is not None:
            copied[key] = scalar
    return copied, float(latest.get("session.sequence") or 0)


def _retention_days(project: Project) -> int:
    category = SESSION_ITEM_DATA_CATEGORY or DataCategory.SPAN
    return (
        quotas.backend.get_event_retention(organization=project.organization, category=category)
        or 30
    )


def _params(project: Project, start: datetime, end: datetime) -> SnubaParams:
    return SnubaParams(start=start, end=end, projects=[project], organization=project.organization)


def select_quiet_sessions(
    project: Project, start: datetime, end: datetime, offset: int = 0
) -> list[str]:
    """One page of agent sessions whose last agent span is in `[start, end)`: quiet since."""
    now = timezone.now()
    result = Spans.run_table_query(
        params=_params(project, now - _SESSION_LOOKBACK, now),
        query_string=(
            f"has:session.id {AGENT_SPANS_QUERY} "
            f"max(timestamp):>={int(start.timestamp())} max(timestamp):<{int(end.timestamp())}"
        ),
        selected_columns=["session.id", "max(timestamp)"],
        orderby=["-max(timestamp)", "session.id"],
        offset=offset,
        limit=MAX_SESSIONS_PER_RUN,
        referrer=Referrer.SESSIONS_V2_AGENT_SESSION_SUMMARY.value,
        config=_SPAN_CONFIG,
        sampling_mode="HIGHEST_ACCURACY",
    )
    return [str(row["session.id"]) for row in result.get("data", []) if row.get("session.id")]


def select_all_quiet_sessions(project: Project, start: datetime, end: datetime) -> list[str]:
    """Every quiet agent session in the window, page by page, for a backfill."""
    out: dict[str, None] = {}
    offset = 0
    while True:
        page = select_quiet_sessions(project, start, end, offset=offset)
        for session_id in page:
            out[session_id] = None
        if len(page) < MAX_SESSIONS_PER_RUN:
            return list(out)
        offset += MAX_SESSIONS_PER_RUN


def load_session_spans(project: Project, session_id: str) -> list[dict[str, Any]]:
    now = timezone.now()
    result = Spans.run_table_query(
        params=_params(project, now - _SESSION_LOOKBACK, now),
        query_string=f"{build_escaped_term_filter('session.id', [session_id])} {AGENT_SPANS_QUERY}",
        selected_columns=_SPAN_COLUMNS,
        orderby=["precise.start_ts"],
        offset=0,
        limit=MAX_SPANS,
        referrer=Referrer.SESSIONS_V2_AGENT_SESSION_SUMMARY.value,
        config=_SPAN_CONFIG,
        sampling_mode="HIGHEST_ACCURACY",
    )
    return list(result.get("data", []))


def write_session_summary(project: Project, session_id: str) -> AgentSummary | None:
    """Sum up an agent session's spans into a row of the session. Writing again for the same
    session and last span replaces the row. None when it has no agent spans."""
    spans = load_session_spans(project, session_id)
    if not spans:
        return None
    summary = summarize_spans(spans)
    newest = spans[-1]
    at = datetime.fromisoformat(str(newest["timestamp"]))
    session = fetch_session_attributes(project, session_id, at)
    copied, sequence = session if session is not None else ({}, 0.0)
    attributes: dict[str, EnrichmentAttributeValue] = {
        **copied,
        **summary.attributes(),
        # After the session's latest row, so `last(x, session.sequence)` reads the summary where
        # the session's own rows don't have x (the model).
        "session.sequence": sequence + 1 if sequence else 0,
    }
    produce_enrichment_attributes(
        project,
        idempotency_key=f"agent-summary:{session_id}",
        trace_id=str(newest.get("trace") or uuid.uuid4().hex),
        timestamp=at,
        retention_days=_retention_days(project),
        attributes=attributes,
        conversation_id=summary.conversation_id,
        session_id=session_id,
        item_type=TraceItemType.TRACE_ITEM_TYPE_USER_SESSION,
    )
    metrics.incr(
        "sessions_v2.agent_pack.summary",
        tags={"has_session_row": session is not None, "tool_errors": summary.tool_errors > 0},
    )
    return summary


def summarize_quiet_sessions(project: Project, now: datetime) -> int:
    """Sum up the project's agent sessions that went quiet in the last `SELECT_WINDOW`."""
    end = now - COOLDOWN
    count = 0
    for session_id in select_quiet_sessions(project, end - SELECT_WINDOW, end):
        try:
            if write_session_summary(project, session_id) is not None:
                count += 1
        except Exception:
            logger.exception(
                "sessions_v2.agent_pack.summary_failed", extra={"project_id": project.id}
            )
    return count


# The pack.


@dataclass(frozen=True)
class PresetMarker:
    key: str
    name: str
    query: str


PRESET_MARKERS: tuple[PresetMarker, ...] = (
    PresetMarker("tool_failures", "Tool call failures", "agent.tool_errors:>0"),
    PresetMarker("tool_loop", "Tool loop", f"agent.tool_max_repeats:>={LOOP_REPEATS}"),
    PresetMarker("tool_retries", "Tool retries", "agent.tool_retries:>0"),
    PresetMarker("slow_tools", "Slow tool calls", "agent.tool_duration_max:>10000"),
    PresetMarker("expensive", "Expensive session", "agent.cost:>0.05"),
)
# Prebuilt classifiers the pack enables (by Seer's key), each a session marker of its own.
PRESET_CLASSIFIERS: tuple[str, ...] = (
    "conversation_user_frustration",  # Agent not helpful
    "conversation_frustrated_user",  # User frustrated
    "conversation_refusal",  # Agent refused
    "conversation_tool_failures",  # Repeated tool failures
)


class PackState(TypedDict, total=False):
    enabled: bool
    enabledAt: str
    markers: list[int]
    classifiers: list[int]
    detectors: list[int]
    dashboard: int | None


def pack_state(project: Project) -> PackState:
    value = project.get_option(PACK_OPTION)
    if not isinstance(value, dict):
        return {"enabled": False}
    return cast(PackState, value)


def _create_markers(project: Project, user_id: int | None) -> dict[str, HealthMarker]:
    out: dict[str, HealthMarker] = {}
    for preset in PRESET_MARKERS:
        marker, _ = HealthMarker.objects.get_or_create(
            organization_id=project.organization_id,
            project=project,
            name=preset.name,
            defaults={
                "query": preset.query,
                "kind": HealthMarkerKind.SESSION,
                "created_by_id": user_id,
            },
        )
        out[preset.key] = marker
    return out


def _enable_classifiers(project: Project, user_id: int | None) -> list[TelemetryClassifier]:
    """The pack's classifiers: created where missing, enabled where a person had made them.
    Returns only the ones it created, so disabling leaves a person's alone."""
    created = []
    for key in PRESET_CLASSIFIERS:
        prebuilt = PREBUILT_CLASSIFIERS[key]
        if TelemetryClassifier.objects.filter(
            project=project, result_attribute=prebuilt.result_attribute
        ).exists():
            continue
        created.append(
            TelemetryClassifier.objects.create(
                project=project,
                name=prebuilt.name,
                result_attribute=prebuilt.result_attribute,
                dataset=Dataset.CONVERSATION,
                filter_query="",
                status=TelemetryClassifierStatus.ENABLED,
                prebuilt_classifier_key=key,
                created_by_id=user_id,
            )
        )
    return created


def _monitor(
    project: Project,
    name: str,
    config: dict[str, Any],
    breach: Condition,
    high: float,
    ok: Condition,
    resolve: float,
    description: str,
) -> Detector:
    group = DataConditionGroup.objects.create(
        logic_type=DataConditionGroup.Type.ANY, organization_id=project.organization_id
    )
    DataCondition.objects.create(
        comparison=high,
        type=breach,
        condition_result=DetectorPriorityLevel.HIGH,
        condition_group=group,
    )
    DataCondition.objects.create(
        comparison=resolve,
        type=ok,
        condition_result=DetectorPriorityLevel.OK,
        condition_group=group,
    )
    return Detector.objects.create(
        type=DetectorType.SESSION_HEALTH,
        project=project,
        name=name,
        description=description,
        config=config,
        workflow_condition_group=group,
    )


def _create_monitors(project: Project, markers: Mapping[str, HealthMarker]) -> list[Detector]:
    day = 24 * 3600
    return [
        _monitor(
            project,
            "Agent not helpful: anomaly",
            {
                "kind": "alert",
                "metric": "classifier_rate",
                "classifier": PREBUILT_CLASSIFIERS[
                    "conversation_user_frustration"
                ].result_attribute,
                "detection": "anomaly",
                "time_window": day,
                "min_sessions": 20,
            },
            Condition.GREATER,
            3.0,
            Condition.LESS_OR_EQUAL,
            3.0,
            "The share of conversations the not-helpful classifier matched, against the week "
            "before. From the AI agent health pack.",
        ),
        _monitor(
            project,
            "Tool call failures by MCP client",
            {
                "kind": "alert",
                "metric": "marker_rate",
                "marker_id": str(markers["tool_failures"].id),
                "query": "has:mcp.client.name",
                "group_by": "mcp.client.name",
                "detection": "static",
                "time_window": day,
                "min_sessions": 10,
            },
            Condition.GREATER,
            0.2,
            Condition.LESS_OR_EQUAL,
            0.2,
            "Sessions with a failed tool call, per MCP client, over 20%. From the AI agent "
            "health pack.",
        ),
        _monitor(
            project,
            "Healthy agent sessions by model: anomaly",
            {
                "kind": "alert",
                "metric": "healthy_rate",
                # Only the session's summary row has the model, so this reads the session's rows
                # (each session under its summary's model; not yet summed up, under none).
                "query": "",
                "group_by": "agent.model",
                "detection": "anomaly",
                "time_window": day,
                "min_sessions": 20,
            },
            Condition.GREATER,
            3.0,
            Condition.LESS_OR_EQUAL,
            3.0,
            "Healthy agent sessions per model against the week before. From the AI agent "
            "health pack.",
        ),
        _monitor(
            project,
            "Tool loops",
            {
                "kind": "alert",
                "metric": "marker_rate",
                "marker_id": str(markers["tool_loop"].id),
                "detection": "static",
                "time_window": day,
                "min_sessions": 20,
            },
            Condition.GREATER,
            0.05,
            Condition.LESS_OR_EQUAL,
            0.05,
            "Sessions that called the same tool with the same arguments 3 or more times in a "
            "row, over 5%. From the AI agent health pack.",
        ),
    ]


_AGENT_TOOLS = "gen_ai.operation.type:tool"
_MCP_TOOLS = 'span.op:mcp.server mcp.method.name:"tools/call"'
_TOOLS = f"({_AGENT_TOOLS} OR {_MCP_TOOLS})"
_MODEL_CALLS = "has:gen_ai.request.model"
_TABLE = DashboardWidgetDisplayTypes.TABLE
_LINE = DashboardWidgetDisplayTypes.LINE_CHART
_BIG = DashboardWidgetDisplayTypes.BIG_NUMBER

# (title, display type, conditions, columns, aggregates, orderby, layout x, y, w, h)
DASHBOARD_WIDGETS: tuple[
    tuple[str, int, str, list[str], list[str], str, int, int, int, int], ...
] = (
    ("Tool calls", _BIG, _TOOLS, [], ["count()"], "", 0, 0, 1, 1),
    ("Tool failure rate", _BIG, _TOOLS, [], ["failure_rate()"], "", 1, 0, 1, 1),
    ("Tool p95", _BIG, _TOOLS, [], ["p95(span.duration)"], "", 2, 0, 1, 1),
    ("Agent sessions", _BIG, "has:session.id", [], ["count_unique(session.id)"], "", 3, 0, 1, 1),
    ("Tokens", _BIG, _MODEL_CALLS, [], ["sum(gen_ai.usage.total_tokens)"], "", 4, 0, 1, 1),
    ("Cost", _BIG, _MODEL_CALLS, [], ["sum(gen_ai.cost.total_tokens)"], "", 5, 0, 1, 1),
    (
        "Tool failure rate by tool",
        _LINE,
        _TOOLS,
        ["gen_ai.tool.name"],
        ["failure_rate()"],
        "-failure_rate()",
        0,
        1,
        3,
        2,
    ),
    (
        "Tool p95 by tool",
        _LINE,
        _TOOLS,
        ["gen_ai.tool.name"],
        ["p95(span.duration)"],
        "-p95(span.duration)",
        3,
        1,
        3,
        2,
    ),
    (
        "Tools",
        _TABLE,
        _TOOLS,
        ["gen_ai.tool.name"],
        [
            "count()",
            "failure_rate()",
            "p50(span.duration)",
            "p95(span.duration)",
            "count_unique(session.id)",
        ],
        "-count()",
        0,
        3,
        6,
        2,
    ),
    (
        "Models",
        _TABLE,
        _MODEL_CALLS,
        ["gen_ai.request.model"],
        [
            "count()",
            "failure_rate()",
            "p95(span.duration)",
            "sum(gen_ai.usage.total_tokens)",
            "sum(gen_ai.cost.total_tokens)",
            "count_unique(session.id)",
        ],
        "-count()",
        0,
        5,
        6,
        2,
    ),
    (
        "MCP clients",
        _TABLE,
        "span.op:mcp.server has:mcp.client.name",
        ["mcp.client.name", "mcp.client.version"],
        [
            "count()",
            "failure_rate()",
            "p95(span.duration)",
            "count_unique(session.id)",
        ],
        "-count()",
        0,
        7,
        6,
        2,
    ),
    (
        "Cost per day by model",
        _LINE,
        _MODEL_CALLS,
        ["gen_ai.request.model"],
        ["sum(gen_ai.cost.total_tokens)"],
        "-sum(gen_ai.cost.total_tokens)",
        0,
        9,
        6,
        2,
    ),
)


_NOT_HELPFUL_RATE = (
    f"classifier_rate({PREBUILT_CLASSIFIERS['conversation_user_frustration'].result_attribute})"
)

# Session rates, on the sessions dataset, above the span widgets: (title, display type,
# aggregate, layout x, y, w, h). The not-helpful rate is of the conversations the classifier
# looked at.
SESSION_DASHBOARD_WIDGETS: tuple[tuple[str, int, str, int, int, int, int], ...] = (
    ("Healthy sessions", _BIG, "healthy_rate()", 0, 0, 1, 1),
    ("Agent not helpful", _BIG, _NOT_HELPFUL_RATE, 1, 0, 1, 1),
    ("Healthy sessions over time", _LINE, "healthy_rate()", 0, 1, 3, 2),
    ("Agent not helpful over time", _LINE, _NOT_HELPFUL_RATE, 3, 1, 3, 2),
)
# The rows the session widgets take: the span widgets start below them.
_SESSION_ROWS = 3


def _create_dashboard(project: Project, user_id: int | None) -> Dashboard:
    title = f"AI agent health: {project.slug}"
    existing = Dashboard.objects.filter(organization_id=project.organization_id, title=title)
    if existing.exists():
        title = f"{title} ({timezone.now():%Y-%m-%d %H:%M})"
    dashboard = Dashboard.objects.create(
        organization_id=project.organization_id,
        title=title,
        created_by_id=user_id,
        filters={"period": "7d"},
    )
    DashboardProject.objects.create(dashboard=dashboard, project=project)
    for order, (title_, display, aggregate, x, y, w, h) in enumerate(SESSION_DASHBOARD_WIDGETS):
        widget = DashboardWidget.objects.create(
            dashboard=dashboard,
            order=order,
            title=title_,
            display_type=display,
            widget_type=DashboardWidgetTypes.SESSIONS,
            interval="1h",
            detail={"layout": {"x": x, "y": y, "w": w, "h": h, "minH": 1}},
        )
        DashboardWidgetQuery.objects.create(
            widget=widget,
            order=0,
            name="",
            fields=[aggregate],
            columns=[],
            aggregates=[aggregate],
            conditions="",
            orderby="",
        )
    for order, (title_, display, conditions, columns, aggregates, orderby, x, y, w, h) in enumerate(
        DASHBOARD_WIDGETS, start=len(SESSION_DASHBOARD_WIDGETS)
    ):
        y += _SESSION_ROWS
        widget = DashboardWidget.objects.create(
            dashboard=dashboard,
            order=order,
            title=title_,
            display_type=display,
            widget_type=DashboardWidgetTypes.SPANS,
            interval="1h",
            limit=5 if columns and display != _TABLE else None,
            detail={"layout": {"x": x, "y": y, "w": w, "h": h, "minH": 1}},
        )
        DashboardWidgetQuery.objects.create(
            widget=widget,
            order=0,
            name="",
            fields=[*columns, *aggregates],
            columns=columns,
            aggregates=aggregates,
            conditions=conditions,
            orderby=orderby,
        )
    return dashboard


def enable_pack(project: Project, user_id: int | None) -> PackState:
    """Create the pack for the project. Enabling an enabled pack changes nothing."""
    state = pack_state(project)
    if state.get("enabled"):
        return state
    with transaction.atomic(router.db_for_write(Detector)):
        markers = _create_markers(project, user_id)
        classifiers = _enable_classifiers(project, user_id)
        detectors = _create_monitors(project, markers)
        dashboard = _create_dashboard(project, user_id)
    state = {
        "enabled": True,
        "enabledAt": timezone.now().isoformat(),
        "markers": [marker.id for marker in markers.values()],
        "classifiers": [classifier.id for classifier in classifiers],
        "detectors": [detector.id for detector in detectors],
        "dashboard": dashboard.id,
    }
    project.update_option(PACK_OPTION, state)
    return state


def disable_pack(project: Project) -> PackState:
    """Remove what the pack created; what people made or edited stays. Summaries already
    written stay with their sessions."""
    state = pack_state(project)
    if not state.get("enabled"):
        return state
    with transaction.atomic(router.db_for_write(Detector)):
        # Scheduled like the monitors API deletes, so their issues are cleaned up too.
        for detector in Detector.objects.filter(id__in=state.get("detectors", []), project=project):
            CellScheduledDeletion.schedule(detector, days=0)
            detector.update(status=ObjectStatus.PENDING_DELETION)
        HealthMarker.objects.filter(id__in=state.get("markers", []), project=project).delete()
        TelemetryClassifier.objects.filter(
            id__in=state.get("classifiers", []), project=project
        ).delete()
        dashboard_id = state.get("dashboard")
        if dashboard_id is not None:
            Dashboard.objects.filter(
                id=dashboard_id, organization_id=project.organization_id
            ).delete()
    new_state: PackState = {"enabled": False}
    project.update_option(PACK_OPTION, new_state)
    return new_state


def enabled_projects() -> list[int]:
    from sentry.models.options.project_option import ProjectOption

    return [
        option.project_id
        for option in ProjectOption.objects.filter(key=PACK_OPTION)
        if isinstance(option.value, dict) and option.value.get("enabled")
    ]
