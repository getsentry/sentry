"""Sessions in their last state: one row per session, read from Snuba's last-state item type.

A session is a series of `TRACE_ITEM_TYPE_USER_SESSION` (12) rows, one per update. Snuba keeps
each session's newest update, as a row of every attribute it carries, in a table of its own,
read as item type 16 (`eap_session_last_state`, see Snuba's `session_last_state.py`). So a
grouped query (each session once, under its last value) is one ordinary EAP query with no cap
on sessions, and every aggregate counts a session once.

What the rows are:

- the session's newest *update*: Relay's rows with a `session.status`. Classifier verdicts
  (`sentry.telemetry_classifiers.sessions`) are rows of the session too, with a
  `session.sequence` past its last update, but Snuba's view leaves them out, so a verdict is
  never mistaken for the session's state. Questions about verdicts (`classifier.*`) are
  answered by joining the session's rows of type 12 (`Sessions.run_last_state_table_query`).
- `sentry.timestamp` is when the session *started*: a time range selects the sessions that
  started in it (release health's convention), and a chart puts each session in one bucket.
  `session.last_seen` is when its newest update came; monitors read "active in the window"
  with it (`active_since`).
- the session's health only moves from healthy to unhealthy, so the health formulas read on
  the last row agree with "any row" (checked in Snuba: 0 of 5,960 sessions differ).

Everything else stays on item type 12: timelines, "any update" questions, `count()` of
updates, the session list's whole-session reads.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, fields, replace
from datetime import datetime, timedelta
from typing import Any

from sentry_protos.snuba.v1.request_common_pb2 import TraceItemType
from sentry_protos.snuba.v1.trace_item_attribute_pb2 import Function

from sentry import options
from sentry.search.eap import constants
from sentry.search.eap.columns import (
    AggregateDefinition,
    ResolvedAggregate,
    ResolvedAttribute,
    ResolvedConditionalAggregate,
    ResolvedFunction,
)
from sentry.search.eap.sessions.attributes import SESSION_ID_INTERNAL
from sentry.search.eap.sessions.classifiers import CLASSIFIER_PREFIX
from sentry.search.eap.sessions.definitions import SESSIONS_DEFINITIONS
from sentry.search.events.fields import is_function, parse_arguments

# Snuba's last-state item type. sentry-protos has no name for it yet; protobuf keeps an
# unknown enum value as it is, so a request can carry it today.
TRACE_ITEM_TYPE_USER_SESSION_STATE = TraceItemType.ValueType(16)

FALLBACK_OPTION = "sessions-v2.query.two-step-fallback"

# When the session's newest update came, in seconds.
LAST_SEEN_ALIAS = "session.last_seen"
# Sessions started this long before a window and still active in it are read too.
ACTIVE_LOOKBACK = timedelta(days=1)


@dataclass(kw_only=True)
class _ExactSessionCount(AggregateDefinition):
    """`count_unique(x)` (and `count_unique_if`) as an exact count of rows when `x` is the
    session id: on the last state a session is one row, and ClickHouse's `uniq` is approximate
    (off by up to a few tenths of a percent past ~100k sessions). Any other `x` stays `uniq`."""

    def resolve(
        self, alias: str, search_type: Any, resolved_arguments: Any, *args: Any, **kwargs: Any
    ) -> ResolvedFunction:
        resolved = super().resolve(alias, search_type, resolved_arguments, *args, **kwargs)
        if isinstance(resolved, ResolvedAggregate):
            if resolved.argument is not None and resolved.argument.name == SESSION_ID_INTERNAL:
                return replace(resolved, internal_name=Function.FUNCTION_COUNT)
        elif isinstance(resolved, ResolvedConditionalAggregate):
            if resolved.key.name == SESSION_ID_INTERNAL:
                return replace(resolved, internal_name=Function.FUNCTION_COUNT)
        return resolved


def _exact_session_count(definition: AggregateDefinition) -> AggregateDefinition:
    return _ExactSessionCount(
        **{f.name: getattr(definition, f.name) for f in fields(definition) if f.init}
    )


SESSION_STATE_DEFINITIONS = replace(
    SESSIONS_DEFINITIONS,
    aggregates={
        **SESSIONS_DEFINITIONS.aggregates,
        "count_unique": _exact_session_count(SESSIONS_DEFINITIONS.aggregates["count_unique"]),
        "count_unique_if": _exact_session_count(SESSIONS_DEFINITIONS.aggregates["count_unique_if"]),
    },
    columns={
        **SESSIONS_DEFINITIONS.columns,
        LAST_SEEN_ALIAS: ResolvedAttribute(
            public_alias=LAST_SEEN_ALIAS,
            internal_name="sentry.last_seen",
            internal_type=constants.DOUBLE,
            search_type="number",
        ),
    },
    trace_item_type=TRACE_ITEM_TYPE_USER_SESSION_STATE,
)


def use_last_state() -> bool:
    """Whether reads of sessions in their last state go to item type 16; else the two-step
    fallback over the raw updates."""
    return not options.get(FALLBACK_OPTION)


# Attributes only on rows Sentry adds to a session after the fact, never on its updates, so
# never on its last state: classifier verdicts and agent summaries (`agent.*`, agent.py).
_ADDED_ROW_PREFIXES = (CLASSIFIER_PREFIX, "agent.")


def mentions_classifier(query: str) -> bool:
    """Whether a query has a term on a row added to the session (a classifier's verdict:
    `classifier.*`, `has:classifier.*`, `classifier.*:true`; an agent summary: `agent.*`):
    those attributes are never on the last state, so they are joined to the session's rows."""
    return any(prefix in query for prefix in _ADDED_ROW_PREFIXES)


# Aggregates the last-state rows can't answer: a condition on a classifier's verdict. Each is
# counted by a query of its own on the last state, joined to the session's matching rows.


def joined_condition(column: str) -> tuple[str, str] | None:
    """For `count_unique_if(`<condition>`,<session.id|user.id>)` whose condition is on a
    classifier's verdict: (condition, the counted attribute). Else None."""
    match = is_function(column)
    if match is None or match.group("function") != "count_unique_if":
        return None
    arguments = parse_arguments("count_unique_if", match.group("columns"))
    if len(arguments) != 2:
        return None
    condition = arguments[0].strip().strip("`")
    if not mentions_classifier(condition):
        return None
    return condition, arguments[1].strip()


def joined_columns(column: str) -> tuple[str, ...] | None:
    """The `count_unique_if` columns a column is computed from when any of them needs the
    join, else None: `classifier_rate(x)` is matched over looked at, `marker_rate(q)` with a
    verdict condition is matched sessions over sessions."""
    from sentry.search.eap.sessions.classifiers import matched_and_classified_columns

    if (parts := matched_and_classified_columns(column)) is not None:
        return parts
    match = is_function(column)
    if match is not None and match.group("function") == "marker_rate":
        arguments = parse_arguments("marker_rate", match.group("columns"))
        if arguments and mentions_classifier(arguments[0]):
            condition = arguments[0].strip().strip("`")
            return (f"count_unique_if(`{condition}`,session.id)",)
    if joined_condition(column) is not None:
        return (column,)
    return None


def combine_joined(column: str, parts: Sequence[str], row: dict[str, Any]) -> float | None:
    """A column's value from its `joined_columns` counts in `row` (and every session's count,
    `count_unique(session.id)`, for a marker's rate)."""
    numbers = [_number(row.get(part)) for part in parts]
    if column.startswith("classifier_rate("):
        matched, looked_at = numbers
        return matched / looked_at if looked_at else 0.0
    if column.startswith("marker_rate("):
        sessions = _number(row.get("count_unique(session.id)"))
        return numbers[0] / sessions if sessions else None
    return numbers[0]


def _number(value: Any) -> float:
    try:
        return float(value) if value is not None else 0.0
    except (TypeError, ValueError):
        return 0.0


def active_window(start: datetime) -> tuple[datetime, str]:
    """For "sessions active since `start`": the earlier start to read sessions from, and the
    filter on their newest update."""
    return start - ACTIVE_LOOKBACK, f"{LAST_SEEN_ALIAS}:>={start.timestamp():.0f}"
