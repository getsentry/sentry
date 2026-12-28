"""Engineering usage analytics: how much a thing is used, from the sessions it already sends.

Not product analytics (no funnels, paths or heatmaps): active users per day, week and month,
new against returning users, and whether people came back the next week. Everything else the
Usage view shows (per command or feature, version adoption, OS and shell mix, success rate and
duration) is a plain sessions query on the events endpoints.

What needs per-user sets is computed here. Days are UTC days, so the last one is the current
day, partial.

A user's first session is the first one Sentry still keeps: individual session rows are kept
for 30 days, so "new" means first seen since then. Days and cohorts too close to that horizon
to tell new from returning are marked `incomplete`.

Every number is counted in ClickHouse: per user, the day of their first session and the UTC
days they were active; then one `countIf` per number (active, new, rolling week and month,
came back, each cohort). The read is one row of counts whatever the number of users, and
nothing is capped. The per-user days come from Snuba's per-user daily aggregate
(`eap_session_user_days`: one row per user, UTC day, environment and release) when the query
only filters on release and environment, and from the session rows the aggregate is built
from for any other filter (`cli.invoked_by:human`, SnQL on `eap_items`, see eap_snql.py).
Only a filter SnQL can't write (an array or boolean attribute) still reads one row per user,
up to MAX_USERS, and says so with `narrowed`.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, TypedDict

from sentry_protos.snuba.v1.request_common_pb2 import TraceItemType
from sentry_protos.snuba.v1.trace_item_attribute_pb2 import AttributeKey
from snuba_sdk import Column, Condition, Entity, Function, Identifier, Lambda, Op, Query, Request

from sentry import options
from sentry.api.event_search import SearchFilter, parse_search_query
from sentry.exceptions import InvalidSearchQuery
from sentry.search.eap.types import SearchResolverConfig
from sentry.search.events.types import SnubaParams
from sentry.sessions_v2 import eap_snql
from sentry.sessions_v2.users import SESSIONS, _int, _run_sessions, _snuba_params
from sentry.snuba.dataset import Dataset
from sentry.snuba.referrer import Referrer
from sentry.snuba.sessions_rpc import Sessions
from sentry.utils.snuba import bulk_snuba_queries

logger = logging.getLogger(__name__)

DAY = timedelta(days=1)
# Session rows are kept this long; first sessions are looked for this far back.
RETENTION = timedelta(days=30)
# A day is `incomplete` for new users when fewer than this many days of history precede it.
NEW_USER_HISTORY_DAYS = 7
# Users read per request, and the most users counted.
PAGE_SIZE = 10_000
MAX_USERS = 50_000
FIRST_SEEN = "min(session.started)"
WEEKS = 4
# Reads the per-user daily aggregate when the query allows it; False always reads session rows.
USER_DAYS_OPTION = "sessions-v2.usage.user-days-aggregate"
USER_DAYS_ENTITY = "eap_session_user_days"
EAP_ITEMS_ENTITY = "eap_items"
_ROWS_CONFIG = SearchResolverConfig(auto_fields=False, disable_aggregate_extrapolation=True)
# Search keys the aggregate keeps, and its column for each.
USER_DAYS_FILTER_COLUMNS = {"release": "release", "environment": "environment"}


class UsagePoint(TypedDict):
    timestamp: int
    sessions: int
    activeUsers: int
    newUsers: int
    returningUsers: int
    weeklyActiveUsers: int | None
    monthlyActiveUsers: int | None
    # Too little history before this day to tell new users from returning ones.
    incomplete: bool


class RetentionCohort(TypedDict):
    # The start of the cohort's week (seconds).
    week: int
    # Users whose first session was in that week.
    users: int
    # Of them, the share active in each following week; as many weeks as the range has.
    retained: list[float]
    incomplete: bool


class UsageTotals(TypedDict):
    users: int
    sessions: int
    newUsers: int
    returningUsers: int
    # The range starts too close to the oldest kept session to tell new users from returning.
    newUsersIncomplete: bool
    dailyActiveUsers: float
    weeklyActiveUsers: int
    monthlyActiveUsers: int
    # Average daily active users over monthly active users.
    stickiness: float | None
    # Of the users active in the week before last, the share active last week.
    cameBackNextWeek: float | None
    cameBackNextWeekBase: int


class UsageStats(TypedDict):
    totals: UsageTotals
    series: list[UsagePoint]
    retention: list[RetentionCohort]
    # First sessions are looked for since this time (seconds).
    firstSeenSince: int
    # More users matched than MAX_USERS; the numbers cover the first of them.
    narrowed: bool


def _day_column(start: datetime, end: datetime) -> str:
    return (
        f"count_unique_if(`session.started:>={int(start.timestamp())} "
        f"session.started:<{int(end.timestamp())}`,session.id)"
    )


def day_windows(lookback_start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
    """24-hour windows from the one ending at `end` back to the one holding `lookback_start`,
    oldest first."""
    count = max(1, math.ceil((end - lookback_start) / DAY))
    return [(end - (count - i) * DAY, end - (count - i - 1) * DAY) for i in range(count)]


def read_user_days(
    params: SnubaParams, query: str, windows: Sequence[tuple[datetime, datetime]]
) -> tuple[list[tuple[float | None, list[int]]], bool]:
    """Per user: their first session (seconds) and their sessions started in each window."""
    columns = ["user.id", FIRST_SEEN, SESSIONS, *(_day_column(a, b) for a, b in windows)]
    session_query = f"has:user.id {query}".strip()
    out: list[tuple[float | None, list[int]]] = []
    offset = 0
    while True:
        rows = _run_sessions(
            params,
            session_query,
            columns,
            ["user.id"],
            PAGE_SIZE,
            Referrer.API_SESSIONS_V2_USAGE.value,
            offset=offset,
        )
        for row in rows:
            if not row.get("user.id"):
                continue
            first = row.get(FIRST_SEEN)
            out.append(
                (
                    float(first) if first is not None else None,
                    [_int(row.get(column)) for column in columns[3:]],
                )
            )
        if len(rows) < PAGE_SIZE:
            return out, False
        offset += PAGE_SIZE
        if offset >= MAX_USERS:
            return out, True


def utc_day_windows(lookback_start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
    """UTC days from the one holding `lookback_start` to the one holding `end`, oldest first:
    the days of the per-user daily aggregate."""
    first = lookback_start.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    last = (end - timedelta(microseconds=1)).astimezone(UTC)
    count = max(1, (last.date() - first.date()).days + 1)
    return [(first + i * DAY, first + (i + 1) * DAY) for i in range(count)]


def user_days_conditions(query: str) -> list[Condition] | None:
    """The query as conditions on the aggregate's columns, or None if it filters on anything
    the aggregate does not keep (or uses OR, parentheses, wildcards or free text)."""
    if not query.strip():
        return []
    try:
        tokens = parse_search_query(query)
    except InvalidSearchQuery:
        return None
    conditions: list[Condition] = []
    for token in tokens:
        if not isinstance(token, SearchFilter):
            return None
        column = USER_DAYS_FILTER_COLUMNS.get(token.key.name)
        if column is None or token.value.is_regex or token.value.is_wildcard():
            return None
        raw = token.value.raw_value
        if token.operator in ("=", "!=") and isinstance(raw, str):
            op = Op.EQ if token.operator == "=" else Op.NEQ
            conditions.append(Condition(Column(column), op, raw))
        elif token.operator in ("IN", "NOT IN") and isinstance(raw, (list, tuple)):
            op = Op.IN if token.operator == "IN" else Op.NOT_IN
            conditions.append(Condition(Column(column), op, [str(v) for v in raw]))
        else:
            return None
    return conditions


def _user_days_request(params: SnubaParams, query: Query) -> Request:
    assert params.organization_id is not None
    return Request(
        dataset=Dataset.EventsAnalyticsPlatform.value,
        app_id="default",
        query=query,
        tenant_ids={
            "organization_id": params.organization_id,
            "referrer": Referrer.API_SESSIONS_V2_USAGE.value,
        },
    )


def _days_between(column: str, start: int, end: int) -> Function:
    """Whether the per-user `column` (an array of day starts, in seconds) has a day in
    [start, end)."""
    x = Identifier("x")
    return Function(
        "arrayExists",
        [
            Lambda(
                ["x"],
                Function(
                    "and",
                    [Function("greaterOrEquals", [x, start]), Function("less", [x, end])],
                ),
            ),
            Column(column),
        ],
    )


def _first_between(start: int, end: int) -> Function:
    return Function(
        "and",
        [
            Function("greaterOrEquals", [Column("first_day"), start]),
            Function("less", [Column("first_day"), end]),
        ],
    )


def _and(*conditions: Function) -> Function:
    return conditions[0] if len(conditions) == 1 else Function("and", list(conditions))


def _user_days_queries(
    params: SnubaParams,
    conditions: Sequence[Condition],
    windows: Sequence[tuple[datetime, datetime]],
) -> tuple[Query, Query]:
    """Per user and UTC day (`user_id`, `day_ts`, `first_ts`), and distinct sessions per day
    (`day_ts`, `sessions`), from the per-user daily aggregate."""
    assert params.organization_id is not None
    where = [
        Condition(Column("organization_id"), Op.EQ, params.organization_id),
        Condition(Column("project_id"), Op.IN, params.project_ids),
        Condition(Column("day"), Op.GTE, windows[0][0]),
        Condition(Column("day"), Op.LT, windows[-1][1]),
        *conditions,
    ]
    day = Function("toUnixTimestamp", [Column("day")], "day_ts")
    # Seconds on the entity: Snuba's date function validators read a subquery's columns,
    # which repeat its group-by columns.
    per_day = Query(
        match=Entity(USER_DAYS_ENTITY),
        select=[
            Column("user_id"),
            day,
            Function("toUnixTimestamp", [Function("min", [Column("first_seen")])], "first_ts"),
        ],
        groupby=[Column("user_id"), Column("day")],
        where=where,
    )
    sessions = Query(
        match=Entity(USER_DAYS_ENTITY),
        select=[day, Function("uniqExactMerge", [Column("sessions")], "sessions")],
        groupby=[day],
        where=where,
    ).set_limit(len(windows) + 1)
    return per_day, sessions


def read_user_day_counts(
    params: SnubaParams,
    per_day: Query,
    sessions_query: Query,
    windows: Sequence[tuple[datetime, datetime]],
    range_start: datetime,
) -> tuple[UsageTotals, list[UsagePoint], list[RetentionCohort]]:
    """The usage numbers, counted in ClickHouse: one row of user counts back, whatever the
    number of users.

    `per_day` is a row per user and UTC day they were active (`user_id`, `day_ts`, and
    `first_ts`, their first session that day), from the per-user daily aggregate or straight
    from the session rows. Per user: the day of their first session and the days they were
    active. Every number of `compute_usage` is then a count of users matching a condition on
    those two, one `countIf` per number. Sessions per day are `sessions_query` (`day_ts`,
    `sessions`): a session has one user and one start, so it counts on one day."""
    days = len(windows)
    ts = [int(a.timestamp()) for a, _ in windows] + [int(windows[-1][1].timestamp())]
    first_in_range = next((i for i, (_, b) in enumerate(windows) if b > range_start), days - 1)
    per_user = Query(
        match=per_day,
        select=[
            Column("user_id"),
            Function("min", [Column("day_ts")], "first_day"),
            Function("groupArray", [Column("day_ts")], "active_days"),
        ],
        groupby=[Column("user_id")],
    )

    counts: dict[str, Function] = {}

    def active(a: int, b: int) -> Function:
        return _days_between("active_days", ts[a], ts[b])

    for d in range(first_in_range, days):
        counts[f"active_{d}"] = active(d, d + 1)
        counts[f"new_{d}"] = _and(active(d, d + 1), _first_between(ts[d], ts[d + 1]))
        if d >= 6:
            counts[f"week_{d}"] = active(d - 6, d + 1)
        if d >= 29:
            counts[f"month_{d}"] = active(d - 29, d + 1)
    counts["in_range"] = active(first_in_range, days)
    counts["new_in_range"] = _and(
        active(first_in_range, days),
        Function("greaterOrEquals", [Column("first_day"), ts[first_in_range]]),
    )
    counts["wau"] = active(max(0, days - 7), days)
    counts["mau"] = active(max(0, days - 30), days)
    week_count = min(WEEKS, days // 7)
    # Weeks of 7 days ending at the range's end, oldest first, as [start, end) day indexes.
    weeks = [
        (days - 7 * (week_count - k), days - 7 * (week_count - k - 1)) for k in range(week_count)
    ]
    if week_count >= 2:
        counts["came_back_base"] = active(*weeks[-2])
        counts["came_back"] = _and(active(*weeks[-2]), active(*weeks[-1]))
    for k in range(week_count - 1):
        cohort = _first_between(ts[weeks[k][0]], ts[weeks[k][1]])
        counts[f"cohort_{k}"] = cohort
        for j in range(k + 1, week_count):
            counts[f"cohort_{k}_{j}"] = _and(cohort, active(*weeks[j]))

    totals_query = Query(
        match=per_user,
        select=[Function("countIf", [condition], name) for name, condition in counts.items()],
    )
    count_result, session_result = bulk_snuba_queries(
        [_user_days_request(params, totals_query), _user_days_request(params, sessions_query)],
        referrer=Referrer.API_SESSIONS_V2_USAGE.value,
    )
    rows = count_result["data"]
    n = {name: _int(rows[0].get(name)) if rows else 0 for name in counts}
    index = {t: i for i, t in enumerate(ts[:-1])}
    day_sessions = [0] * days
    for row in session_result["data"]:
        i = index.get(_timestamp(row["day_ts"]))
        if i is not None:
            day_sessions[i] = _int(row["sessions"])

    history_start = windows[0][0] + timedelta(days=NEW_USER_HISTORY_DAYS)
    series: list[UsagePoint] = []
    for d in range(first_in_range, days):
        series.append(
            {
                "timestamp": ts[d],
                "sessions": day_sessions[d],
                "activeUsers": n[f"active_{d}"],
                "newUsers": n[f"new_{d}"],
                "returningUsers": n[f"active_{d}"] - n[f"new_{d}"],
                "weeklyActiveUsers": n[f"week_{d}"] if d >= 6 else None,
                "monthlyActiveUsers": n[f"month_{d}"] if d >= 29 else None,
                "incomplete": windows[d][0] < history_start,
            }
        )
    retention: list[RetentionCohort] = []
    for k in range(week_count - 1):
        cohort_users = n[f"cohort_{k}"]
        week_start = windows[weeks[k][0]][0]
        retention.append(
            {
                "week": int(week_start.timestamp()),
                "users": cohort_users,
                "retained": [
                    n[f"cohort_{k}_{j}"] / cohort_users if cohort_users else 0.0
                    for j in range(k + 1, week_count)
                ],
                "incomplete": week_start < history_start,
            }
        )
    dau = sum(p["activeUsers"] for p in series) / len(series) if series else 0.0
    came_back_base = n.get("came_back_base", 0)
    totals: UsageTotals = {
        "users": n["in_range"],
        "sessions": sum(day_sessions[first_in_range:]),
        "newUsers": n["new_in_range"],
        "returningUsers": n["in_range"] - n["new_in_range"],
        "newUsersIncomplete": windows[first_in_range][0] < history_start,
        "dailyActiveUsers": dau,
        "weeklyActiveUsers": n["wau"],
        "monthlyActiveUsers": n["mau"],
        "stickiness": dau / n["mau"] if n["mau"] else None,
        "cameBackNextWeek": n["came_back"] / came_back_base if came_back_base else None,
        "cameBackNextWeekBase": came_back_base,
    }
    return totals, series, retention


def _timestamp(value: Any) -> int:
    if isinstance(value, datetime):
        return int(value.timestamp())
    if isinstance(value, str):
        return int(datetime.fromisoformat(value).replace(tzinfo=UTC).timestamp())
    return int(value)


def compute_usage(
    users: Sequence[tuple[float | None, Sequence[int]]],
    windows: Sequence[tuple[datetime, datetime]],
    range_start: datetime,
    lookback_start: datetime,
) -> tuple[UsageTotals, list[UsagePoint], list[RetentionCohort]]:
    """The usage numbers from each user's first session and sessions per day window."""
    days = len(windows)
    first_in_range = next((i for i, (_, b) in enumerate(windows) if b > range_start), days - 1)
    history_start = lookback_start + timedelta(days=NEW_USER_HISTORY_DAYS)

    def first_day(first: float | None, activity: Sequence[int]) -> int | None:
        if first is not None:
            for i, (a, b) in enumerate(windows):
                if a.timestamp() <= first < b.timestamp():
                    return i
        return next((i for i, n in enumerate(activity) if n > 0), None)

    firsts = [first_day(first, activity) for first, activity in users]
    active = [{i for i, n in enumerate(activity) if n > 0} for _, activity in users]

    series: list[UsagePoint] = []
    for d in range(first_in_range, days):
        day_users = [u for u, days_active in enumerate(active) if d in days_active]
        new = sum(1 for u in day_users if firsts[u] == d)
        week = (
            sum(1 for days_active in active if any(d - 6 <= i <= d for i in days_active))
            if d >= 6
            else None
        )
        month = (
            sum(1 for days_active in active if any(d - 29 <= i <= d for i in days_active))
            if d >= 29
            else None
        )
        series.append(
            {
                "timestamp": int(windows[d][0].timestamp()),
                "sessions": sum(users[u][1][d] for u in day_users),
                "activeUsers": len(day_users),
                "newUsers": new,
                "returningUsers": len(day_users) - new,
                "weeklyActiveUsers": week,
                "monthlyActiveUsers": month,
                "incomplete": windows[d][0] < history_start,
            }
        )

    in_range = [
        u for u, days_active in enumerate(active) if any(i >= first_in_range for i in days_active)
    ]
    new_in_range = sum(1 for u in in_range if (firsts[u] or 0) >= first_in_range)
    last_week = set(range(max(0, days - 7), days))
    last_month = set(range(max(0, days - 30), days))
    wau = sum(1 for days_active in active if days_active & last_week)
    mau = sum(1 for days_active in active if days_active & last_month)
    dau = sum(p["activeUsers"] for p in series) / len(series) if series else 0.0

    # Weeks of 7 days ending at the range's end, oldest first.
    week_count = min(WEEKS, days // 7)
    weeks = [
        set(range(days - 7 * (week_count - k), days - 7 * (week_count - k - 1)))
        for k in range(week_count)
    ]
    came_back: float | None = None
    came_back_base = 0
    if week_count >= 2:
        before = [days_active for days_active in active if days_active & weeks[-2]]
        came_back_base = len(before)
        if before:
            came_back = sum(1 for days_active in before if days_active & weeks[-1]) / len(before)

    retention: list[RetentionCohort] = []
    for k in range(week_count - 1):
        cohort = [u for u, first in enumerate(firsts) if first is not None and first in weeks[k]]
        retained = [
            (sum(1 for u in cohort if active[u] & weeks[j]) / len(cohort)) if cohort else 0.0
            for j in range(k + 1, week_count)
        ]
        week_start = windows[min(weeks[k])][0]
        retention.append(
            {
                "week": int(week_start.timestamp()),
                "users": len(cohort),
                "retained": retained,
                "incomplete": week_start < history_start,
            }
        )

    totals: UsageTotals = {
        "users": len(in_range),
        "sessions": sum(sum(users[u][1][first_in_range:]) for u in in_range),
        "newUsers": new_in_range,
        "returningUsers": len(in_range) - new_in_range,
        "newUsersIncomplete": windows[first_in_range][0] < history_start,
        "dailyActiveUsers": dau,
        "weeklyActiveUsers": wau,
        "monthlyActiveUsers": mau,
        "stickiness": dau / mau if mau else None,
        "cameBackNextWeek": came_back,
        "cameBackNextWeekBase": came_back_base,
    }
    return totals, series, retention


def fetch_usage(params: SnubaParams, query: str, now: datetime | None = None) -> UsageStats:
    """Active users, new and returning, and weekly retention for the sessions `query` keeps.

    Counted in ClickHouse whatever the filter, so every user is counted and nothing is read
    per user in Python: from the per-user daily aggregate when the query only filters on
    release and environment, else from the session rows the aggregate is built from."""
    assert params.start is not None and params.end is not None
    now = now or datetime.now(UTC)
    end = params.end
    range_start = params.start
    # Look for first sessions as far back as rows are kept, and at least 4 weeks back for
    # the rolling month and the cohorts, within what is kept.
    lookback_start = max(now - RETENTION, min(range_start, end - timedelta(days=29)))
    windows = utc_day_windows(lookback_start, end)
    queries = _user_days_source(params, query, windows) or _session_rows_source(
        params, query, windows
    )
    if queries is None:
        # A filter neither can read (an array or boolean attribute): the per-user read.
        return _fetch_per_user(params, query, range_start, lookback_start, end)
    totals, series, retention = read_user_day_counts(
        params, queries[0], queries[1], windows, range_start
    )
    return {
        "totals": totals,
        "series": series,
        "retention": retention,
        "firstSeenSince": int(windows[0][0].timestamp()),
        "narrowed": False,
    }


def _user_days_source(
    params: SnubaParams, query: str, windows: Sequence[tuple[datetime, datetime]]
) -> tuple[Query, Query] | None:
    """The per-user daily aggregate's queries, or None when it can't answer: turned off, or a
    filter it does not keep."""
    if not options.get(USER_DAYS_OPTION) or params.organization_id is None:
        return None
    conditions = user_days_conditions(query)
    if conditions is None:
        return None
    if params.environments:
        conditions.append(Condition(Column("environment"), Op.IN, params.environment_names))
    return _user_days_queries(params, conditions, windows)


# The session updates the per-user daily aggregate counts (Snuba's 0074 migration,
# SESSION_ROWS_CONDITION): rows of individual sessions, with a start and a user.
_ROW_ATTRIBUTES = {
    "status": AttributeKey(name="session.status", type=AttributeKey.Type.TYPE_STRING),
    "started": AttributeKey(name="session.started", type=AttributeKey.Type.TYPE_DOUBLE),
    "user": AttributeKey(name="user.id", type=AttributeKey.Type.TYPE_STRING),
}
_NIL_SESSION = "00000000-0000-0000-0000-000000000000"


def _session_rows_source(
    params: SnubaParams, query: str, windows: Sequence[tuple[datetime, datetime]]
) -> tuple[Query, Query] | None:
    """The same per-user, per-day rows as the aggregate, read from the session rows (SnQL on
    `eap_items`) with the search as Sessions resolves it: a filter on any attribute, the
    sessions counted in ClickHouse. None when the filter has a part SnQL can't write."""
    if params.organization_id is None:
        return None
    resolver = Sessions.get_resolver(
        _snuba_params(params, start=windows[0][0], end=windows[-1][1]), _ROWS_CONFIG
    )
    where, having, _ = resolver.resolve_query_with_columns(query, [], None)
    if having is not None:
        return None
    try:
        search = eap_snql.condition(where) if where is not None else None
        status_exists = eap_snql.attribute(_ROW_ATTRIBUTES["status"])[1]
        started, started_exists = eap_snql.attribute(_ROW_ATTRIBUTES["started"])
        user, user_exists = eap_snql.attribute(_ROW_ATTRIBUTES["user"])
    except eap_snql.Unsupported:
        return None
    started_at = Function("toDateTime", [Function("toUInt32", [started])])
    where_clause = [
        Condition(Column("organization_id"), Op.EQ, params.organization_id),
        Condition(Column("project_id"), Op.IN, params.project_ids),
        Condition(Column("item_type"), Op.EQ, TraceItemType.TRACE_ITEM_TYPE_USER_SESSION),
        # Rows are written when an update arrives, after the session started: read from the
        # first day, and keep the sessions that started in the days.
        Condition(Column("timestamp"), Op.GTE, windows[0][0]),
        Condition(Column("timestamp"), Op.LT, windows[-1][1] + RETENTION),
        Condition(Column("session_id"), Op.NEQ, _NIL_SESSION),
        Condition(status_exists, Op.EQ, 1),
        Condition(started_exists, Op.EQ, 1),
        Condition(user_exists, Op.EQ, 1),
        Condition(user, Op.NEQ, ""),
        Condition(started_at, Op.GTE, windows[0][0]),
        Condition(started_at, Op.LT, windows[-1][1]),
    ]
    if search is not None:
        where_clause.append(Condition(search, Op.EQ, 1))
    day = Function("toUnixTimestamp", [Function("toStartOfDay", [started_at])], "day_ts")
    user_id = Function("toString", [user], "user_id")
    per_day = Query(
        match=Entity(EAP_ITEMS_ENTITY),
        select=[
            user_id,
            day,
            Function("toUnixTimestamp", [Function("min", [started_at])], "first_ts"),
        ],
        groupby=[user_id, day],
        where=where_clause,
    )
    sessions = Query(
        match=Entity(EAP_ITEMS_ENTITY),
        select=[day, Function("uniqExact", [Column("session_id")], "sessions")],
        groupby=[day],
        where=where_clause,
    ).set_limit(len(windows) + 1)
    return per_day, sessions


def _fetch_per_user(
    params: SnubaParams,
    query: str,
    range_start: datetime,
    lookback_start: datetime,
    end: datetime,
) -> UsageStats:
    """One row per user from the session rows, counted in Python, up to MAX_USERS: only for a
    filter on an attribute SnQL can't read (arrays, booleans)."""
    windows = day_windows(lookback_start, end)
    users, narrowed = read_user_days(
        _snuba_params(params, start=windows[0][0], end=end), query, windows
    )
    totals, series, retention = compute_usage(users, windows, range_start, windows[0][0])
    return {
        "totals": totals,
        "series": series,
        "retention": retention,
        "firstSeenSince": int(windows[0][0].timestamp()),
        "narrowed": narrowed,
    }
