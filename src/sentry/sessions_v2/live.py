"""Live sessions: the sessions active right now.

A session is live when it has not ended and one of its updates was written in the last `window`
minutes (5 by default). It has ended when any of its rows is `exited`, `crashed` or `abnormal`, or
names a `session.end_reason`; `errored` and `unhandled` do not end it. A session that goes quiet
without ending drops out of live after `window` minutes, and SDKs end it after 30 minutes idle.

The sparkline counts a session as active from its start until its end, or until `window` minutes
after its last update.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any, TypedDict

from sentry.models.release import Release
from sentry.search.eap.occurrences.query_utils import build_escaped_term_filter
from sentry.search.eap.types import FieldsACL, SearchResolverConfig
from sentry.search.events.types import SnubaParams
from sentry.sessions_v2.query import SessionRow, fetch_sessions, normalize_session_id
from sentry.snuba.referrer import Referrer
from sentry.snuba.sessions_rpc import Sessions

DEFAULT_WINDOW_MINUTES = 5
WINDOW_MINUTES = (1, 5, 15, 30)
# How far back activity and the sparkline are read.
LOOKBACK = timedelta(hours=1)
SPARKLINE_BUCKET = timedelta(minutes=1)
# How far back a live session's own rows are read for its attributes: the browser SDK ends a
# session after 8 hours, so 24 covers every lifecycle short of a long-running process.
SESSION_LOOKBACK = timedelta(hours=24)
# Crashes this recent are shown beside the live sessions.
RECENT_CRASH_WINDOW = timedelta(minutes=15)
# Sessions read from the last hour, and live sessions returned whole.
MAX_ACTIVITY_SESSIONS = 1000
MAX_LIVE_SESSIONS = 100
MAX_RECENT_CRASHES = 10

ENDING_STATUSES = frozenset({"exited", "crashed", "abnormal"})
CRASH_STATUSES = frozenset({"crashed", "abnormal"})
NIL_SESSION_ID = "00000000-0000-0000-0000-000000000000"
# When a session's first row with errors was written.
FIRST_ERROR = "min_if(`session.errors:>0 OR session.status:errored`,session.timestamp)"

_CONFIG = SearchResolverConfig(
    auto_fields=False,
    disable_aggregate_extrapolation=True,
    fields_acl=FieldsACL(functions={"last", "collect_unique"}),
)


@dataclass
class _Activity:
    """What the last hour says about one session."""

    first: float
    last: float
    started: float | None = None
    ended_at: float | None = None
    statuses: set[str] = field(default_factory=set)
    last_error: float | None = None
    project_id: int | None = None
    release: str | None = None
    environment: str | None = None
    user_id: str | None = None

    @property
    def ended(self) -> bool:
        return self.ended_at is not None

    def active_until(self, window: timedelta) -> float:
        if self.ended_at is not None:
            return self.ended_at
        return self.last + window.total_seconds()


class LiveSessionRow(SessionRow):
    lastActivityAt: str
    erroringNow: bool


class LiveBreakdownRow(TypedDict):
    value: str | None
    sessions: int
    erroring: int
    # Releases only: when the release was first seen, so the newest can be told apart.
    firstSeen: str | None


class LiveSessions(TypedDict):
    windowMinutes: int
    now: str
    activeSessions: int
    activeUsers: int
    erroringSessions: int
    recentCrashCount: int
    series: list[tuple[int, int]]
    breakdowns: dict[str, list[LiveBreakdownRow]]
    sessions: list[LiveSessionRow]
    recentCrashes: list[LiveSessionRow]
    truncated: bool


def _number(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _session_id(value: Any) -> str | None:
    session_id = normalize_session_id(value) if isinstance(value, str) else None
    return None if session_id in (None, NIL_SESSION_ID) else session_id


def _str(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def fetch_activity(snuba_params: SnubaParams) -> tuple[dict[str, _Activity], bool]:
    """Each session's activity in `snuba_params`' range, from its own rows, and whether there
    were more sessions than were read."""
    latest = "session.sequence"
    rows = Sessions.run_table_query(
        params=snuba_params,
        query_string="",
        selected_columns=[
            "session.id",
            "min(project_id)",
            "min(session.started)",
            "min(session.timestamp)",
            "max(session.timestamp)",
            "max(session.errors)",
            FIRST_ERROR,
            "collect_unique(session.status)",
            f"last(session.end_reason,{latest})",
            f"last(release,{latest})",
            f"last(environment,{latest})",
            f"last(user.id,{latest})",
        ],
        orderby=["-max(session.timestamp)"],
        offset=0,
        limit=MAX_ACTIVITY_SESSIONS,
        referrer=Referrer.API_SESSIONS_V2_LIVE_SESSIONS.value,
        config=_CONFIG,
        sampling_mode="HIGHEST_ACCURACY",
    ).get("data", [])

    activity: dict[str, _Activity] = {}
    for row in rows:
        session_id = _session_id(row.get("session.id"))
        last = _number(row.get("max(session.timestamp)"))
        if session_id is None or last is None:
            continue
        entry = activity[session_id] = _Activity(
            first=_number(row.get("min(session.timestamp)")) or last,
            last=last,
            started=_number(row.get("min(session.started)")),
            statuses={
                status for status in row.get("collect_unique(session.status)") or [] if status
            },
            release=_str(row.get(f"last(release,{latest})")),
            environment=_str(row.get(f"last(environment,{latest})")),
            user_id=_str(row.get(f"last(user.id,{latest})")),
        )
        if entry.statuses & ENDING_STATUSES or _str(row.get(f"last(session.end_reason,{latest})")):
            entry.ended_at = last
        if (_number(row.get("max(session.errors)")) or 0) > 0 or "errored" in entry.statuses:
            # Relay keeps the update a session first errors in, so its time is the error's.
            entry.last_error = _number(row.get(FIRST_ERROR)) or last
        project_id = _number(row.get("min(project_id)"))
        entry.project_id = int(project_id) if project_id is not None else None

    return activity, len(rows) >= MAX_ACTIVITY_SESSIONS


def active_series(
    activity: dict[str, _Activity], start: datetime, end: datetime, window: timedelta
) -> list[tuple[int, int]]:
    """Sessions active in each minute from `start` to `end`, as (timestamp, count)."""
    step = SPARKLINE_BUCKET.total_seconds()
    first_bucket = int(start.timestamp() // step * step)
    buckets = list(range(first_bucket, int(end.timestamp()) + 1, int(step)))
    counts = [0] * len(buckets)
    for entry in activity.values():
        begin = min(entry.first, entry.started) if entry.started is not None else entry.first
        until = min(entry.active_until(window), end.timestamp())
        for index, bucket in enumerate(buckets):
            # Active at any moment of the bucket.
            if begin < bucket + step and until >= bucket:
                counts[index] += 1
    return list(zip(buckets, counts))


def _matching(snuba_params: SnubaParams, session_ids: Sequence[str], query: str) -> set[str]:
    """The sessions with a row matching `query`."""
    if not query or not session_ids:
        return set(session_ids)
    rows = Sessions.run_table_query(
        params=snuba_params,
        query_string=f"{build_escaped_term_filter('session.id', list(session_ids))} {query}",
        selected_columns=["session.id"],
        orderby=None,
        offset=0,
        limit=len(session_ids),
        referrer=Referrer.API_SESSIONS_V2_LIVE_FILTER.value,
        config=_CONFIG,
        sampling_mode="HIGHEST_ACCURACY",
    ).get("data", [])
    return {session_id for row in rows if (session_id := _session_id(row.get("session.id")))}


def _release_first_seen(organization_id: int, versions: Sequence[str]) -> dict[str, str]:
    releases = Release.objects.filter(organization_id=organization_id, version__in=versions)
    return {release.version: release.date_added.isoformat() for release in releases}


def _breakdown(values: dict[str, str | None], erroring: set[str]) -> list[LiveBreakdownRow]:
    sessions = Counter(values.values())
    errors = Counter(value for session_id, value in values.items() if session_id in erroring)
    return [
        {"value": value, "sessions": count, "erroring": errors[value], "firstSeen": None}
        for value, count in sorted(sessions.items(), key=lambda item: (-item[1], item[0] or ""))
    ]


def _live_row(
    session: SessionRow, entry: _Activity | None, now: datetime, window: timedelta
) -> LiveSessionRow:
    last = entry.last if entry is not None else None
    erroring = (
        entry is not None
        and not entry.ended
        and entry.last_error is not None
        and entry.last_error >= now.timestamp() - window.total_seconds()
    )
    return {
        **session,
        "lastActivityAt": (
            datetime.fromtimestamp(last, now.tzinfo).isoformat()
            if last is not None
            else session["lastSeenAt"] or now.isoformat()
        ),
        "erroringNow": erroring,
    }


def fetch_live_sessions(
    snuba_params: SnubaParams,
    now: datetime,
    window_minutes: int = DEFAULT_WINDOW_MINUTES,
    query: str = "",
) -> LiveSessions:
    """The sessions active in the last `window_minutes`, with what is happening to them."""
    window = timedelta(minutes=window_minutes)
    hour = replace(snuba_params, start=now - LOOKBACK, end=now)
    day = replace(snuba_params, start=now - SESSION_LOOKBACK, end=now)
    since = now.timestamp() - window.total_seconds()

    activity, truncated = fetch_activity(hour)
    if query:
        # The query is over session attributes, so it keeps the sessions with a matching row.
        matching = _matching(day, sorted(activity), query)
        activity = {key: entry for key, entry in activity.items() if key in matching}

    live_ids = sorted(
        (key for key, entry in activity.items() if not entry.ended and entry.last >= since),
        key=lambda key: -activity[key].last,
    )
    crash_since = now.timestamp() - RECENT_CRASH_WINDOW.total_seconds()
    crash_ids = sorted(
        (
            key
            for key, entry in activity.items()
            if entry.statuses & CRASH_STATUSES
            and entry.ended_at is not None
            and entry.ended_at >= crash_since
        ),
        key=lambda key: -(activity[key].ended_at or 0),
    )

    shown_ids = live_ids[:MAX_LIVE_SESSIONS]
    crash_shown = crash_ids[:MAX_RECENT_CRASHES]
    fetched = {
        session["sessionId"]: session
        for session in fetch_sessions(day, list(dict.fromkeys([*shown_ids, *crash_shown])))
    }

    erroring = {
        key
        for key in live_ids
        if (last_error := activity[key].last_error) is not None and last_error >= since
    }
    live = {key: activity[key] for key in live_ids}
    releases = _breakdown({key: entry.release for key, entry in live.items()}, erroring)
    organization = snuba_params.organization
    if organization is not None:
        first_seen = _release_first_seen(
            organization.id, [row["value"] for row in releases if row["value"]]
        )
        for row in releases:
            row["firstSeen"] = first_seen.get(row["value"] or "")

    return {
        "windowMinutes": window_minutes,
        "now": now.isoformat(),
        "activeSessions": len(live_ids),
        "activeUsers": len({entry.user_id for entry in live.values() if entry.user_id}),
        "erroringSessions": len(erroring),
        "recentCrashCount": len(crash_ids),
        "series": active_series(activity, now - LOOKBACK, now, window),
        "breakdowns": {
            "project": _breakdown(
                {
                    key: str(entry.project_id) if entry.project_id is not None else None
                    for key, entry in live.items()
                },
                erroring,
            ),
            "release": releases,
            "environment": _breakdown(
                {key: entry.environment for key, entry in live.items()}, erroring
            ),
        },
        "sessions": [
            _live_row(fetched[key], activity[key], now, window)
            for key in shown_ids
            if key in fetched
        ],
        "recentCrashes": [
            _live_row(fetched[key], activity[key], now, window)
            for key in crash_shown
            if key in fetched
        ],
        "truncated": truncated or len(live_ids) > len(shown_ids),
    }
