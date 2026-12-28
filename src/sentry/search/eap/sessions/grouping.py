"""Group sessions by the last value of an attribute, counting each session once.

A session is a series of rows, and an attribute can be missing on some of them (the init row of
an MCP session comes before the client is known) or change between them (a flag flipped
mid-session). Grouping rows by the attribute then counts a session under every value any of its
rows had, null included, so the groups add up to more than the sessions.

EAP can't group by an aggregate, so a grouped sessions query is answered in two steps:

1. One row per session: the last non-null value of each grouped attribute (by
   `session.sequence`), and what each aggregate needs of that session.
2. Those rows grouped by the values, each aggregate combined across its sessions.

Only aggregates that can be combined across sessions are supported; anything else keeps the
row grouping.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from typing import Any

from sentry.exceptions import InvalidSearchQuery
from sentry.search.eap.columns import ResolvedAttribute, ResolvedFunction
from sentry.search.eap.resolver import SearchResolver
from sentry.search.eap.sessions.attributes import SESSION_ID_ALIAS, SESSION_ID_INTERNAL
from sentry.search.eap.sessions.classifiers import matched_and_classified_columns
from sentry.search.eap.types import EAPResponse, FieldsACL
from sentry.search.events.fields import is_function, parse_arguments
from sentry.search.events.types import EventsMeta

logger = logging.getLogger(__name__)

SEQUENCE = "session.sequence"
# Rows read per request of the first step, and the most sessions grouped at once.
PAGE_SIZE = 10_000
MAX_SESSIONS = 100_000

# Grouping by these is grouping rows, not sessions: leave it be.
_ROW_LEVEL_INTERNAL_NAMES = frozenset({SESSION_ID_INTERNAL, "sentry.item_id", "sentry.timestamp"})
# The same on every row of a session, so the first step can group by them as they are.
_SESSION_CONSTANT_INTERNAL_NAMES = frozenset({"sentry.project_id", "sentry.organization_id"})
# Formulas that are 0 or 1 for a single session, so their mean over sessions is the rate.
_SESSION_SHARE_FORMULAS = frozenset(
    {"healthy_rate", "unhealthy_rate", "crash_free_rate", "marker_rate"}
)
# Per-user formulas: the session's own 0-or-1 rate that marks its users as bad when 0.
_USER_RATE_FORMULAS = {
    "healthy_user_rate": "healthy_rate()",
    "crash_free_user_rate": "crash_free_rate()",
}

SessionRows = Sequence[dict[str, Any]]


@dataclass(frozen=True)
class _Aggregate:
    """An aggregate as the columns it reads per session and how it combines them."""

    columns: tuple[str, ...]
    combine: Callable[[SessionRows], Any]


def _number(value: Any) -> float:
    try:
        return float(value) if value is not None else 0.0
    except (TypeError, ValueError):
        return 0.0


def _values(rows: SessionRows, column: str) -> list[Any]:
    return [row[column] for row in rows if row.get(column) is not None]


def _union(rows: SessionRows, column: str) -> set[Any]:
    out: set[Any] = set()
    for value in _values(rows, column):
        if isinstance(value, (list, tuple)):
            out.update(item for item in value if item not in (None, ""))
        elif value != "":
            out.add(value)
    return out


def _sum(column: str) -> _Aggregate:
    return _Aggregate((column,), lambda rows: sum(_number(v) for v in _values(rows, column)))


def _extreme(column: str, pick: Callable[[list[Any]], Any]) -> _Aggregate:
    return _Aggregate(
        (column,), lambda rows: pick(values) if (values := _values(rows, column)) else None
    )


def _mean(column: str) -> _Aggregate:
    def combine(rows: SessionRows) -> float | None:
        values = [_number(v) for v in _values(rows, column)]
        return sum(values) / len(values) if values else None

    return _Aggregate((column,), combine)


def _distinct(column: str) -> _Aggregate:
    return _Aggregate((column,), lambda rows: float(len(_union(rows, column))))


def _user_rate(session_rate: str) -> _Aggregate:
    users = "collect_unique(user.id)"

    def combine(rows: SessionRows) -> float | None:
        everyone = _union(rows, users)
        if not everyone:
            return None
        bad = _union([row for row in rows if _number(row.get(session_rate)) < 1], users)
        return 1 - len(bad) / len(everyone)

    return _Aggregate((users, session_rate), combine)


def _average(prefix: str, argument: str) -> _Aggregate:
    total, count = f"sum{prefix}({argument})", f"count{prefix}({argument})"

    def combine(rows: SessionRows) -> float | None:
        n = sum(_number(v) for v in _values(rows, count))
        return sum(_number(v) for v in _values(rows, total)) / n if n else None

    return _Aggregate((total, count), combine)


def _ratio(numerator: str, denominator: str) -> _Aggregate:
    """Sum of `numerator` over sum of `denominator`, across sessions; 0 without any."""

    def combine(rows: SessionRows) -> float:
        total = sum(_number(v) for v in _values(rows, denominator))
        return sum(_number(v) for v in _values(rows, numerator)) / total if total else 0.0

    return _Aggregate((numerator, denominator), combine)


def plan_aggregate(column: str) -> _Aggregate | None:
    """How to compute `column` from per-session rows, or None when it can't be."""
    match = is_function(column)
    if match is None:
        return None
    function = match.group("function")
    arguments = parse_arguments(function, match.group("columns"))
    condition = ""
    if function.endswith("_if"):
        if not arguments:
            return None
        condition, arguments = arguments[0], arguments[1:]
    inner = ",".join([condition, *arguments]) if condition else ",".join(arguments)
    base = function.removesuffix("_if")
    suffix = "_if" if function.endswith("_if") else ""

    if base == "count_unique":
        argument = arguments[0] if arguments and arguments[0] else SESSION_ID_ALIAS
        if argument == SESSION_ID_ALIAS and not condition:
            return _Aggregate((), lambda rows: float(len(rows)))
        if argument == SESSION_ID_ALIAS:
            # 0 or 1 for one session.
            return _sum(column)
        collect_arguments = ",".join([condition, argument]) if condition else argument
        return _distinct(f"collect_unique{suffix}({collect_arguments})")
    if base in ("count", "sum"):
        return _sum(column)
    if base == "max":
        return _extreme(column, max)
    if base == "min":
        return _extreme(column, min)
    if base == "avg" and arguments:
        return _average(suffix, inner)
    if base == "any":
        return _Aggregate((column,), lambda rows: next(iter(_values(rows, column)), None))
    if function in _SESSION_SHARE_FORMULAS:
        return _mean(column)
    if (parts := matched_and_classified_columns(column)) is not None:
        return _ratio(*parts)
    if function in _USER_RATE_FORMULAS:
        return _user_rate(_USER_RATE_FORMULAS[function])
    return None


@dataclass(frozen=True)
class _GroupKey:
    """A grouped attribute and the first step's column holding its session's value."""

    column: str
    source: str
    resolved: ResolvedAttribute


@dataclass(frozen=True)
class SessionGroupingPlan:
    keys: tuple[_GroupKey, ...]
    aggregates: dict[str, _Aggregate]
    types: dict[str, str]

    def session_columns(self) -> list[str]:
        # EAP leaves out a group whose aggregates are all null, so without count() a session
        # that never had the attribute would be left out rather than counted under null.
        columns = [SESSION_ID_ALIAS, *(key.source for key in self.keys), "count()"]
        for aggregate in self.aggregates.values():
            columns.extend(aggregate.columns)
        return list(dict.fromkeys(columns))


def plan_session_grouping(
    resolver: SearchResolver,
    query_string: str,
    selected_columns: Sequence[str],
    equations: Sequence[str] | None,
) -> SessionGroupingPlan | None:
    """A plan when the query groups sessions by attributes, else None to run it as is."""
    if equations:
        return None
    columns = [column.strip() for column in selected_columns]
    resolved, _ = resolver.resolve_columns(columns)
    if len(resolved) != len(columns):
        # Some column was hidden; leave the query alone rather than guess which.
        return None

    attributes = [
        (column, res)
        for column, res in zip(columns, resolved)
        if isinstance(res, ResolvedAttribute)
    ]
    functions = [
        column for column, res in zip(columns, resolved) if isinstance(res, ResolvedFunction)
    ]
    if not attributes or not functions:
        return None
    if any(res.internal_name in _ROW_LEVEL_INTERNAL_NAMES for _, res in attributes):
        return None

    _, having, _ = resolver.resolve_query(query_string)
    if having is not None:
        return None

    aggregates: dict[str, _Aggregate] = {}
    for column in functions:
        aggregate = plan_aggregate(column)
        if aggregate is None:
            logger.info("sessions.grouping.unsupported_aggregate", extra={"column": column})
            return None
        aggregates[column] = aggregate

    keys = []
    for column, res in attributes:
        _, contexts = resolver.resolve_attribute(column)
        if res.internal_name in _SESSION_CONSTANT_INTERNAL_NAMES or any(contexts):
            keys.append(_GroupKey(column, column, res))
        else:
            keys.append(_GroupKey(column, f"last({column},{SEQUENCE})", res))

    plan = SessionGroupingPlan(
        keys=tuple(keys),
        aggregates=aggregates,
        types={column: res.search_type for column, res in zip(columns, resolved)},
    )
    try:
        session_resolver(resolver).resolve_columns(plan.session_columns())
    except InvalidSearchQuery:
        logger.info("sessions.grouping.unresolvable", extra={"columns": columns})
        return None
    return plan


def session_resolver(resolver: SearchResolver) -> SearchResolver:
    """`resolver` for the first step: no extrapolation (EAP can't extrapolate `last()`, and a
    session is read whole), with the private functions it uses allowed."""
    acl = resolver.config.fields_acl
    config = replace(
        resolver.config,
        auto_fields=False,
        disable_aggregate_extrapolation=True,
        fields_acl=FieldsACL(
            functions={*acl.functions, "last", "collect_unique", "collect_unique_if"},
            attributes=set(acl.attributes),
        ),
    )
    # The same class, so the dataset's own query rewrites still apply.
    return type(resolver)(params=resolver.params, config=config, definitions=resolver.definitions)


def read_sessions(
    plan: SessionGroupingPlan, run_page: Callable[[list[str], int, int], EAPResponse]
) -> tuple[list[dict[str, Any]], EventsMeta]:
    """Every session's row, page by page."""
    columns = plan.session_columns()
    rows: list[dict[str, Any]] = []
    meta: EventsMeta = {"fields": {}}
    bytes_scanned = 0
    while True:
        response = run_page(columns, len(rows), PAGE_SIZE)
        page = response.get("data", [])
        rows.extend(page)
        page_meta = response["meta"]
        if page_meta.get("full_scan") is False:
            meta["full_scan"] = False
        elif "full_scan" not in meta and "full_scan" in page_meta:
            meta["full_scan"] = page_meta["full_scan"]
        bytes_scanned += page_meta.get("bytes_scanned") or 0
        if len(page) < PAGE_SIZE:
            break
        if len(rows) >= MAX_SESSIONS:
            raise InvalidSearchQuery(
                f"More than {MAX_SESSIONS} sessions match; narrow the query or the period "
                "to group them."
            )
    meta["bytes_scanned"] = bytes_scanned
    return rows, meta


def _sort(rows: list[dict[str, Any]], orderby: Sequence[str] | None) -> None:
    # Sort by the last key first: Python's sort is stable. Nulls go last either way.
    for order in reversed(list(orderby or [])):
        descending = order.startswith("-")
        column = order.removeprefix("-")
        nulls = [row for row in rows if row.get(column) is None]
        values = [row for row in rows if row.get(column) is not None]
        values.sort(key=lambda row: row[column], reverse=descending)
        rows[:] = values + nulls


def group_sessions(
    plan: SessionGroupingPlan,
    sessions: SessionRows,
    orderby: Sequence[str] | None,
    offset: int,
    limit: int,
) -> list[dict[str, Any]]:
    """The sessions grouped by their keys' values, one row per group."""
    groups: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    for session in sessions:
        value = tuple(key.resolved.process_column(session.get(key.source)) for key in plan.keys)
        groups.setdefault(value, []).append(session)

    rows = []
    for value, members in groups.items():
        row: dict[str, Any] = {key.column: v for key, v in zip(plan.keys, value)}
        for column, aggregate in plan.aggregates.items():
            row[column] = aggregate.combine(members)
        rows.append(row)
    _sort(rows, orderby)
    return rows[offset : offset + limit]


def run_grouped_by_session(
    plan: SessionGroupingPlan,
    run_page: Callable[[list[str], int, int], EAPResponse],
    orderby: Sequence[str] | None,
    offset: int,
    limit: int,
) -> EAPResponse:
    sessions, meta = read_sessions(plan, run_page)
    data = group_sessions(plan, sessions, orderby, offset, limit)
    meta["fields"] = dict(plan.types)
    return {"data": data, "meta": meta, "confidence": [{} for _ in data]}
