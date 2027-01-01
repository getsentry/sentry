from datetime import timedelta

import pytest

from sentry.anomaly_detection.contracts import (
    ChangeType,
    Metric,
    Minute,
    SeriesKey,
    SeriesRow,
    Signal,
    utc_minute,
)
from sentry.anomaly_detection.evaluation.baseline import Baseline
from sentry.anomaly_detection.evaluation.deviations import DeviationTracker
from sentry.anomaly_detection.evaluation.series import MinuteSeries, build, samples_key

START = utc_minute(2024, 1, 8, 12)
ENDPOINT_P95 = SeriesKey(1, "prod", Signal.ENDPOINTS, Metric.P95_DURATION, "/checkout")
USERS = SeriesKey(1, "prod", Signal.ERRORS, Metric.COUNT_UNIQUE_USER)
ERRORS = SeriesKey(1, "prod", Signal.ERRORS, Metric.COUNT)
REQUESTS = SeriesKey(1, "prod", Signal.REQUESTS, Metric.COUNT)
ERROR_RATE = SeriesKey(1, "prod", Signal.ERROR_RATE, Metric.ERRORS_PER_REQUEST)
AI_COST = SeriesKey(1, "prod", Signal.AI_CALLS, Metric.COST)
TOOL_FAILURES = SeriesKey(1, "prod", Signal.AI_TOOLS, Metric.FAILURE_RATE, "search")


def minute(i: int) -> Minute:
    return START + timedelta(minutes=i)


def steady(value: float, end: int, changes: dict[int, float] | None = None) -> MinuteSeries:
    """An hour of history at `value` through minute `end`, overridden by `changes`."""
    return {minute(i): (changes or {}).get(i, value) for i in range(-60, end)}


def run_actions(
    tracker: DeviationTracker, key: SeriesKey, end: int, start: int = -60
) -> list[tuple[int, str]]:
    """Step the series through [start, end) and return each minute's action."""
    rule = tracker.state.watched_rules[key]
    return [
        (i, action[0])
        for i in range(start, end)
        if (action := tracker.step_series(key, rule, minute(i)))
    ]


def p95_tracker(p95: MinuteSeries, samples: float = 50.0) -> DeviationTracker:
    return DeviationTracker(
        {ENDPOINT_P95: p95, samples_key(ENDPOINT_P95): {t: samples for t in p95}}, Baseline({})
    )


@pytest.mark.parametrize(
    ("spike_minutes", "expected_actions"),
    [
        ((0, 1), []),
        ((0, 3, 5), []),
        ((0, 2, 4), [(4, "open")]),
    ],
)
def test_spike_opens_on_three_flagged_minutes_within_five(
    spike_minutes: tuple[int, ...], expected_actions: list[tuple[int, str]]
) -> None:
    tracker = DeviationTracker(
        {USERS: steady(100.0, 10, dict.fromkeys(spike_minutes, 300.0))}, Baseline({})
    )
    assert run_actions(tracker, USERS, 10) == expected_actions
    if expected_actions:
        episode = tracker.state.series_states[USERS].active_episode
        assert episode is not None and episode.start == minute(spike_minutes[0])


@pytest.mark.parametrize(
    ("dropped_to", "drop_minutes", "expected_actions"),
    [
        (0.0, 7, []),
        (0.0, 8, [(7, ChangeType.SILENCE)]),
        (100.0, 8, [(7, ChangeType.DROP)]),
    ],
)
def test_drop_opens_on_eight_flagged_minutes_and_is_silence_only_at_zero(
    dropped_to: float, drop_minutes: int, expected_actions: list[tuple[int, ChangeType]]
) -> None:
    requests = steady(1000.0, 20, dict.fromkeys(range(drop_minutes), dropped_to))
    tracker = DeviationTracker({REQUESTS: requests}, Baseline({}))
    rule = tracker.state.watched_rules[REQUESTS]
    opened = [
        (i, action[1].change_type)
        for i in range(-60, 20)
        if (action := tracker.step_series(REQUESTS, rule, minute(i))) and action[0] == "open"
    ]
    assert opened == expected_actions


@pytest.mark.parametrize(
    ("usual", "spike", "samples", "expected_ratio"),
    [
        (2.0, 5.0, 5.0, 2.0),
        (0.0, 2.0, 5.0, 3.0),
        (0.01, 0.9, 5.0, None),
        (2.0, 5.0, 4.0, None),
    ],
)
def test_ai_cost_opens_on_a_dollar_a_minute_over_five_sampled_calls(
    usual: float, spike: float, samples: float, expected_ratio: float | None
) -> None:
    costs = steady(usual, 12, dict.fromkeys(range(12), spike))
    tracker = DeviationTracker(
        {AI_COST: costs, samples_key(AI_COST): steady(samples, 12)}, Baseline({})
    )
    run_actions(tracker, AI_COST, 12)
    episode = tracker.state.series_states[AI_COST].active_episode
    assert (episode and episode.open_ratio) == expected_ratio


def test_tool_failure_spike_opens_an_episode() -> None:
    failures = steady(0.01, 10, dict.fromkeys(range(10), 0.5))
    tracker = DeviationTracker(
        {TOOL_FAILURES: failures, samples_key(TOOL_FAILURES): steady(50.0, 10)}, Baseline({})
    )
    assert run_actions(tracker, TOOL_FAILURES, 10) == [(2, "open")]


def test_each_flagged_minute_extends_recovery() -> None:
    # Opens at the third spiking minute with a ten-minute countdown; the two spiking minutes
    # after it add one each, so twelve normal minutes close it.
    tracker = DeviationTracker(
        {USERS: steady(100.0, 40, dict.fromkeys(range(5), 300.0))}, Baseline({})
    )
    assert run_actions(tracker, USERS, 40) == [(2, "open"), (16, "close")]
    assert tracker.open_keys() == set()


def test_recovery_countdown_is_capped() -> None:
    # A long spike can't bank more than the maximum recovery minutes.
    tracker = DeviationTracker(
        {USERS: steady(100.0, 120, dict.fromkeys(range(60), 300.0))}, Baseline({})
    )
    assert run_actions(tracker, USERS, 120) == [(2, "open"), (79, "close")]


def test_escalates_after_three_consecutive_minutes_at_three_times_the_opening_ratio() -> None:
    changes = dict.fromkeys(range(10), 200.0)
    # Two minutes at the escalated level are interrupted, then three in a row escalate.
    changes |= {10: 700.0, 11: 700.0, 12: 200.0, 13: 700.0, 14: 700.0, 15: 700.0, 16: 200.0}
    tracker = DeviationTracker({USERS: steady(100.0, 17, changes)}, Baseline({}))
    assert run_actions(tracker, USERS, 17) == [(2, "open"), (15, "escalate")]
    episode = tracker.state.series_states[USERS].active_episode
    assert episode is not None
    [(escalated_at, escalated_ratio)] = episode.escalations
    assert escalated_at == minute(13)
    assert escalated_ratio == pytest.approx(701 / 101)
    assert episode.peak_ratio == pytest.approx(701 / 101)


def test_slowdown_is_sustained_after_thirty_minutes_at_three_times_its_baseline() -> None:
    tracker = p95_tracker(steady(100.0, 40, dict.fromkeys(range(40), 400.0)))
    assert run_actions(tracker, ENDPOINT_P95, 40) == [(2, "open")]
    episode = tracker.state.series_states[ENDPOINT_P95].active_episode
    assert episode is not None
    assert episode.sustained_at == minute(30)
    assert episode.recent_ratio == pytest.approx(4.0, rel=0.01)


def test_moderate_slowdown_is_never_sustained() -> None:
    tracker = p95_tracker(steady(100.0, 40, dict.fromkeys(range(40), 200.0)))
    assert run_actions(tracker, ENDPOINT_P95, 40) == [(2, "open")]
    episode = tracker.state.series_states[ENDPOINT_P95].active_episode
    assert episode is not None and episode.sustained_at is None


def test_quality_exclusion_stops_watching_a_broken_series_until_it_recovers() -> None:
    p95: MinuteSeries = {minute(i): 0.0 for i in range(-60, 0)}
    tracker = p95_tracker(p95)
    tracker.update_quality_exclusions(minute(-1), project_id=1)
    assert ENDPOINT_P95 in tracker.state.excluded_series
    assert ENDPOINT_P95 not in tracker.state.watched_rules

    p95 |= {minute(i): 120.0 for i in range(0, 60)}
    tracker.series[samples_key(ENDPOINT_P95)] |= {minute(i): 50.0 for i in range(0, 60)}
    tracker.update_quality_exclusions(minute(59), project_id=1)
    assert ENDPOINT_P95 not in tracker.state.excluded_series
    assert ENDPOINT_P95 in tracker.state.watched_rules


def test_excluded_series_finishes_its_open_episode_but_cannot_reopen() -> None:
    # A p95 stuck at 0ms rises to 400ms and opens before the hourly quality check runs.
    p95: MinuteSeries = {minute(i): 0.0 for i in range(-60, 60)}
    p95 |= {minute(i): 400.0 for i in [*range(0, 10), *range(60, 70)]}
    tracker = p95_tracker(p95)

    assert run_actions(tracker, ENDPOINT_P95, 3) == [(2, "open")]
    tracker.update_quality_exclusions(minute(2), project_id=1)
    assert ENDPOINT_P95 in tracker.state.excluded_series
    assert tracker.open_keys() == {ENDPOINT_P95}

    assert [action for _, action in run_actions(tracker, ENDPOINT_P95, 60, start=3)] == ["close"]
    assert run_actions(tracker, ENDPOINT_P95, 70, start=60) == []
    tracker.update_quality_exclusions(minute(69), project_id=1)
    assert ENDPOINT_P95 not in tracker.state.watched_rules


@pytest.mark.parametrize(
    ("requests_arrive", "expected_actions"), [(False, [(2, "open")]), (True, [])]
)
def test_error_count_is_only_judged_without_requests(
    requests_arrive: bool, expected_actions: list[tuple[int, str]]
) -> None:
    tracker = DeviationTracker(
        {ERRORS: steady(10.0, 10, dict.fromkeys(range(10), 100.0))}, Baseline({})
    )
    if requests_arrive:
        # Once the service reports requests, its error rate covers this instead.
        tracker.series[REQUESTS] = steady(1000.0, 10)
    assert run_actions(tracker, ERRORS, 10) == expected_actions


def test_error_count_is_not_watched_for_a_service_with_requests() -> None:
    tracker = DeviationTracker(
        {ERRORS: steady(10.0, 10), REQUESTS: steady(1000.0, 10)}, Baseline({})
    )
    assert ERRORS not in tracker.state.watched_rules
    assert REQUESTS in tracker.state.watched_rules


def test_refresh_watches_new_series_of_the_given_project_and_keeps_open_episodes() -> None:
    tracker = DeviationTracker(
        {USERS: steady(100.0, 5, dict.fromkeys(range(5), 300.0))}, Baseline({})
    )
    run_actions(tracker, USERS, 5)
    series_state = tracker.state.series_states[USERS]
    assert series_state.active_episode is not None

    other_project = USERS._replace(project_id=2)
    other_env = USERS._replace(env="staging")
    tracker.series |= {other_project: steady(1.0, 5), other_env: steady(1.0, 5)}

    assert tracker.refresh(project_id=2) == 1
    assert set(tracker.state.watched_rules) == {USERS, other_project}
    assert tracker.refresh() == 1
    assert other_env in tracker.state.watched_rules
    assert tracker.state.series_states[USERS] is series_state


def test_expire_ends_the_open_episode_and_resets_the_series() -> None:
    tracker = DeviationTracker(
        {USERS: steady(100.0, 5, dict.fromkeys(range(5), 300.0))}, Baseline({})
    )
    run_actions(tracker, USERS, 5)
    episode = tracker.state.series_states[USERS].active_episode

    assert tracker.expire(USERS, minute(5)) is episode
    assert episode is not None and episode.ended_at == minute(5)
    assert tracker.open_keys() == set()
    assert tracker.state.series_states[USERS].excluded_minutes == set()
    assert tracker.expire(USERS, minute(6)) is None


def test_forget_and_drop_projects_remove_all_state_for_their_series() -> None:
    other_project = USERS._replace(project_id=2)
    tracker = DeviationTracker(
        {USERS: steady(100.0, 5), other_project: steady(100.0, 5)}, Baseline({})
    )
    tracker.state.excluded_series[other_project] = "broken"

    tracker.drop_projects({1})
    assert set(tracker.state.watched_rules) == set(tracker.state.series_states) == {USERS}
    assert tracker.state.excluded_series == {}

    tracker.forget([USERS])
    assert tracker.state.watched_rules == {}
    assert tracker.state.series_states == {}


def test_episode_held_between_its_thresholds_expires_after_chronic_hours() -> None:
    # 8ms jumps to 60ms, then settles at 18ms: still beyond the z threshold, so it never
    # recovers, but under the latency excess floor, so it never flags again either.
    end = 26 * 60
    p95: MinuteSeries = {minute(i): 8.0 for i in range(-120, 0)}
    p95 |= {minute(i): 60.0 if i < 30 else 18.0 for i in range(0, end)}
    samples: MinuteSeries = {t: 50.0 for t in p95}
    tracker = DeviationTracker(
        {ENDPOINT_P95: p95, samples_key(ENDPOINT_P95): samples}, Baseline({})
    )
    rule = tracker.state.watched_rules[ENDPOINT_P95]

    actions = [
        action
        for i in range(-120, end)
        if (action := tracker.step_series(ENDPOINT_P95, rule, minute(i)))
    ]

    [(opened, episode), (expired, expired_episode)] = actions
    assert (opened, expired) == ("open", "expire")
    assert expired_episode is episode
    assert episode.ended_at == episode.start + timedelta(hours=24)


def test_error_rate_rise_is_flagged_in_the_hour_traffic_resumes() -> None:
    # No requests in the hour before 12:00. Sized against that hour's zero volume, the rate
    # prior would swamp a rise from 1% to 10% of requests until the next hour.
    rows = [
        SeriesRow(minute(i), key, value)
        for i in range(-60, 50)
        for key, value in (
            (REQUESTS, 0.0 if i < 0 else 1000.0),
            (samples_key(REQUESTS), 0.0 if i < 0 else 1000.0),
            (ERRORS, 0.0 if i < 0 else 100.0 if i >= 40 else 10.0),
        )
    ]
    tracker = DeviationTracker(build(rows), Baseline({}))
    assert run_actions(tracker, ERROR_RATE, 50) == [(42, "open")]
