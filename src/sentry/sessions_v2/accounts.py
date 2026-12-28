"""Account and tenant health: which customer accounts are having a bad time.

A B2B app tags each session with the account (customer, tenant, organization) it belongs to, a
session attribute set once at the start (`sentry_sdk.set_session_attribute("account.id", ...)`,
`Sentry.setSessionAttribute('account.id', ...)`). Every row of the session carries it, so session
rows grouped by it count each session once, like `user.id` on the Users page.

Each account is measured three ways over the range:

- its own numbers: sessions, users, unhealthy and crashed sessions, users affected, error events
  and issues (from error events tagged with the same attribute), markers tripped, a trend;
- against its own baseline: its unhealthy share in the 7 days before the range (or a period as
  long as the range, when that is longer);
- against every other account: its unhealthy share against the rest's over the same range.

Accounts are ranked by trouble: unhealthy sessions beyond what the all-accounts rate predicts for
an account that size, so a big account somewhat worse and a small one much worse both surface,
and an account with a handful of sessions doesn't top the list on one bad one.
"""

from __future__ import annotations

import logging
import math
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal, TypedDict

from django.utils import timezone

from sentry.exceptions import InvalidSearchQuery
from sentry.search.eap.occurrences.query_utils import build_escaped_term_filter
from sentry.search.events.types import SnubaParams
from sentry.sessions_v2.health_markers import DEFAULT_HEALTH_MARKER_IDS
from sentry.sessions_v2.marker_evaluation import (
    applicable_markers,
    session_marker_column,
    valid_markers,
)
from sentry.sessions_v2.models import HealthMarkerKind
from sentry.sessions_v2.users import (
    _CONFIG,
    CRASHED,
    ERRORED,
    LAST_SEEN,
    SESSIONS,
    UNHEALTHY,
    UNHEALTHY_USERS,
    USERS,
    _int,
    _iso,
    _run_errors,
    _run_sessions,
    _snuba_params,
    _str,
    activity_granularity,
)
from sentry.snuba.referrer import Referrer
from sentry.snuba.sessions_rpc import Sessions

logger = logging.getLogger(__name__)

# The session attribute that names a session's account, unless the request names another.
DEFAULT_ACCOUNT_KEY = "account.id"
# Session attributes an account key may be: a name of letters, digits and `._-:`.
_ACCOUNT_KEY = re.compile(r"^[A-Za-z][A-Za-z0-9_.:-]{0,99}$")
# Keys of an account's row that aren't accounts: the platform's own session attributes.
_RESERVED_KEYS = frozenset({"session.id", "session.status", "id", "trace", "timestamp"})
# The latest value of these describes an account keyed by `account.id`.
ACCOUNT_DETAIL_ATTRIBUTES = {"name": "account.name", "plan": "account.plan"}

# Accounts read and ranked per request, the most unhealthy sessions first.
RANK_POOL = 1000
# Fewest sessions for an account's rates to be compared.
MIN_SESSIONS = 10
# How far an account's unhealthy share must be off (z) and by how much (points) to be flagged.
FLAG_Z = 3.0
FLAG_POINTS = 0.02
BASELINE = timedelta(days=7)
# EAP's standard retention: a baseline isn't read from before it.
MAX_RETENTION = timedelta(days=30)

AccountStatus = Literal["degraded", "struggling", "healthy", "new"]
AccountSort = Literal["trouble", "change", "healthy", "sessions", "unhealthy", "users", "lastSeen"]
ACCOUNT_SORTS: tuple[AccountSort, ...] = (
    "trouble",
    "change",
    "healthy",
    "sessions",
    "unhealthy",
    "users",
    "lastSeen",
)
DEFAULT_ACCOUNT_SORT: AccountSort = "trouble"


def validate_account_key(key: str) -> str:
    """The account key, or InvalidSearchQuery when it can't be a session attribute."""
    key = key.strip()
    if not _ACCOUNT_KEY.match(key) or key in _RESERVED_KEYS:
        raise InvalidSearchQuery(f"{key!r} can't name an account.")
    return key


class AccountMarker(TypedDict):
    id: str
    name: str
    sessions: int


class AccountRow(TypedDict):
    account: str
    name: str | None
    plan: str | None
    sessions: int
    users: int
    unhealthy: int
    crashed: int
    errored: int
    affectedUsers: int
    healthyRate: float | None
    crashFreeRate: float | None
    # The same account in the baseline period, and the change in its healthy rate since.
    baselineSessions: int
    baselineHealthyRate: float | None
    change: float | None
    zBaseline: float | None
    # Every account together over the range, and how far this one is from the rest.
    allHealthyRate: float | None
    vsAll: float | None
    zAll: float | None
    # Unhealthy sessions beyond what the all-accounts rate expects of an account this size.
    excessUnhealthy: float
    status: AccountStatus
    errors: int
    issues: int
    lastSeen: str | None
    markers: list[AccountMarker]
    # Healthy rate per bucket over the range (None for a bucket without sessions).
    trend: list[float | None]


class AccountTotals(TypedDict):
    accounts: int
    sessions: int
    users: int
    healthyRate: float | None
    degraded: int
    struggling: int


@dataclass(frozen=True)
class _Numbers:
    sessions: float
    unhealthy: float

    @property
    def unhealthy_rate(self) -> float:
        return self.unhealthy / self.sessions if self.sessions else 0.0

    @property
    def healthy_rate(self) -> float | None:
        return 1 - self.unhealthy_rate if self.sessions else None


def _z(current: _Numbers, reference: _Numbers) -> float | None:
    """Two-proportion z of the unhealthy share: positive when `current` is worse."""
    if current.sessions < 1 or reference.sessions < 1:
        return None
    pooled = (current.unhealthy + reference.unhealthy) / (current.sessions + reference.sessions)
    variance = pooled * (1 - pooled) * (1 / current.sessions + 1 / reference.sessions)
    if variance <= 0:
        return None
    return (current.unhealthy_rate - reference.unhealthy_rate) / math.sqrt(variance)


def _round(value: float | None, digits: int = 4) -> float | None:
    return None if value is None else round(value, digits)


def _scope_query(key: str, query: str) -> str:
    return " ".join(part for part in (f"has:{key}", query.strip()) if part)


def baseline_params(params: SnubaParams) -> SnubaParams:
    """The period an account's range is compared with: the 7 days before it, or as long as the
    range when that is longer; never from before EAP's retention."""
    assert params.start is not None and params.end is not None
    length = max(BASELINE, params.end - params.start)
    start = max(params.start - length, timezone.now() - MAX_RETENTION)
    return _snuba_params(params, start=start, end=params.start, granularity_secs=None)


def _accounts_in(key: str, accounts: Sequence[str]) -> str:
    return build_escaped_term_filter(key, list(accounts))


def _numbers_by_account(
    params: SnubaParams, key: str, query: str, limit: int, referrer: str
) -> dict[str, _Numbers]:
    rows = _run_sessions(params, query, [key, SESSIONS, UNHEALTHY], None, limit, referrer)
    out: dict[str, _Numbers] = {}
    for row in rows:
        account = _str(row.get(key))
        if account is not None:
            out[account] = _Numbers(float(_int(row.get(SESSIONS))), float(_int(row.get(UNHEALTHY))))
    return out


def _status(
    numbers: _Numbers,
    baseline: _Numbers | None,
    rest: _Numbers,
    z_baseline: float | None,
    z_all: float | None,
) -> AccountStatus:
    if numbers.sessions < MIN_SESSIONS:
        return "healthy"
    if (
        baseline is not None
        and baseline.sessions >= MIN_SESSIONS
        and z_baseline is not None
        and z_baseline >= FLAG_Z
        and numbers.unhealthy_rate - baseline.unhealthy_rate >= FLAG_POINTS
    ):
        return "degraded"
    if (
        z_all is not None
        and z_all >= FLAG_Z
        and numbers.unhealthy_rate - rest.unhealthy_rate >= FLAG_POINTS
    ):
        return "struggling"
    if baseline is None or baseline.sessions == 0:
        return "new"
    return "healthy"


def _sort_key(sort: AccountSort, row: AccountRow) -> tuple[float, ...]:
    """Descending: the first row is the one the sort puts first."""
    last_seen = datetime.fromisoformat(row["lastSeen"]).timestamp() if row["lastSeen"] else 0.0
    match sort:
        case "trouble":
            flagged = 1.0 if row["status"] in ("degraded", "struggling") else 0.0
            return (flagged, row["excessUnhealthy"], row["unhealthy"])
        case "change":
            # The biggest drop first; accounts without a baseline last.
            change = row["change"]
            return (0.0 if change is None else 1.0, -(change or 0.0), row["sessions"])
        case "healthy":
            rate = row["healthyRate"]
            return (-(rate if rate is not None else 2.0), row["sessions"])
        case "sessions":
            return (float(row["sessions"]), last_seen)
        case "unhealthy":
            return (float(row["unhealthy"]), last_seen)
        case "users":
            return (float(row["affectedUsers"]), float(row["users"]))
        case "lastSeen":
            return (last_seen,)


def rank_accounts(
    params: SnubaParams, key: str, query: str, sort: AccountSort
) -> tuple[list[AccountRow], AccountTotals]:
    """Every account with sessions in range (up to RANK_POOL, the most unhealthy first), ranked
    by `sort`, without the per-account details, and the totals over every account."""
    key = validate_account_key(key)
    scope = _scope_query(key, query)
    referrer = Referrer.API_SESSIONS_V2_ACCOUNTS_LIST.value

    columns = [key, SESSIONS, USERS, UNHEALTHY, CRASHED, ERRORED, UNHEALTHY_USERS, LAST_SEEN]
    rows = _run_sessions(
        params, scope, columns, [f"-{UNHEALTHY}", f"-{SESSIONS}"], RANK_POOL, referrer
    )
    accounts_column = f"count_unique({key})"
    total_rows = _run_sessions(
        params, scope, [SESSIONS, USERS, UNHEALTHY, accounts_column], None, 1, referrer
    )
    total_row = total_rows[0] if total_rows else {}
    total = _Numbers(float(_int(total_row.get(SESSIONS))), float(_int(total_row.get(UNHEALTHY))))

    accounts = [account for row in rows if (account := _str(row.get(key))) is not None]
    baseline: dict[str, _Numbers] = {}
    if accounts:
        try:
            baseline = _numbers_by_account(
                baseline_params(params),
                key,
                f"{scope} {_accounts_in(key, accounts)}",
                len(accounts),
                Referrer.API_SESSIONS_V2_ACCOUNTS_BASELINE.value,
            )
        except InvalidSearchQuery:
            logger.info("sessions_v2.accounts.baseline_invalid")

    ranked = [
        _account_row(row, key, total, baseline.get(str(row[key])))
        for row in rows
        if _str(row.get(key)) is not None
    ]
    ranked.sort(key=lambda account_row: _sort_key(sort, account_row), reverse=True)
    totals: AccountTotals = {
        "accounts": _int(total_row.get(accounts_column)),
        "sessions": int(total.sessions),
        "users": _int(total_row.get(USERS)),
        "healthyRate": _round(total.healthy_rate),
        "degraded": sum(1 for account_row in ranked if account_row["status"] == "degraded"),
        "struggling": sum(1 for account_row in ranked if account_row["status"] == "struggling"),
    }
    return ranked, totals


def _account_row(
    row: dict[str, Any], key: str, total: _Numbers, base: _Numbers | None
) -> AccountRow:
    numbers = _Numbers(float(_int(row.get(SESSIONS))), float(_int(row.get(UNHEALTHY))))
    rest = _Numbers(total.sessions - numbers.sessions, total.unhealthy - numbers.unhealthy)
    z_baseline = _z(numbers, base) if base is not None else None
    z_all = _z(numbers, rest)
    healthy = numbers.healthy_rate
    base_healthy = base.healthy_rate if base is not None else None
    sessions = _int(row.get(SESSIONS))
    crashed = _int(row.get(CRASHED))
    return {
        "account": str(row[key]),
        "name": None,
        "plan": None,
        "sessions": sessions,
        "users": _int(row.get(USERS)),
        "unhealthy": int(numbers.unhealthy),
        "crashed": crashed,
        "errored": _int(row.get(ERRORED)),
        "affectedUsers": _int(row.get(UNHEALTHY_USERS)),
        "healthyRate": _round(healthy),
        "crashFreeRate": _round(1 - crashed / sessions) if sessions else None,
        "baselineSessions": int(base.sessions) if base is not None else 0,
        "baselineHealthyRate": _round(base_healthy),
        "change": (
            _round(healthy - base_healthy)
            if healthy is not None and base_healthy is not None
            else None
        ),
        "zBaseline": _round(z_baseline, 2),
        "allHealthyRate": _round(total.healthy_rate),
        "vsAll": (
            _round(healthy - rest.healthy_rate)
            if healthy is not None and rest.healthy_rate is not None
            else None
        ),
        "zAll": _round(z_all, 2),
        "excessUnhealthy": round(numbers.unhealthy - numbers.sessions * total.unhealthy_rate, 2),
        "status": _status(numbers, base, rest, z_baseline, z_all),
        "errors": 0,
        "issues": 0,
        "lastSeen": _iso(row.get(LAST_SEEN)),
        "markers": [],
        "trend": [],
    }


def fetch_accounts(
    params: SnubaParams,
    key: str,
    query: str,
    sort: AccountSort,
    offset: int,
    limit: int,
) -> tuple[list[AccountRow], AccountTotals]:
    """One page of accounts, ranked by `sort`, with their details, and the totals over every
    account."""
    key = validate_account_key(key)
    ranked, totals = rank_accounts(params, key, query, sort)
    page = ranked[offset : offset + limit]
    add_account_details(params, key, _scope_query(key, query), page)
    return page, totals


def add_account_details(params: SnubaParams, key: str, scope: str, page: list[AccountRow]) -> None:
    """What only the page's accounts need: names, error counts, markers and trends."""
    accounts = [row["account"] for row in page]
    if not accounts:
        return
    names = fetch_account_attributes(params, key, scope, accounts)
    errors = fetch_account_errors(params, key, accounts)
    markers = fetch_account_markers(params, key, scope, accounts)
    trends = fetch_account_trends(params, key, scope, accounts)
    for row in page:
        account = row["account"]
        row["name"] = names.get(account, {}).get("name")
        row["plan"] = names.get(account, {}).get("plan")
        row["errors"], row["issues"] = errors.get(account, (0, 0))
        row["markers"] = markers.get(account, [])
        row["trend"] = trends.get(account, [])


def fetch_account_attributes(
    params: SnubaParams, key: str, scope: str, accounts: Sequence[str]
) -> dict[str, dict[str, str | None]]:
    """Each account's latest name and plan, when sessions carry them."""
    if key != DEFAULT_ACCOUNT_KEY:
        return {}
    columns = {
        name: f"last({attribute},session.timestamp)"
        for name, attribute in ACCOUNT_DETAIL_ATTRIBUTES.items()
    }
    try:
        rows = _run_sessions(
            params,
            f"{scope} {_accounts_in(key, accounts)}",
            [key, *columns.values()],
            None,
            len(accounts),
            Referrer.API_SESSIONS_V2_ACCOUNTS_LIST.value,
        )
    except Exception:
        logger.exception("sessions_v2.accounts.attributes_failed")
        return {}
    return {
        str(row[key]): {name: _str(row.get(column)) for name, column in columns.items()}
        for row in rows
        if row.get(key)
    }


def fetch_account_errors(
    params: SnubaParams, key: str, accounts: Sequence[str]
) -> dict[str, tuple[int, int]]:
    """Each account's error events and the issues they are in, from error events tagged with the
    account key (`Sentry.setTag('account.id', ...)`): an SDK that only sets the session attribute
    gets zero, and the errored sessions still show."""
    try:
        rows = _run_errors(
            params,
            _accounts_in(key, accounts),
            [key, "group_id", "count()"],
            None,
            len(accounts) * 50,
            Referrer.API_SESSIONS_V2_ACCOUNTS_ERRORS.value,
        )
    except Exception:
        logger.exception("sessions_v2.accounts.errors_failed")
        return {}
    events: dict[str, int] = {}
    issues: dict[str, set[int]] = {}
    for row in rows:
        account = _str(row.get(key))
        if account is None:
            continue
        events[account] = events.get(account, 0) + _int(row.get("count()"))
        if row.get("group_id") not in (None, ""):
            issues.setdefault(account, set()).add(_int(row["group_id"]))
    return {account: (count, len(issues.get(account, ()))) for account, count in events.items()}


def _account_markers(params: SnubaParams) -> list[Any]:
    organization = params.organization
    if organization is None:
        return []
    return [
        marker
        for marker in valid_markers(params, applicable_markers(organization, params.project_ids))
        # Crashed and the other defaults restate a status the row already counts.
        if marker.kind != HealthMarkerKind.CONVERSATION
        and marker.id not in DEFAULT_HEALTH_MARKER_IDS
    ]


def fetch_account_markers(
    params: SnubaParams, key: str, scope: str, accounts: Sequence[str]
) -> dict[str, list[AccountMarker]]:
    """The health markers (saved ones and classifiers) each account's sessions tripped, with
    how many sessions each, the most first."""
    markers = _account_markers(params)
    if not markers:
        return {}
    columns = {marker.id: session_marker_column(marker) for marker in markers}
    try:
        rows = _run_sessions(
            params,
            f"{scope} {_accounts_in(key, accounts)}",
            [key, *columns.values()],
            None,
            len(accounts),
            Referrer.API_SESSIONS_V2_ACCOUNTS_MARKERS.value,
        )
    except Exception:
        logger.exception("sessions_v2.accounts.markers_failed")
        return {}
    out: dict[str, list[AccountMarker]] = {}
    for row in rows:
        hits: list[AccountMarker] = [
            {"id": marker.id, "name": marker.name, "sessions": count}
            for marker in markers
            if (count := _int(row.get(columns[marker.id]))) > 0
        ]
        out[str(row[key])] = sorted(hits, key=lambda hit: -hit["sessions"])
    return out


def _healthy(sessions: int, unhealthy: int) -> float | None:
    return round(1 - unhealthy / sessions, 4) if sessions else None


def fetch_account_trends(
    params: SnubaParams, key: str, scope: str, accounts: Sequence[str]
) -> dict[str, list[float | None]]:
    """Each account's healthy rate per bucket over the range."""
    series_params = _snuba_params(params, granularity_secs=activity_granularity(params))
    try:
        results = Sessions.run_top_events_timeseries_query(
            params=series_params,
            query_string=f"{scope} {_accounts_in(key, accounts)}",
            y_axes=[SESSIONS, UNHEALTHY],
            raw_groupby=[key],
            orderby=[f"-{SESSIONS}"],
            limit=len(accounts),
            include_other=False,
            referrer=Referrer.API_SESSIONS_V2_ACCOUNTS_TREND.value,
            config=_CONFIG,
            sampling_mode="HIGHEST_ACCURACY",
        )
    except Exception:
        logger.exception("sessions_v2.accounts.trend_failed")
        return {}
    out: dict[str, list[float | None]] = {}
    for account, result in results.items():
        data = result.data.get("data", []) if hasattr(result, "data") else []
        out[str(account)] = [
            _healthy(_int(point.get(SESSIONS)), _int(point.get(UNHEALTHY))) for point in data
        ]
    return out


# One account.


class AccountSeriesPoint(TypedDict):
    timestamp: int
    sessions: int
    healthyRate: float | None
    allHealthyRate: float | None


class AccountIssue(TypedDict):
    groupId: int
    title: str | None
    events: int


class AccountDetail(TypedDict):
    account: AccountRow
    totals: AccountTotals
    interval: int
    series: list[AccountSeriesPoint]
    issues: list[AccountIssue]


def fetch_account(
    params: SnubaParams, key: str, account: str, query: str = ""
) -> AccountDetail | None:
    """One account: its row as the list ranks it among every account, its healthy rate over time
    beside every account's, and the issues its error events are in."""
    key = validate_account_key(key)
    ranked, totals = rank_accounts(params, key, query, DEFAULT_ACCOUNT_SORT)
    row = next((candidate for candidate in ranked if candidate["account"] == account), None)
    if row is None:
        return None
    add_account_details(params, key, _scope_query(key, query), [row])

    scope = _scope_query(key, query)
    granularity = activity_granularity(params, 48)
    series_params = _snuba_params(params, granularity_secs=granularity)

    def series(query_string: str) -> list[dict[str, Any]]:
        try:
            result = Sessions.run_timeseries_query(
                params=series_params,
                query_string=query_string,
                y_axes=[SESSIONS, UNHEALTHY],
                referrer=Referrer.API_SESSIONS_V2_ACCOUNTS_DETAIL.value,
                config=_CONFIG,
                sampling_mode="HIGHEST_ACCURACY",
            )
        except InvalidSearchQuery:
            return []
        return list(result.data.get("data", []))

    mine = series(f"{scope} {_accounts_in(key, [account])}")
    everyone = {int(point["time"]): point for point in series(scope)}
    points: list[AccountSeriesPoint] = []
    for point in mine:
        timestamp = int(point["time"])
        other = everyone.get(timestamp, {})
        points.append(
            {
                "timestamp": timestamp,
                "sessions": _int(point.get(SESSIONS)),
                "healthyRate": _healthy(_int(point.get(SESSIONS)), _int(point.get(UNHEALTHY))),
                "allHealthyRate": _healthy(_int(other.get(SESSIONS)), _int(other.get(UNHEALTHY))),
            }
        )

    issues: list[AccountIssue] = []
    try:
        error_rows = _run_errors(
            params,
            _accounts_in(key, [account]),
            ["group_id", "title", "count()"],
            ["-count()"],
            20,
            Referrer.API_SESSIONS_V2_ACCOUNTS_DETAIL.value,
        )
    except Exception:
        logger.exception("sessions_v2.accounts.issues_failed")
        error_rows = []
    for error in error_rows:
        if error.get("group_id") in (None, ""):
            continue
        issues.append(
            {
                "groupId": _int(error["group_id"]),
                "title": _str(error.get("title")),
                "events": _int(error.get("count()")),
            }
        )

    return {
        "account": row,
        "totals": totals,
        "interval": granularity,
        "series": points,
        "issues": issues,
    }
