from collections import deque
from collections.abc import Iterable
from datetime import timedelta

import pytest

from sentry.anomaly_detection.contracts import (
    EpisodeAction,
    ExpectedValue,
    Metric,
    Minute,
    SeriesKey,
    SeriesRow,
    SeriesSlice,
    ShapeMultiplier,
    Signal,
    utc_minute,
)
from sentry.anomaly_detection.evaluation import count_windows
from sentry.anomaly_detection.evaluation.baseline import Baseline
from sentry.anomaly_detection.evaluation.count_windows import MinuteObservation, WindowPrefixSum
from sentry.anomaly_detection.evaluation.deviations import (
    DeviationTracker,
    DeviationTrackerConfig,
    SeriesState,
)
from sentry.anomaly_detection.evaluation.series import build

START = utc_minute(2024, 1, 8, 12)
ERRORS = SeriesKey(1, "prod", Signal.ERRORS, Metric.COUNT)
FAILED_RATE = SeriesKey(1, "prod", Signal.FAILED_RATE, Metric.FAILED_PER_REQUEST)
# 10 of every 10,000 requests are sampled, so each sampled failure extrapolates to 1,000. Too
# few samples to judge a minute alone, so the failure rate is judged by count windows.
REQUESTS_PER_MINUTE, SAMPLED_PER_MINUTE = 10_000.0, 10.0


def minute(i: int) -> Minute:
    return START + timedelta(minutes=i)


def repeat(pattern: list[float], start: int, end: int) -> dict[int, float]:
    return {i: pattern[i % len(pattern)] for i in range(start, end)}


def lifecycle(actions: Iterable[EpisodeAction | None]) -> list[EpisodeAction]:
    """The actions that open, escalate or end an episode, without updates."""
    return [action for action in actions if action is not None and action[0] != "update"]


def run_errors(values: dict[int, float], end: int) -> tuple[DeviationTracker, list[EpisodeAction]]:
    tracker = DeviationTracker({ERRORS: {minute(i): v for i, v in values.items()}}, Baseline({}))
    rule = tracker.state.watched_rules[ERRORS]
    return tracker, lifecycle(tracker.step_series(ERRORS, rule, minute(i)) for i in range(end))


def run_failed_rate(
    sampled_failures: dict[int, float], end: int, *, quiet_minutes: frozenset[int] = frozenset()
) -> tuple[DeviationTracker, list[EpisodeAction]]:
    requests = SeriesSlice(1, "prod", Signal.REQUESTS)
    rows: list[SeriesRow[Minute]] = []
    for i, failures in sampled_failures.items():
        if i in quiet_minutes:
            # As collected: a minute without requests counts zero requests, and its failed
            # requests are absent rather than zero.
            rows += [
                SeriesRow(minute(i), requests.series(Metric.COUNT), 0.0),
                SeriesRow(minute(i), requests.series(Metric.COUNT_SAMPLE), 0.0),
            ]
            continue
        rows += [
            SeriesRow(minute(i), requests.series(Metric.COUNT), REQUESTS_PER_MINUTE),
            SeriesRow(minute(i), requests.series(Metric.COUNT_SAMPLE), SAMPLED_PER_MINUTE),
            SeriesRow(
                minute(i),
                SeriesKey(1, "prod", Signal.FAILED_REQUESTS, Metric.COUNT),
                failures * REQUESTS_PER_MINUTE / SAMPLED_PER_MINUTE,
            ),
        ]
    tracker = DeviationTracker(build(rows), Baseline({}))
    rule = tracker.state.watched_rules[FAILED_RATE]
    return tracker, lifecycle(tracker.step_series(FAILED_RATE, rule, minute(i)) for i in range(end))


# Three events every ten minutes: a steady 0.3 per minute whose per-minute median is zero.
SPARSE = [1.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0]


def test_steady_sparse_errors_are_judged_against_their_mean_not_a_zero_median() -> None:
    _, actions = run_errors(repeat(SPARSE, -60, 1000), 1000)
    assert actions == []


def test_burst_over_steady_sparse_errors_opens_from_short_count_windows() -> None:
    # Three per minute never clears the five-event minute gate; only the counts can open it.
    # The mean volume, not the zero median, decides that a short window can judge it.
    values = repeat(SPARSE, -60, 1000) | repeat([3.0], 500, 560)
    tracker, actions = run_errors(values, 560)
    [(action, episode)] = actions
    assert action == "open"
    assert tracker.state.series_states[ERRORS].active_window_minutes == 15
    assert episode.start == minute(500)
    assert episode.detected_at is not None and episode.detected_at < minute(520)


def test_sparse_burst_recovers_against_the_level_that_opened_it() -> None:
    values = repeat(SPARSE, -60, 1000) | repeat([3.0], 500, 530)
    _, actions = run_errors(values, 1000)
    [(opened, episode), (closed, closed_event)] = actions
    assert (opened, closed) == ("open", "close")
    assert closed_event.key == episode.key
    assert closed_event.ended_at is not None and closed_event.ended_at < minute(600)


def test_sustained_sparse_rise_stays_open_against_the_level_its_window_opened_against() -> None:
    # By the time a window opens on one per minute, the hour before its anchor already holds
    # the rise; judged against a baseline fitted there, the episode would close while elevated.
    values = repeat(SPARSE, -60, 1000) | repeat([1.0], 500, 1000)
    tracker, actions = run_errors(values, 1000)
    [(action, episode)] = actions
    assert action == "open"
    active = tracker.state.series_states[ERRORS].active_episode
    assert active is not None and active.key == episode.key


def test_open_count_episode_is_held_without_dispersion_from_its_own_excess() -> None:
    # One per minute, then a noisy four per minute whose minutes never clear the minute gate
    # and sometimes look normal on their own, so only the pooled window can hold the episode.
    noisy_four = [5.0, 5.0, 1.0, 5.0, 5.0, 1.0, 5.0, 5.0, 5.0, 3.0]
    values = repeat([1.0], -60, 60) | repeat(noisy_four, 60, 400)
    tracker, actions = run_errors(values, 400)
    [(action, episode)] = actions
    assert action == "open"
    assert episode.start <= minute(70)
    series_state = tracker.state.series_states[ERRORS]
    assert series_state.active_window_minutes is not None and series_state.active_window_minutes > 0
    active = series_state.active_episode
    assert active is not None and active.key == episode.key


def test_failed_rate_is_judged_on_sampled_trials_not_extrapolated_failures() -> None:
    # A steady 1% of sampled requests fail. Extrapolated, a minute with two sampled failures
    # reads as 500 failures, which outnumber the 40 sampled trials behind them.
    noisy = [0.0, 1.0, 0.0, 0.0, 2.0, 0.0, 0.0, 1.0, 0.0, 0.0]
    _, actions = run_failed_rate(repeat(noisy, -60, 600), 600)
    assert actions == []


def test_failed_rate_opens_when_sampled_failures_rise() -> None:
    values = repeat([0.0, 1.0, 0.0, 0.0, 0.0], -60, 600) | repeat([4.0], 300, 600)
    _, actions = run_failed_rate(values, 600)
    [(action, episode)] = actions
    assert action == "open"
    assert episode.start >= minute(300)


def test_failed_rate_rise_after_a_close_is_judged_against_the_minutes_since() -> None:
    # The first episode's failures precede its close. Counted into the next rise's reference
    # and dispersion, they would hide that rise until it became the reference itself.
    values = (
        repeat([0.0, 1.0, 0.0, 0.0, 0.0], -60, 700)
        | repeat([4.0], 300, 340)
        | repeat([2.0], 380, 700)
    )
    _, actions = run_failed_rate(values, 700)
    [(opened, first), (closed, closed_episode), (reopened, second)] = actions
    assert (opened, closed, reopened) == ("open", "close", "open")
    assert closed_episode.key == first.key
    assert second.start >= minute(380)


def test_failed_rate_opens_across_minutes_without_requests() -> None:
    # Every third minute serves no requests, so every window spans one. Zero requests are
    # zero trials, not unknown coverage, so the windows can still judge the rise.
    values = repeat([0.0, 1.0, 0.0, 0.0, 0.0], -60, 600) | repeat([4.0], 300, 600)
    quiet_minutes = frozenset(i for i in values if i % 3 == 0)
    _, actions = run_failed_rate(values, 600, quiet_minutes=quiet_minutes)
    [(action, episode)] = actions
    assert action == "open"
    assert episode.start >= minute(300)


def test_steady_failed_rate_with_minutes_without_requests_stays_quiet() -> None:
    noisy = [0.0, 1.0, 0.0, 0.0, 2.0, 0.0, 0.0, 1.0, 0.0, 0.0]
    values = repeat(noisy, -60, 600)
    quiet_minutes = frozenset(i for i in values if i % 3 == 0)
    _, actions = run_failed_rate(values, 600, quiet_minutes=quiet_minutes)
    assert actions == []


def test_rate_window_hit_reports_rates_on_requests_recorded_under_an_older_shape() -> None:
    # Minutes recorded under one day's shapes, judged after midnight reloaded different ones:
    # the reported rates must divide by the requests actually seen, not re-derived ones.
    error_rate = SeriesKey(1, "prod", Signal.ERROR_RATE, Metric.ERRORS_PER_REQUEST)
    config = DeviationTrackerConfig()
    state = SeriesState(
        count_prefix_sums=deque([WindowPrefixSum(None, 0, 0, 0, 0, 0, 0, 0, None)], maxlen=200)
    )
    assert state.count_prefix_sums is not None
    recorded_shape, requests, samples = ShapeMultiplier(2.0), 10_000.0, 100.0
    expected_rate = 0.001

    def expectation_at(i: int) -> ExpectedValue:
        return ExpectedValue(error_rate, minute(i), expected_rate, 60, 0.1, 0.0, 1.0, 1e-4)

    for i in range(120):
        errors = 10.0 if i < 60 else 30.0
        count_windows.record_observation(
            state.count_prefix_sums,
            minute(i),
            expectation_at(i),
            MinuteObservation(errors / requests, None, errors, requests, samples),
            config=config,
            shape=recorded_shape,
            episode_open=False,
            last_closed_at=None,
        )

    window_hit = count_windows.detect_window_excess(
        state,
        expectation_at(119),
        config,
        config.window_open_max_p,
        fixed_window_minutes=60,
    )

    assert window_hit is not None
    assert window_hit.deviation.actual == pytest.approx(30.0 / requests)
    assert window_hit.deviation.expected == pytest.approx(expected_rate)
