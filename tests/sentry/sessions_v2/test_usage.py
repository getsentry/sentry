"""Unit tests of the Usage view's numbers, with the Snuba read mocked: they never touch ClickHouse."""

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import patch

from sentry.search.events.types import SnubaParams
from sentry.sessions_v2 import usage
from sentry.testutils.cases import TestCase

END = datetime(2024, 3, 12, 12, 0, tzinfo=UTC)
DAYS = 28


def windows() -> list[tuple[datetime, datetime]]:
    return usage.day_windows(END - timedelta(days=DAYS), END)


def user(first_day: int, active_days: set[int]) -> tuple[float, list[int]]:
    """A user first seen on `first_day` (an index into the windows) and active on `active_days`."""
    w = windows()
    return (
        (w[first_day][0] + timedelta(hours=1)).timestamp(),
        [1 if i in active_days else 0 for i in range(len(w))],
    )


class DayWindowsTest(TestCase):
    def test_windows_end_at_the_range_end(self) -> None:
        w = windows()
        assert len(w) == DAYS
        assert w[-1] == (END - timedelta(days=1), END)
        assert w[0][0] == END - timedelta(days=DAYS)

    def test_a_partial_day_rounds_up(self) -> None:
        w = usage.day_windows(END - timedelta(days=2, hours=3), END)
        assert len(w) == 3


class ComputeUsageTest(TestCase):
    def compute(
        self, users: Sequence[tuple[float | None, Sequence[int]]], range_days: int = 7
    ) -> tuple[usage.UsageTotals, list[usage.UsagePoint], list[usage.RetentionCohort]]:
        w = windows()
        return usage.compute_usage(users, w, END - timedelta(days=range_days), w[0][0])

    def test_new_and_returning_per_day(self) -> None:
        last = DAYS - 1
        totals, series, _ = self.compute(
            [
                user(0, {0, last}),  # an old user back today
                user(last, {last}),  # new today
                user(last - 3, {last - 3}),  # new 3 days ago, not today
            ]
        )
        today = series[-1]
        assert today["activeUsers"] == 2
        assert today["newUsers"] == 1
        assert today["returningUsers"] == 1
        assert today["sessions"] == 2
        assert not today["incomplete"]
        assert len(series) == 7
        assert totals["users"] == 3
        assert totals["newUsers"] == 2
        assert totals["returningUsers"] == 1
        assert not totals["newUsersIncomplete"]

    def test_rolling_week_and_month(self) -> None:
        last = DAYS - 1
        _, series, _ = self.compute(
            [user(0, {0}), user(last - 6, {last - 6}), user(last, {last})], range_days=DAYS
        )
        today = series[-1]
        # The week is the 7 days ending today: the user 6 days ago counts, day 0's doesn't.
        assert today["weeklyActiveUsers"] == 2
        # 28 days of history is not a 30-day month.
        assert today["monthlyActiveUsers"] is None
        # Early days have no full week behind them.
        assert series[0]["weeklyActiveUsers"] is None
        assert series[0]["incomplete"]

    def test_came_back_next_week(self) -> None:
        last = DAYS - 1
        week_before = last - 10
        totals, _, _ = self.compute(
            [
                user(0, {week_before, last}),
                user(0, {week_before}),
                user(0, {week_before, last - 1}),
                user(0, {last}),  # only last week: not in the base
            ]
        )
        assert totals["cameBackNextWeekBase"] == 3
        assert totals["cameBackNextWeek"] == 2 / 3

    def test_weekly_retention_cohorts(self) -> None:
        # Four weeks: days 0-6, 7-13, 14-20, 21-27.
        totals, _, retention = self.compute(
            [
                user(1, {1, 8, 15, 22}),
                user(2, {2, 9}),
                user(3, {3}),
                user(8, {8, 15}),
            ]
        )
        assert [c["users"] for c in retention] == [3, 1, 0]
        assert retention[0]["retained"] == [2 / 3, 1 / 3, 1 / 3]
        assert retention[0]["incomplete"]
        assert retention[1]["retained"] == [1.0, 0.0]
        assert retention[2]["retained"] == [0.0]
        assert not retention[1]["incomplete"]

    def test_stickiness_is_daily_over_monthly(self) -> None:
        totals, series, _ = self.compute([user(0, set(range(DAYS))), user(0, {0})])
        assert totals["dailyActiveUsers"] == 1.0
        assert totals["monthlyActiveUsers"] == 2
        assert totals["stickiness"] == 0.5

    def test_no_users(self) -> None:
        totals, series, retention = self.compute([])
        assert totals["users"] == 0
        assert totals["stickiness"] is None
        assert totals["cameBackNextWeek"] is None
        assert all(point["activeUsers"] == 0 for point in series)
        assert all(cohort["users"] == 0 for cohort in retention)

    def test_first_seen_missing_falls_back_to_first_active_day(self) -> None:
        last = DAYS - 1
        totals, series, _ = self.compute([(None, [1 if i == last else 0 for i in range(DAYS)])])
        assert series[-1]["newUsers"] == 1


class FetchUsageTest(TestCase):
    def test_reads_back_to_the_lookback_and_counts_the_range(self) -> None:
        params = SnubaParams(start=END - timedelta(days=7), end=END, projects=[])
        calls: list[tuple[Any, ...]] = []

        def run_sessions(
            p: SnubaParams,
            query: str,
            columns: list[str],
            orderby: list[str] | None,
            limit: int,
            referrer: str,
            offset: int = 0,
            **kwargs: Any,
        ) -> list[dict[str, Any]]:
            calls.append((p.start, p.end, query, len(columns), offset))
            return [
                {"user.id": "a", usage.FIRST_SEEN: (END - timedelta(hours=2)).timestamp()}
                | {column: 1 for column in columns[3:][-1:]},
                {"user.id": None},
            ]

        with patch.object(usage, "_run_sessions", side_effect=run_sessions):
            out = usage.fetch_usage(params, "release:4.10.0", now=END)

        (start, end, query, column_count, offset) = calls[0]
        assert end == END
        assert start == END - timedelta(days=29)
        assert query == "has:user.id release:4.10.0"
        assert column_count == 3 + 29
        assert out["totals"]["users"] == 1
        assert out["totals"]["newUsers"] == 1
        assert out["series"][-1]["activeUsers"] == 1
        assert len(out["series"]) == 7
        assert not out["narrowed"]


class UserDaysConditionsTest(TestCase):
    def test_release_and_environment_become_conditions(self) -> None:
        conditions = usage.user_days_conditions("release:4.10.0 !environment:staging")
        assert conditions is not None
        assert [(c.lhs.name, c.op.value, c.rhs) for c in conditions] == [
            ("release", "=", "4.10.0"),
            ("environment", "!=", "staging"),
        ]

    def test_lists(self) -> None:
        conditions = usage.user_days_conditions("release:[4.9.0,4.10.0]")
        assert conditions is not None
        assert conditions[0].op.value == "IN"
        assert conditions[0].rhs == ["4.9.0", "4.10.0"]

    def test_empty_query(self) -> None:
        assert usage.user_days_conditions("") == []

    def test_has_is_not_empty(self) -> None:
        # The aggregate keeps a missing release or environment as ''.
        conditions = usage.user_days_conditions("has:release")
        assert conditions is not None
        assert [(c.lhs.name, c.op.value, c.rhs) for c in conditions] == [("release", "!=", "")]

    def test_anything_else_reads_session_rows(self) -> None:
        for query in (
            "cli.invoked_by:human",
            "release:4.10.0 cli.command:issue.list",
            "release:4.*",
            "release:a OR release:b",
            "(release:a)",
            "free text",
        ):
            assert usage.user_days_conditions(query) is None, query


class UtcDayWindowsTest(TestCase):
    def test_utc_days_hold_the_range(self) -> None:
        w = usage.utc_day_windows(END - timedelta(days=2), END)
        # END is 12:00: the days start at midnight, the last one holds END.
        assert w[0][0] == datetime(2024, 3, 10, tzinfo=UTC)
        assert w[-1] == (datetime(2024, 3, 12, tzinfo=UTC), datetime(2024, 3, 13, tzinfo=UTC))
        assert len(w) == 3

    def test_midnight_end_is_exclusive(self) -> None:
        end = datetime(2024, 3, 12, tzinfo=UTC)
        w = usage.utc_day_windows(end - timedelta(days=7), end)
        assert len(w) == 7
        assert w[-1][1] == end


class FetchFromUserDaysTest(TestCase):
    def params(self) -> SnubaParams:
        return SnubaParams(
            start=END - timedelta(days=7),
            end=END,
            projects=[self.project],
            organization=self.organization,
        )

    def snuba(self, counts: dict[str, int], sessions: list[dict[str, Any]]) -> Any:
        calls: list[Any] = []

        def bulk(requests: list[Any], referrer: str | None = None, **kwargs: Any) -> list[Any]:
            calls.append(requests)
            return [{"data": [counts]}, {"data": sessions}]

        return calls, bulk

    def test_counts_users_in_clickhouse(self) -> None:
        w = usage.utc_day_windows(END - timedelta(days=29), END)
        last = len(w) - 1
        counts = {
            f"active_{last}": 5,
            f"new_{last}": 3,
            f"week_{last}": 9,
            "in_range": 12,
            "new_in_range": 4,
            "wau": 12,
            "mau": 20,
            "came_back_base": 10,
            "came_back": 7,
            "cohort_0": 6,
            "cohort_0_1": 3,
        }
        sessions = [{"day_ts": int(w[last][0].timestamp()), "sessions": 11}]
        calls, bulk = self.snuba(counts, sessions)
        with patch.object(usage, "bulk_snuba_queries", side_effect=bulk):
            out = usage.fetch_usage(self.params(), "release:4.10.0", now=END)
        assert len(calls) == 1
        counts_query, sessions_query = (r.query for r in calls[0])
        sql = str(counts_query)
        assert "MATCH (eap_session_user_days)" in sql
        assert "release = '4.10.0'" in sql
        assert f"organization_id = {self.organization.id}" in sql
        assert f"project_id IN array({self.project.id})" in sql
        # One row of counts: no GROUP BY at the top level.
        assert sql.rstrip().split("}")[-1].count(" BY ") == 0
        assert "countIf(arrayExists" in sql
        assert "uniqExactMerge(sessions)" in str(sessions_query)
        today = out["series"][-1]
        assert today["activeUsers"] == 5
        assert today["newUsers"] == 3
        assert today["returningUsers"] == 2
        assert today["weeklyActiveUsers"] == 9
        assert today["sessions"] == 11
        totals = out["totals"]
        assert totals["users"] == 12
        assert totals["newUsers"] == 4
        assert totals["returningUsers"] == 8
        assert totals["sessions"] == 11
        assert totals["monthlyActiveUsers"] == 20
        assert totals["cameBackNextWeek"] == 0.7
        assert out["retention"][0]["users"] == 6
        assert out["retention"][0]["retained"][0] == 0.5
        assert not out["narrowed"]
        assert out["firstSeenSince"] == int(w[0][0].timestamp())
        assert len(out["series"]) == 8  # the UTC days holding the 7-day range

    def test_counts_match_compute_usage(self) -> None:
        # The countIf conditions count what compute_usage counts from per-user rows: run both
        # over the same users, evaluating each condition in Python.
        w = usage.utc_day_windows(END - timedelta(days=29), END)
        days = len(w)
        starts = [int(a.timestamp()) for a, _ in w] + [int(w[-1][1].timestamp())]
        people = [
            (0, {0, 8, days - 1}),
            (days - 4, {days - 4}),
            (2, {2, 9, 16, days - 8}),
            (days - 1, {days - 1}),
            (10, {10, days - 9, days - 2}),
        ]
        rows = [(starts[f], [starts[d] for d in active]) for f, active in people]

        def evaluate(expression: Any, first_day: int, active_days: list[int]) -> bool:
            name = expression.function
            params = expression.parameters
            if name == "and":
                return all(evaluate(p, first_day, active_days) for p in params)
            if name == "arrayExists":
                body = params[0].transformation
                return any(evaluate(body, first_day, [x]) for x in active_days)
            lhs = params[0]
            value = active_days[0] if getattr(lhs, "name", None) == "x" else first_day
            return value >= params[1] if name == "greaterOrEquals" else value < params[1]

        def bulk(requests: list[Any], referrer: str | None = None, **kwargs: Any) -> list[Any]:
            counts_query = requests[0].query
            counts = {
                f.alias: sum(evaluate(f.parameters[0], first, active) for first, active in rows)
                for f in counts_query.select
            }
            return [{"data": [counts]}, {"data": []}]

        with patch.object(usage, "bulk_snuba_queries", side_effect=bulk):
            out = usage.fetch_usage(self.params(), "", now=END)
        expected = usage.compute_usage(
            [
                (float(starts[f]), [1 if i in active else 0 for i in range(days)])
                for f, active in people
            ],
            w,
            END - timedelta(days=7),
            w[0][0],
        )
        totals, series, retention = expected
        for key in (
            "users",
            "newUsers",
            "returningUsers",
            "weeklyActiveUsers",
            "monthlyActiveUsers",
            "cameBackNextWeek",
            "cameBackNextWeekBase",
            "dailyActiveUsers",
            "stickiness",
        ):
            assert out["totals"][key] == totals[key], key
        assert [{k: v for k, v in p.items() if k != "sessions"} for p in out["series"]] == [
            {k: v for k, v in p.items() if k != "sessions"} for p in series
        ]
        assert out["retention"] == retention

    def test_environments_of_the_request_are_a_condition(self) -> None:
        env = self.create_environment(project=self.project, name="production")
        params = self.params()
        params.environments = [env]
        calls, bulk = self.snuba({}, [])
        with patch.object(usage, "bulk_snuba_queries", side_effect=bulk):
            usage.fetch_usage(params, "", now=END)
        assert "environment IN array('production')" in str(calls[0][0].query)

    def test_other_filters_count_session_rows_in_clickhouse(self) -> None:
        # Any other filter: the same counts, from the session rows, never a row per user.
        calls, bulk = self.snuba({"in_range": 3}, [])
        with (
            patch.object(usage, "bulk_snuba_queries", side_effect=bulk),
            patch.object(usage, "_run_sessions") as rows,
        ):
            out = usage.fetch_usage(self.params(), "cli.invoked_by:human", now=END)
        rows.assert_not_called()
        assert out["totals"]["users"] == 3
        assert not out["narrowed"]
        counts_query, sessions_query = (r.query for r in calls[0])
        sql = str(counts_query)
        assert "MATCH (eap_items)" in sql
        assert "eap_session_user_days" not in sql
        # The search, as the session rows' attribute, and only rows of sessions with a user.
        assert "attributes_string[cli.invoked_by]" in sql and "'human'" in sql
        assert "item_type = 12" in sql
        assert "mapContains(attributes_string_" in sql
        assert "countIf(arrayExists" in sql
        assert "uniqExact(session_id)" in str(sessions_query)

    def test_turned_off_counts_session_rows(self) -> None:
        calls, bulk = self.snuba({}, [])
        with (
            self.options({usage.USER_DAYS_OPTION: False}),
            patch.object(usage, "bulk_snuba_queries", side_effect=bulk),
            patch.object(usage, "_run_sessions") as rows,
        ):
            usage.fetch_usage(self.params(), "", now=END)
        rows.assert_not_called()
        assert "MATCH (eap_items)" in str(calls[0][0].query)

    def test_filters_snql_cannot_write_read_per_user(self) -> None:
        # An array attribute: the per-user read, as before, capped and saying so.
        calls, bulk = self.snuba({}, [])
        with (
            patch.object(usage, "bulk_snuba_queries", side_effect=bulk),
            patch.object(usage, "_session_rows_source", return_value=None),
            patch.object(usage, "_run_sessions", return_value=[]) as rows,
        ):
            out = usage.fetch_usage(self.params(), "os.name:Linux", now=END)
        assert calls == []
        assert rows.called
        assert out["narrowed"] is False
