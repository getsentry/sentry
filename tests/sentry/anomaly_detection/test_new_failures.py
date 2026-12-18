from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any
from unittest import mock

from snuba_sdk import And, Column, Condition, Direction, Function, Limit, Op, Or, OrderBy, Query

from sentry.anomaly_detection.contracts import (
    ChangeType,
    Episode,
    Metric,
    SeriesKey,
    Service,
    Signal,
    utc_minute,
)
from sentry.anomaly_detection.inputs import new_failures
from sentry.anomaly_detection.inputs.measurements import ERROR_USER
from sentry.anomaly_detection.inputs.query import error_env
from sentry.grouping.grouptype import ErrorGroupType
from sentry.models.group import Group, GroupStatus
from sentry.snuba.referrer import Referrer
from sentry.testutils.cases import TestCase
from sentry.types.group import GroupSubStatus
from sentry.utils.snuba import UnqualifiedQueryError

START = utc_minute(2025, 10, 1)
MINUTE = timedelta(minutes=1)


def _where_all(query: Query, lhs: Column | Function) -> list[Condition]:
    return [
        condition
        for condition in query.where or ()
        if isinstance(condition, Condition) and condition.lhs == lhs
    ]


def _where(query: Query, lhs: Column | Function) -> Condition:
    (condition,) = _where_all(query, lhs)
    return condition


def _candidate(
    group: Group, users: int, *, env: str = "prod", prior: int = 0, interval: int | None = None
) -> dict[str, Any]:
    return {
        "env": env,
        "group_id": group.id,
        "users": users,
        "count()": users,
        "prior_users": prior,
        "interval_users": users - prior if interval is None else interval,
    }


def _new(group: Group, title: str | None = None, *, events: int = 1) -> dict[str, Any]:
    """A discovery row: the group was first received when it was first seen."""
    return {
        "group_id": group.id,
        "onset": group.first_seen.isoformat(),
        "events": events,
        "first_title": group.message if title is None else title,
    }


# The environment discovery reply that precedes each project's candidate query.
PROD = [{"env": "prod"}]


class TestNewFailures(TestCase):
    def _group(
        self, first_seen: datetime, message: str = "Checkout failed", **kwargs: Any
    ) -> Group:
        return self.create_group(
            project=self.project,
            first_seen=first_seen,
            message=message,
            **kwargs,
        )

    def _collect(
        self,
        thresholds: new_failures.NewFailureThresholds | Mapping[Service, float],
        start: datetime,
        end: datetime,
    ) -> list[Episode]:
        return new_failures.collect_new_failure_modes(
            self.organization, [self.project], thresholds, start, end
        )

    def test_merges_title_and_crosses_on_distinct_users_by_receive_time(self) -> None:
        first_seen = START - MINUTE
        first = self._group(first_seen)
        second = self._group(first_seen)
        other = self.create_group(
            project=self.project,
            first_seen=first_seen,
            type=ErrorGroupType.type_id + 1,
            create_open_period=False,
        )
        project = self.project.id
        end = START + 2 * MINUTE
        with mock.patch.object(
            new_failures,
            "run_errors",
            side_effect=[
                [_new(first, events=2), _new(second), _new(other, first.message)],
                PROD,
                [
                    {**_candidate(first, 1), "count()": 2},
                    _candidate(second, 1),
                ],
                [{"first_seen": START - MINUTE}, {"first_seen": START + MINUTE}],
            ],
        ) as query:
            (episode,) = self._collect({Service(project, "prod"): 2.0}, START, end)
        assert episode.series_key == SeriesKey(
            project, "prod", Signal.NEW_ISSUE, Metric.COUNT_UNIQUE_USER, str(first.id)
        )
        assert episode.change_type == ChangeType.NEW_FAILURE_MODE
        assert episode.detected_at == end
        assert episode.issue_ids == (first.id, second.id)
        (_, _, _), (_, environments, _), (_, candidates, _), (_, users, referrer) = (
            call.args for call in query.call_args_list
        )
        assert referrer == Referrer.ANOMALY_DETECTION_ENRICH.value
        for snql in (environments, candidates, users):
            group_filter = _where(snql, Column("group_id"))
            assert set(group_filter.rhs) == {first.id, second.id}
            assert other.id not in group_filter.rhs
        # Users are ordered and bounded by when Sentry received their events.
        assert _where(users, Column("received")) == Condition(Column("received"), Op.LT, end)
        assert Function("min", [Column("received")], "first_seen") in users.select

    def test_reports_weak_then_strong(self) -> None:
        group = self._group(START)
        project = self.project.id
        with (
            mock.patch.object(new_failures, "_ISSUE_USER_PAGE_SIZE", 10),
            mock.patch.object(
                new_failures,
                "run_errors",
                side_effect=[
                    [_new(group)],
                    PROD,
                    [{**_candidate(group, 12), "count()": 13}],
                    [{"first_seen": START}] * 10,
                    [{"first_seen": START + MINUTE}] * 2,
                ],
            ) as query,
        ):
            weak, strong = self._collect(
                {Service(project, "prod"): 11.5}, START, START + 2 * MINUTE
            )
        (_, first_page, _), (_, second_page, _) = [call.args for call in query.call_args_list[3:]]
        assert first_page.limit.limit == 10
        assert first_page.offset is None
        assert second_page.limit.limit == 2
        assert second_page.offset.offset == 10
        assert first_page.groupby == [Column(ERROR_USER)]
        assert any(
            condition.lhs == Column(ERROR_USER) and condition.op == Op.NEQ and condition.rhs == ""
            for condition in first_page.where
        )
        assert weak.series_key == strong.series_key
        assert (weak.detected_at, weak.actual, weak.confidence) == (START + MINUTE, 10.0, 0.5)
        assert (strong.detected_at, strong.actual, strong.confidence) == (
            START + 2 * MINUTE,
            12.0,
            0.9,
        )

    def test_new_environment_uses_minimum_threshold(self) -> None:
        group = self._group(START)
        project = self.project.id
        with mock.patch.object(
            new_failures,
            "run_errors",
            side_effect=[
                [_new(group)],
                [{"env": "new"}],
                [_candidate(group, 10, env="new")],
                [{"first_seen": START}] * 10,
            ],
        ) as query:
            (episode,) = self._collect(
                {Service(project, "historical"): 40.0}, START, START + MINUTE
            )
        assert (episode.series_key.env, episode.expected, episode.confidence) == ("new", 10, 0.9)
        assert query.call_count == 4
        (_, candidates, _) = query.call_args_list[2].args
        assert _where(candidates, error_env()).rhs == ["new"]

    def test_discovers_busiest_environments_by_receive_time(self) -> None:
        # Seen before the interval, so its late events carry old timestamps.
        group = self._group(START - 30 * MINUTE)
        with (
            mock.patch.object(new_failures, "MAX_ENVIRONMENTS", 1),
            mock.patch.object(
                new_failures,
                "run_errors",
                side_effect=[[_new(group)], [{"env": "production"}], []],
            ) as query,
        ):
            assert self._collect({}, START, START + MINUTE) == []
        (_, environments, _), (_, candidates, _) = (call.args for call in query.call_args_list[1:])
        assert environments.limit.limit == 1
        assert environments.orderby[0] == OrderBy(Function("count", []), Direction.DESC)
        assert environments.groupby == [error_env("env")]
        assert _where(environments, Column("group_id")).rhs == [group.id]
        # Received in the interval, with timestamps reaching back a report delay
        # before the issue onset.
        assert _where_all(environments, Column("received")) == [
            Condition(Column("received"), Op.LT, START + MINUTE),
            Condition(Column("received"), Op.GTE, START),
        ]
        assert (
            _where_all(environments, Column("timestamp"))[0].rhs
            == START - 30 * MINUTE - new_failures._MAX_REPORT_DELAY
        )
        assert _where(candidates, error_env()).rhs == ["production"]

    def test_skips_projects_without_new_groups(self) -> None:
        with mock.patch.object(new_failures, "run_errors", return_value=[]) as query:
            assert self._collect({}, START, START + MINUTE) == []
        # Only discovery ran.
        assert query.call_count == 1

    def test_boundary_environments_supplement_received_environments(self) -> None:
        group = self._group(START - 30 * MINUTE)
        quiet = Service(self.project.id, "quiet")
        # The threshold falls at midnight, START, which makes "quiet" a boundary scope.
        thresholds = new_failures.NewFailureThresholds(
            {START - timedelta(days=1): {quiet: 1000.0}, START: {quiet: 200.0}}
        )
        with mock.patch.object(
            new_failures, "run_errors", side_effect=[[_new(group)], PROD, []]
        ) as query:
            self._collect(thresholds, START - MINUTE, START + MINUTE)
        (_, candidates, _) = query.call_args_list[2].args
        assert _where(candidates, error_env()).rhs == ["prod", "quiet"]

    def test_discovers_groups_by_first_receipt(self) -> None:
        end = START + MINUTE
        with mock.patch.object(new_failures, "run_errors", return_value=[]) as query:
            new_failures._new_groups(self.organization, self.project, START, end)
        (_, discovery, _) = query.call_args.args
        assert discovery.groupby == [Column("group_id")]
        assert discovery.orderby[0] == OrderBy(Function("count", [], "events"), Direction.DESC)
        # Received before end, possibly stamped up to the future skew after it.
        assert _where(discovery, Column("received")) == Condition(Column("received"), Op.LT, end)
        lookback_start = START - new_failures._GROUP_LOOKBACK
        assert [condition.rhs for condition in _where_all(discovery, Column("timestamp"))] == [
            lookback_start - new_failures._MAX_REPORT_DELAY,
            end + new_failures._MAX_FUTURE_SKEW,
        ]
        # A group with any error received before the lookback is not new.
        (having,) = discovery.having
        assert having == Condition(
            Function("min", [Column("received")], "onset"), Op.GTE, lookback_start
        )

    def test_new_groups_keep_onsets_late_errors_cannot_move(self) -> None:
        busy = self._group(START - 20 * MINUTE)
        # A late error moved first_seen back by days; its first error was on time.
        late = self._group(START - 2 * timedelta(days=1), active_at=START - 10 * MINUTE)
        quiet = self._group(START - 5 * MINUTE)
        # An old group whose earlier errors lie before the scan.
        old = self._group(START - timedelta(days=3))
        other_type = self.create_group(
            project=self.project,
            first_seen=START - 10 * MINUTE,
            type=ErrorGroupType.type_id + 1,
            create_open_period=False,
        )
        rows = [
            _new(old, events=900),
            _new(busy, events=500),
            {**_new(late, events=300), "onset": (START - 10 * MINUTE).isoformat()},
            _new(other_type, events=200),
            _new(quiet, events=1),
        ]
        rows[0]["onset"] = (START - 5 * MINUTE).isoformat()
        with (
            mock.patch.object(new_failures, "_MAX_NEW_GROUPS", 2),
            mock.patch.object(new_failures, "run_errors", return_value=rows),
            mock.patch("sentry.anomaly_detection.inputs.new_failures.metrics") as metrics,
        ):
            groups = new_failures._new_groups(
                self.organization, self.project, START, START + MINUTE
            )
        # Busiest first, so a burst of one-event groups cannot crowd out an incident.
        assert [(group.id, group.onset) for group in groups] == [
            (busy.id, START - 20 * MINUTE),
            (late.id, START - 10 * MINUTE),
        ]
        metrics.incr.assert_called_once_with(
            "anomaly_detection.new_failures.group_limit", sample_rate=1.0
        )

    def test_regressed_groups_start_new_episodes(self) -> None:
        regressed_at = START - 30 * MINUTE
        regressed = self._group(
            START - timedelta(days=3),
            status=GroupStatus.UNRESOLVED,
            substatus=GroupSubStatus.REGRESSED,
            active_at=regressed_at,
            last_seen=START,
        )
        # Resolved and back within an hour of its first event: still its first episode.
        returning = self._group(
            START - 50 * MINUTE,
            status=GroupStatus.UNRESOLVED,
            substatus=GroupSubStatus.REGRESSED,
            active_at=regressed_at,
            last_seen=START,
        )
        discovered = [
            # Discovery sees the regressed group's errors from before it was resolved.
            {**_new(regressed, events=50), "onset": (START - 100 * MINUTE).isoformat()},
            _new(returning, events=20),
        ]
        episodes = [{**_new(regressed, events=40), "onset": (regressed_at + MINUTE).isoformat()}]
        with mock.patch.object(
            new_failures, "run_errors", side_effect=[discovered, episodes]
        ) as query:
            groups = new_failures._new_groups(
                self.organization, self.project, START, START + MINUTE
            )
        assert groups == [
            new_failures.NewGroup(regressed.id, regressed.message, regressed_at + MINUTE, True),
            new_failures.NewGroup(returning.id, returning.message, START - 50 * MINUTE, False),
        ]
        (_, onsets, _) = query.call_args.args
        # Only errors stamped since the regression begin its episode.
        assert (
            And(
                [
                    Condition(Column("group_id"), Op.EQ, regressed.id),
                    Condition(Column("timestamp"), Op.GTE, regressed_at),
                ]
            )
            in onsets.where
        )

    def test_regression_after_the_scan_keeps_other_new_groups(self) -> None:
        end = START + MINUTE
        # A run closes minutes behind the clock, so a group can regress after
        # the last event time the run scans.
        regressed_at = (
            end + new_failures._MAX_FUTURE_SKEW + timedelta(seconds=42, microseconds=673010)
        )
        regressed = self._group(
            START - timedelta(days=3),
            status=GroupStatus.UNRESOLVED,
            substatus=GroupSubStatus.REGRESSED,
            active_at=regressed_at,
            last_seen=regressed_at,
        )
        new = self._group(START - 5 * MINUTE, "Payment failed")
        discovered = [
            # Discovery sees the regressed group's errors from before it was resolved.
            {**_new(regressed, events=50), "onset": (START - 100 * MINUTE).isoformat()},
            _new(new, events=20),
        ]
        with mock.patch.object(
            new_failures,
            "run_errors",
            side_effect=[
                discovered,
                # Snuba rejects a time range that starts after it ends.
                UnqualifiedQueryError("invalid time conditions on entity events"),
            ],
        ) as query:
            groups = new_failures._new_groups(self.organization, self.project, START, end)
        # The regression has no episode yet, and its older errors do not make it new.
        assert groups == [new_failures.NewGroup(new.id, new.message, START - 5 * MINUTE, False)]
        assert query.call_count == 1

    def test_skips_regression_onsets_no_scanned_event_can_start(self) -> None:
        end = START + MINUTE
        scan_end = end + new_failures._MAX_FUTURE_SKEW
        lookback_start = START - new_failures._GROUP_LOOKBACK
        with mock.patch.object(new_failures, "run_errors") as query:
            # Event times are whole seconds, and the scan ends before scan_end.
            at_scan_end = new_failures._regressed_rows(
                self.organization,
                self.project,
                {1: scan_end + timedelta(microseconds=999_999)},
                lookback_start,
                end,
            )
            after_scan_end = new_failures._regressed_rows(
                self.organization,
                self.project,
                {1: scan_end + timedelta(seconds=132), 2: scan_end + timedelta(seconds=1)},
                lookback_start,
                end,
            )
        assert at_scan_end == []
        assert after_scan_end == []
        query.assert_not_called()

    def test_queries_regression_onsets_a_scanned_event_can_start(self) -> None:
        end = START + MINUTE
        scan_end = end + new_failures._MAX_FUTURE_SKEW
        lookback_start = START - new_failures._GROUP_LOOKBACK
        last_second = scan_end - timedelta(seconds=1)
        early = START - 30 * MINUTE
        late = scan_end + timedelta(seconds=42)
        rows = [{"group_id": 1, "onset": early.isoformat(), "events": 3, "first_title": "Oops"}]
        with mock.patch.object(new_failures, "run_errors", return_value=rows) as query:
            last_second_rows = new_failures._regressed_rows(
                self.organization,
                self.project,
                {1: last_second + timedelta(microseconds=999_999)},
                lookback_start,
                end,
            )
            # One regression the scan can reach keeps the query, unchanged.
            mixed_rows = new_failures._regressed_rows(
                self.organization, self.project, {2: late, 1: early}, lookback_start, end
            )
        assert last_second_rows == rows
        assert mixed_rows == rows
        (_, in_last_second, _), (_, mixed, _) = (call.args for call in query.call_args_list)
        assert [condition.rhs for condition in _where_all(in_last_second, Column("timestamp"))] == [
            last_second,
            scan_end,
        ]
        assert [condition.rhs for condition in _where_all(mixed, Column("timestamp"))] == [
            early,
            scan_end,
        ]
        assert _where(mixed, Column("group_id")).rhs == [1, 2]
        assert (
            Or(
                [
                    And(
                        [
                            Condition(Column("group_id"), Op.EQ, group_id),
                            Condition(Column("timestamp"), Op.GTE, at),
                        ]
                    )
                    for group_id, at in ((1, early), (2, late))
                ]
            )
            in mixed.where
        )
        assert mixed.limit == Limit(2)

    def test_title_onset_does_not_depend_on_which_members_have_errors(self) -> None:
        lead = self._group(START - 30 * MINUTE)
        member = self._group(START - 20 * MINUTE)
        project = self.project.id
        early_users = [{"first_seen": START - 5 * MINUTE}] * 9
        with mock.patch.object(
            new_failures,
            "run_errors",
            side_effect=[
                [_new(lead), _new(member)],
                PROD,
                # The lead has no errors in this environment yet.
                [_candidate(member, 10)],
                [*early_users, {"first_seen": START + timedelta(seconds=10)}],
                [_new(lead), _new(member)],
                PROD,
                [_candidate(lead, 1), _candidate(member, 10, prior=10)],
                [
                    *early_users,
                    {"first_seen": START + timedelta(seconds=10)},
                    {"first_seen": START + timedelta(minutes=1, seconds=10)},
                ],
            ],
        ) as query:
            thresholds = {Service(project, "prod"): 11.0}
            (weak,) = self._collect(thresholds, START, START + MINUTE)
            (strong,) = self._collect(thresholds, START + MINUTE, START + 2 * MINUTE)
        # Both milestones belong to one episode keyed by the title's first group.
        assert weak.series_key == strong.series_key
        assert weak.series_key.dim_value == str(lead.id)
        assert weak.start == strong.start == START - 30 * MINUTE
        assert (weak.detected_at, weak.actual, weak.issue_ids) == (START + MINUTE, 10, (member.id,))
        assert (strong.detected_at, strong.actual, strong.issue_ids) == (
            START + 2 * MINUTE,
            11,
            (lead.id, member.id),
        )
        (_, candidates, _) = query.call_args_list[2].args
        assert set(_where(candidates, Column("group_id")).rhs) == {lead.id, member.id}

    def test_title_lifetimes_ignore_members_of_ended_and_recurring_titles(self) -> None:
        groups = [
            # Ended lifetime: its late member is not a new onset.
            self._group(START - 70 * MINUTE, "ended"),
            self._group(START - 30 * MINUTE, "ended"),
            # Recurring title: every group follows another within a lifetime.
            self._group(START - 100 * MINUTE, "recurring"),
            self._group(START - 45 * MINUTE, "recurring"),
            self._group(START - 10 * MINUTE, "recurring"),
            # Returning title: its previous group is more than a lifetime earlier.
            self._group(START - 110 * MINUTE, "returning"),
        ]
        returning = self._group(START - 5 * MINUTE, "returning")
        with mock.patch.object(
            new_failures,
            "run_errors",
            side_effect=[[_new(group) for group in (*groups, returning)], []],
        ) as query:
            self._collect({}, START, START + MINUTE)
        # No environment received errors, so only discovery ran.
        (_, environments, _) = query.call_args.args
        assert _where(environments, Column("group_id")).rhs == [returning.id]

    def test_skips_titles_that_crossed_before_the_interval(self) -> None:
        group = self._group(START - 10 * MINUTE)
        project = self.project.id
        # The candidate row doubles as the environment discovery reply.
        with mock.patch.object(
            new_failures,
            "run_errors",
            side_effect=[[_new(group)], *[[_candidate(group, 12, prior=10)]] * 2],
        ) as query:
            assert self._collect({Service(project, "prod"): 10.0}, START, START + MINUTE) == []
        # Replaying the title cannot report anything new, so no user query ran.
        assert query.call_count == 3

    def test_query_budget_evaluates_highest_impact_titles_first(self) -> None:
        small = self._group(START - 10 * MINUTE, "small")
        large = self._group(START - 10 * MINUTE, "large")
        project = self.project.id
        with (
            mock.patch.object(new_failures, "_MAX_ISSUE_QUERIES", 1),
            mock.patch.object(
                new_failures,
                "run_errors",
                side_effect=[
                    [_new(small), _new(large)],
                    PROD,
                    [_candidate(small, 20), _candidate(large, 50)],
                    [{"first_seen": START}] * 10,
                ],
            ) as query,
            mock.patch("sentry.anomaly_detection.inputs.new_failures.metrics") as metrics,
        ):
            (episode,) = self._collect({Service(project, "prod"): 10.0}, START, START + MINUTE)
        assert episode.series_key.dim_value == str(large.id)
        (_, users, _) = query.call_args.args
        assert _where(users, Column("group_id")).rhs == [large.id]
        metrics.incr.assert_called_once_with(
            "anomaly_detection.new_failures.query_budget_exhausted", amount=1, sample_rate=1.0
        )

    def test_query_budget_skips_titles_without_users_in_the_interval(self) -> None:
        idle = self._group(START - 10 * MINUTE, "idle")
        active = self._group(START - 10 * MINUTE, "active")
        project = self.project.id
        with (
            mock.patch.object(new_failures, "_MAX_ISSUE_QUERIES", 1),
            mock.patch.object(
                new_failures,
                "run_errors",
                side_effect=[
                    [_new(idle), _new(active)],
                    PROD,
                    # The idle title has more users, but none arrived in the interval.
                    [_candidate(idle, 90, interval=0), _candidate(active, 20)],
                    [{"first_seen": START}] * 10,
                ],
            ) as query,
            mock.patch("sentry.anomaly_detection.inputs.new_failures.metrics") as metrics,
        ):
            (episode,) = self._collect({Service(project, "prod"): 10.0}, START, START + MINUTE)
        assert episode.series_key.dim_value == str(active.id)
        (_, users, _) = query.call_args.args
        assert _where(users, Column("group_id")).rhs == [active.id]
        metrics.incr.assert_not_called()

    def test_falling_threshold_crosses_without_users_in_the_interval(self) -> None:
        group = self._group(START - 30 * MINUTE)
        quiet = Service(self.project.id, "quiet")
        # The threshold falls from 50 to 10 at midnight, START.
        thresholds = new_failures.NewFailureThresholds(
            {START - timedelta(days=1): {quiet: 1000.0}, START: {quiet: 200.0}}
        )
        with mock.patch.object(
            new_failures,
            "run_errors",
            side_effect=[
                [_new(group)],
                PROD,
                [
                    # Without a user in the interval or a falling threshold, prod cannot cross.
                    _candidate(group, 15, prior=5, interval=0),
                    _candidate(group, 20, env="quiet", prior=20, interval=0),
                ],
                [{"first_seen": START - 20 * MINUTE}] * 20,
            ],
        ) as query:
            (episode,) = self._collect(thresholds, START - MINUTE, START + MINUTE)
        assert (episode.series_key.env, episode.detected_at, episode.actual, episode.expected) == (
            "quiet",
            START,
            20,
            10,
        )
        assert query.call_count == 4
        (_, users, _) = query.call_args.args
        assert _where(users, error_env()).rhs == "quiet"
