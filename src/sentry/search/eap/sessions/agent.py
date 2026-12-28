"""Agent session attributes: what an AI agent or MCP session did, summed from its spans.

Sentry writes them once an agent session goes quiet, as one more row of the session
(`sentry.sessions_v2.agent_pack`), like a classifier verdict. They resolve as numbers, so
`agent.tool_errors:>0` is a session filter, a health marker and an alert.
"""

from sentry_protos.snuba.v1.trace_item_attribute_pb2 import AttributeKey
from sentry_protos.snuba.v1.trace_item_filter_pb2 import ExistsFilter, TraceItemFilter

from sentry.search.eap import constants
from sentry.search.eap.columns import ResolvedAttribute

# On every agent summary row, so `has:agent.summary` finds them.
AGENT_SUMMARY = "agent.summary"

# Numbers of an agent session: (name, search type).
AGENT_NUMBERS: tuple[tuple[str, str], ...] = (
    ("agent.tool_calls", "number"),
    ("agent.tool_errors", "number"),
    ("agent.tool_error_rate", "percentage"),
    # The most calls of one tool with the same arguments in a row: 3 or more is a loop.
    ("agent.tool_max_repeats", "number"),
    # Calls of a tool right after the same tool failed.
    ("agent.tool_retries", "number"),
    ("agent.tool_duration_max", "millisecond"),
    ("agent.tool_duration_avg", "millisecond"),
    ("agent.llm_calls", "number"),
    ("agent.input_tokens", "number"),
    ("agent.output_tokens", "number"),
    ("agent.total_tokens", "number"),
    ("agent.cost", "currency"),
)

AGENT_ATTRIBUTE_DEFINITIONS = [
    ResolvedAttribute(
        public_alias=name,
        internal_name=name,
        internal_type=constants.DOUBLE,
        search_type=search_type,  # type: ignore[arg-type]
    )
    for name, search_type in AGENT_NUMBERS
] + [
    ResolvedAttribute(
        public_alias=AGENT_SUMMARY, internal_name=AGENT_SUMMARY, search_type="string"
    ),
    # The model the session called most.
    ResolvedAttribute(
        public_alias="agent.model", internal_name="agent.model", search_type="string"
    ),
    # The tools a session called, comma separated, most called first.
    ResolvedAttribute(
        public_alias="agent.tools", internal_name="agent.tools", search_type="string"
    ),
]


def agent_summary_row_filter() -> TraceItemFilter:
    """An agent summary row."""
    return TraceItemFilter(
        exists_filter=ExistsFilter(
            key=AttributeKey(name=AGENT_SUMMARY, type=AttributeKey.Type.TYPE_STRING)
        )
    )
