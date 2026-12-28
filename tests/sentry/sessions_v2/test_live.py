from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock, patch

from sentry.search.events.types import SnubaParams
from sentry.sessions_v2 import live
from sentry.snuba.referrer import Referrer
from sentry.testutils.cases import TestCase

NOW = datetime(2024, 12, 22, 10, 0, tzinfo=UTC)
T = NOW.timestamp()

ACTIVE = "11111111-1111-4111-8111-111111111111"
ENDED = "22222222-2222-4222-8222-222222222222"
CRASHED = "33333333-3333-4333-8333-333333333333"
IDLE = "44444444-4444-4444-8444-444444444444"


def session_row(session_id: str, **overrides: Any) -> dict[str, Any]:
    return {
        "session.id": session_id.replace("-", ""),
        "min(project_id)": 4.0,
        "min(session.started)": T - 600,
        "min(session.timestamp)": T - 600,
        "max(session.timestamp)": T - 600,
        "max(session.errors)": 0.0,
        "collect_unique(session.status)": ["ok"],
        "last(session.end_reason,session.sequence)": None,
        "last(release,session.sequence)": "shop@2.4.0",
        "last(environment,session.sequence)": "production",
        "last(user.id,session.sequence)": f"user-{session_id[:4]}",
        **overrides,
    }


def fetched(session_id: str, **overrides: Any) -> dict[str, Any]:
    return {
        "sessionId": session_id,
        "projectId": 4,
        "status": "ok",
        "errors": 0,
        "startedAt": "2026-12-22T09:50:00+00:00",
        "lastSeenAt": "2026-12-22T09:50:00+00:00",
        "release": "shop@2.4.0",
        "environment": "production",
        "user": None,
        "markers": [],
        **overrides,
    }


@patch("sentry.sessions_v2.live.fetch_sessions")
@patch("sentry.sessions_v2.live.Sessions.run_table_query")
class FetchLiveSessionsTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.params = SnubaParams(
            start=NOW - timedelta(days=1),
            end=NOW,
            organization=self.organization,
            projects=[self.project],
        )

    def setup_reads(
        self,
        sessions: MagicMock,
        fetch: MagicMock,
    ) -> None:
        sessions.return_value = {
            "data": [
                # Started 10 minutes ago, its error update 30 seconds ago.
                session_row(
                    ACTIVE,
                    **{
                        "max(session.timestamp)": T - 30,
                        "max(session.errors)": 1.0,
                        live.FIRST_ERROR: T - 30,
                        "collect_unique(session.status)": ["ok", "errored"],
                    },
                ),
                # Ended cleanly a minute ago.
                session_row(
                    ENDED,
                    **{
                        "max(session.timestamp)": T - 60,
                        "collect_unique(session.status)": ["ok", "exited"],
                        "last(session.end_reason,session.sequence)": "explicit",
                    },
                ),
                # Crashed two minutes ago.
                session_row(
                    CRASHED,
                    **{
                        "max(session.timestamp)": T - 120,
                        "collect_unique(session.status)": ["ok", "crashed"],
                        "last(release,session.sequence)": "shop@2.5.0",
                    },
                ),
                # Not ended, but nothing for 20 minutes.
                session_row(IDLE, **{"max(session.timestamp)": T - 1200}),
            ]
        }
        fetch.side_effect = lambda params, ids, *args: [
            fetched(
                session_id,
                errors=1 if session_id == ACTIVE else 0,
                status="crashed" if session_id == CRASHED else "ok",
            )
            for session_id in ids
        ]

    def test_live_sessions(
        self,
        sessions: MagicMock,
        fetch: MagicMock,
    ) -> None:
        self.setup_reads(sessions, fetch)

        result = live.fetch_live_sessions(self.params, NOW, window_minutes=5)

        assert [row["sessionId"] for row in result["sessions"]] == [ACTIVE]
        assert result["activeSessions"] == 1
        assert result["activeUsers"] == 1
        assert result["erroringSessions"] == 1
        assert result["sessions"][0]["erroringNow"]
        assert result["sessions"][0]["lastActivityAt"] == "2024-12-22T09:59:30+00:00"
        assert result["recentCrashCount"] == 1
        assert [row["sessionId"] for row in result["recentCrashes"]] == [CRASHED]
        assert result["breakdowns"]["release"] == [
            {"value": "shop@2.4.0", "sessions": 1, "erroring": 1, "firstSeen": None},
        ]
        assert result["breakdowns"]["project"] == [
            {"value": "4", "sessions": 1, "erroring": 1, "firstSeen": None}
        ]
        assert not result["truncated"]

        # Activity is read over the last hour, the sessions themselves over the last day.
        hour = sessions.call_args.kwargs["params"]
        assert (hour.start, hour.end) == (NOW - timedelta(hours=1), NOW)
        day = fetch.call_args[0][0]
        assert (day.start, day.end) == (NOW - timedelta(hours=24), NOW)

    def test_window(
        self,
        sessions: MagicMock,
        fetch: MagicMock,
    ) -> None:
        self.setup_reads(sessions, fetch)

        result = live.fetch_live_sessions(self.params, NOW, window_minutes=30)

        assert {row["sessionId"] for row in result["sessions"]} == {ACTIVE, IDLE}

    def test_query_keeps_matching_sessions(
        self,
        sessions: MagicMock,
        fetch: MagicMock,
    ) -> None:
        self.setup_reads(sessions, fetch)
        activity_rows = sessions.return_value

        def run(**kwargs: Any) -> dict[str, Any]:
            if kwargs["referrer"] == Referrer.API_SESSIONS_V2_LIVE_FILTER.value:
                assert kwargs["query_string"].endswith(" release:shop@2.4.0")
                return {"data": [{"session.id": ACTIVE.replace("-", "")}]}
            return activity_rows

        sessions.side_effect = run

        result = live.fetch_live_sessions(self.params, NOW, query="release:shop@2.4.0")

        assert [row["sessionId"] for row in result["sessions"]] == [ACTIVE]

    def test_an_old_error_is_not_erroring_now(
        self,
        sessions: MagicMock,
        fetch: MagicMock,
    ) -> None:
        self.setup_reads(sessions, fetch)
        # Errored 20 minutes ago; its later updates carry the error count on.
        sessions.return_value["data"][0].update(
            {
                "max(session.timestamp)": T - 30,
                live.FIRST_ERROR: T - 1200,
            }
        )

        result = live.fetch_live_sessions(self.params, NOW, window_minutes=5)

        active = next(row for row in result["sessions"] if row["sessionId"] == ACTIVE)
        assert not active["erroringNow"]
        assert result["erroringSessions"] == 0


class ActiveSeriesTest(TestCase):
    def test_counts_sessions_active_in_each_minute(self) -> None:
        start = NOW - timedelta(minutes=5)
        activity = {
            # Active through the whole range.
            "a": live._Activity(first=T - 600, last=T - 10, started=T - 900),
            # Ended at the start of the third minute: active in it, not after.
            "b": live._Activity(first=T - 400, last=T - 180, ended_at=T - 180),
            # First seen in the second minute, last seen at its start, counted for a minute
            # after, up to the start of the third.
            "c": live._Activity(first=T - 230, last=T - 230),
        }

        series = live.active_series(activity, start, NOW, timedelta(minutes=1))

        assert [timestamp for timestamp, _ in series] == [int(T) - 300 + 60 * i for i in range(6)]
        assert [count for _, count in series] == [2, 3, 3, 1, 1, 1]
