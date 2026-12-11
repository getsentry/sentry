"""Rolling prefix sums and predictive window tests for sparse series."""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Callable
from typing import TYPE_CHECKING, NamedTuple

from sentry.anomaly_detection.contracts import (
    ExpectedValue,
    Level,
    Minute,
    SeriesKey,
    ShapeMultiplier,
    expected_for,
    hour_of,
    level_of,
)
from sentry.anomaly_detection.evaluation.baseline import MINUTE, Baseline, weight_key
from sentry.anomaly_detection.evaluation.distributions import (
    beta_binomial_sf,
    negative_binomial_sf,
)
from sentry.anomaly_detection.evaluation.series import (
    rate_parts,
    samples_key,
    uses_trials,
)

if TYPE_CHECKING:
    from sentry.anomaly_detection.evaluation.deviations import (
        DeviationTrackerConfig,
        SeriesState,
    )

LOOKBACK_MINUTES = 60
MIN_HISTORY_MINUTES = 10


class WindowPrefixSum(NamedTuple):
    """Cumulative totals through `minute`, except `baseline_level` (fitted at `minute`)."""

    minute: Minute | None
    events: float
    expected_events: float
    extrapolation_samples: float
    missing_minutes: int
    normalized_volume: float
    seasonal_denominator: float
    baseline_level: Level | None


class Deviation(NamedTuple):
    """An observed minute or window compared against its baseline expectation."""

    actual: float
    expected: float
    ratio: float
    z_score: float


class TrialReference(NamedTuple):
    """Baseline failure and trial counts over a lookback window."""

    failures: float
    trials: float


class WindowHit(NamedTuple):
    window_minutes: int
    deviation: Deviation
    trial_reference: TrialReference | None = None
    # Deseasonalized level the window was judged against.
    baseline_level: Level | None = None


class PooledRecoveryCheck(NamedTuple):
    """Whether a pooled recovery window is measurable and whether it is still elevated."""

    is_measurable: bool
    is_still_elevated: bool


_UNMEASURABLE = PooledRecoveryCheck(is_measurable=False, is_still_elevated=False)


class MinuteObservation(NamedTuple):
    """One minute's observation of a series and, for derived service rates, its parts."""

    actual: float
    samples: float | None
    numerator_events: float | None
    denominator_count: float | None
    denominator_samples: float | None

    @property
    def sampled_trials(self) -> float:
        """Sampled spans behind a failure share or failed-request rate."""
        return (
            self.denominator_samples if self.numerator_events is not None else self.samples
        ) or 0.0


def record_observation(
    prefix_sums: deque[WindowPrefixSum],
    minute: Minute,
    expectation: ExpectedValue,
    observation: MinuteObservation,
    *,
    config: DeviationTrackerConfig,
    shape: ShapeMultiplier,
    episode_open: bool,
    last_closed_at: Minute | None,
) -> None:
    actual, _, numerator_events, denominator_count, denominator_samples = observation
    if uses_trials(expectation.key):
        # Failures out of sampled trials. A failed-request rate divides extrapolated counts,
        # which can outnumber its sampled trials, so scale the rate back onto those trials.
        trials = observation.sampled_trials
        assert trials
        observed_events = float(round(actual * trials))
        denominator, extrapolation_samples = trials, 0.0
        normalized_volume = trials / config.min_samples_per_minute
    elif numerator_events is not None:
        assert denominator_count and denominator_samples
        observed_events, denominator = numerator_events, denominator_count
        # Extrapolated requests add the sampling variance of the samples behind them.
        extrapolation_samples = denominator_samples
        normalized_volume = denominator_samples / config.min_samples_per_minute
    else:
        observed_events, denominator, extrapolation_samples = actual, 1.0, 0.0
        expected_events = expectation.expected
        if not episode_open:
            # A sparse median understates volume; size the windows by the recent mean too.
            trailing_level = _trailing_mean_baseline_level(prefix_sums, last_closed_at, 0)
            expected_events = max(
                expected_events, expected_for(trailing_level or Level(0.0), shape)
            )
        normalized_volume = expected_events / config.min_excess_events
    _append_prefix_sum(
        prefix_sums,
        minute,
        observed_events,
        expectation.expected * denominator,
        extrapolation_samples,
        normalized_volume,
        denominator * shape,
        level_of(expectation.expected, shape),
    )


def record_gap(prefix_sums: deque[WindowPrefixSum], minute: Minute, *, is_missing: bool) -> None:
    """Append a minute with no usable observation, optionally invalidating spanning windows."""
    _append_prefix_sum(prefix_sums, minute, is_missing=is_missing)


def _can_measure_window(
    prefix_sums: deque[WindowPrefixSum], last_closed_at: Minute | None, window_minutes: int
) -> bool:
    if len(prefix_sums) <= window_minutes:
        return False
    before_window = prefix_sums[-1 - window_minutes]
    if last_closed_at is not None and (
        before_window.minute is None or before_window.minute < last_closed_at
    ):
        return False
    return prefix_sums[-1].missing_minutes == before_window.missing_minutes


def evaluate_pooled_recovery(
    state: SeriesState,
    expectation: ExpectedValue,
    config: DeviationTrackerConfig,
    baseline: Baseline,
) -> PooledRecoveryCheck:
    """Return whether a window is measurable and whether it still shows an excess."""
    prefix_sums = state.count_prefix_sums
    key = expectation.key
    if uses_trials(key) and state.frozen_trial_reference is None:
        return _UNMEASURABLE
    assert prefix_sums is not None
    candidate_windows = (
        (state.active_window_minutes,)
        if state.active_window_minutes is not None
        else config.count_window_minutes
    )
    for window_minutes in candidate_windows:
        if not _can_measure_window(prefix_sums, state.last_closed_at, window_minutes):
            continue
        window_volume = (
            prefix_sums[-1].normalized_volume - prefix_sums[-1 - window_minutes].normalized_volume
        )
        if weight_key(key) and window_volume < 1:
            continue
        window_hit = detect_window_excess(
            state,
            expectation,
            config,
            baseline,
            config.window_hold_max_p,
            fixed_window_minutes=window_minutes,
        )
        return PooledRecoveryCheck(is_measurable=True, is_still_elevated=window_hit is not None)
    return _UNMEASURABLE


def detect_window_excess(
    state: SeriesState,
    expectation: ExpectedValue,
    config: DeviationTrackerConfig,
    baseline: Baseline,
    max_p_value: float,
    *,
    fixed_window_minutes: int | None = None,
) -> WindowHit | None:
    """Return the shortest window with enough evidence to reject its baseline."""
    prefix_sums = state.count_prefix_sums
    assert prefix_sums is not None
    min_excess_events = config.min_excess_events if max_p_value <= config.window_open_max_p else 1.0
    candidate_windows = (
        (fixed_window_minutes,)
        if fixed_window_minutes is not None
        else _select_candidate_windows(config, prefix_sums)
    )
    for window_minutes in candidate_windows:
        if not _can_measure_window(prefix_sums, state.last_closed_at, window_minutes):
            continue
        if uses_trials(expectation.key):
            window_hit = _test_trial_share_window(
                config, state, window_minutes, min_excess_events, max_p_value
            )
        else:
            window_hit = _test_event_count_window(
                config, baseline, state, expectation, window_minutes, min_excess_events, max_p_value
            )
        if window_hit is not None:
            return window_hit
    return None


def _test_event_count_window(
    config: DeviationTrackerConfig,
    baseline: Baseline,
    state: SeriesState,
    expectation: ExpectedValue,
    window_minutes: int,
    min_excess_events: float,
    max_p_value: float,
) -> WindowHit | None:
    """Compare counts against a frozen baseline using a negative binomial tail."""
    prefix_sums = state.count_prefix_sums
    assert prefix_sums is not None
    before_window, window_end = prefix_sums[-1 - window_minutes], prefix_sums[-1]
    observed_events = window_end.events - before_window.events
    # Freeze the level at the start of the window; minute fits inside a sparse change
    # could absorb failures before enough evidence accumulates to open the episode.
    if state.active_episode is not None:
        baseline_level = state.frozen_baseline.level if state.frozen_baseline is not None else None
    else:
        baseline_level = before_window.baseline_level
    if baseline_level is None:
        baseline_level = prefix_sums[-window_minutes].baseline_level
    if baseline_level is None:
        return None
    if state.active_episode is None:
        # A median of sparse minutes is zero even with steady traffic; their mean is not.
        trailing_level = _trailing_mean_baseline_level(
            prefix_sums, state.last_closed_at, window_minutes
        )
        if trailing_level is None:
            return None
        baseline_level = max(baseline_level, trailing_level)
    expected_events = baseline_level * (
        window_end.seasonal_denominator - before_window.seasonal_denominator
    )
    if (
        observed_events - expected_events < min_excess_events
        or (observed_events + 1) / (expected_events + 1) < config.min_change_ratio
    ):
        return None

    baseline_points = expectation.point_count
    prior_adjusted_expectation = expected_events + 0.5 * window_minutes / baseline_points
    expected_per_minute = prior_adjusted_expectation / window_minutes
    baseline_sigma = expectation.sigma if expected_per_minute >= 5 else config.min_model_sigma
    model_variance = max(
        config.min_model_sigma**2, baseline_sigma**2 - 1 / max(expected_per_minute, 1.0)
    )
    extrapolation_samples = window_end.extrapolation_samples - before_window.extrapolation_samples
    dispersion = _dispersion(state, prefix_sums, window_minutes)
    # Combine estimation uncertainty, model noise, event clumping, and sampling noise.
    relative_variance = (
        1 / (expected_per_minute * baseline_points)
        + model_variance
        + (dispersion - 1) / prior_adjusted_expectation
    )
    if extrapolation_samples > 0:
        relative_variance += 1 / extrapolation_samples
    tail_probability = negative_binomial_sf(
        observed_events, prior_adjusted_expectation, 1 / relative_variance
    )
    if tail_probability < max_p_value:
        rate_denominator: float = window_minutes
        if weight_key(expectation.key):
            rate_denominator = sum(
                (prefix_sums[i].seasonal_denominator - prefix_sums[i - 1].seasonal_denominator)
                / baseline.shape(expectation.key, hour_of(prefix_sums[i].minute or expectation.ts))
                for i in range(-window_minutes, 0)
            )
        if rate_denominator:
            return WindowHit(
                window_minutes,
                Deviation(
                    observed_events / rate_denominator,
                    expected_events / rate_denominator,
                    (observed_events + 1) / (prior_adjusted_expectation + 1),
                    _p_value_to_z_score(tail_probability),
                ),
                baseline_level=baseline_level,
            )
    return None


def _select_candidate_windows(
    config: DeviationTrackerConfig, prefix_sums: deque[WindowPrefixSum]
) -> tuple[int, ...]:
    """Try windows only when a minute lacks the volume to judge on its own."""
    lookback_minutes = min(LOOKBACK_MINUTES, len(prefix_sums) - 1)
    if lookback_minutes < MIN_HISTORY_MINUTES:
        return ()
    volume_per_minute = (
        prefix_sums[-1].normalized_volume - prefix_sums[-1 - lookback_minutes].normalized_volume
    ) / lookback_minutes
    if volume_per_minute >= 1:
        return ()
    windows = config.count_window_minutes
    first_window_index = next(
        (i for i, minutes in enumerate(windows) if minutes * volume_per_minute >= 1),
        len(windows) - 1,
    )
    return windows[first_window_index : first_window_index + 2]


def trial_reference_from_series(
    get_value: Callable[[SeriesKey, Minute], float | None],
    key: SeriesKey,
    excluded_minutes: set[Minute],
    before_minute: Minute,
) -> TrialReference | None:
    parts = rate_parts(key)
    trial_key = parts[2] if parts else samples_key(key)
    failures = trials = 0.0
    for offset_minutes in range(1, LOOKBACK_MINUTES + 1):
        minute = before_minute - offset_minutes * MINUTE
        if minute in excluded_minutes:
            continue
        rate, minute_trials = get_value(key, minute), get_value(trial_key, minute)
        if rate is not None and minute_trials:
            failures += round(rate * minute_trials)
            trials += minute_trials
    return TrialReference(failures, trials) if trials else None


def _trial_reference_from_prefix_sums(
    config: DeviationTrackerConfig,
    prefix_sums: deque[WindowPrefixSum],
    last_closed_at: Minute | None,
    end_index: int,
) -> TrialReference | None:
    start_index = _history_start(prefix_sums, last_closed_at, end_index)
    before_history, history_end = prefix_sums[start_index], prefix_sums[end_index]
    if _measured_minutes(prefix_sums, start_index, end_index) < MIN_HISTORY_MINUTES:
        return None
    trials = (
        history_end.normalized_volume - before_history.normalized_volume
    ) * config.min_samples_per_minute
    return (
        TrialReference(history_end.events - before_history.events, trials) if trials >= 1 else None
    )


def _test_trial_share_window(
    config: DeviationTrackerConfig,
    state: SeriesState,
    window_minutes: int,
    min_excess_events: float,
    max_p_value: float,
) -> WindowHit | None:
    """Compare sampled failures over sampled trials using a beta-binomial predictive tail."""
    prefix_sums = state.count_prefix_sums
    assert prefix_sums is not None
    before_window_index = len(prefix_sums) - 1 - window_minutes
    reference = (
        state.frozen_trial_reference
        if state.active_episode is not None
        else _trial_reference_from_prefix_sums(
            config, prefix_sums, state.last_closed_at, before_window_index
        )
    )
    if reference is None:
        return None
    prior_failures, prior_trials = reference
    before_window, window_end = prefix_sums[before_window_index], prefix_sums[-1]
    observed_failures = window_end.events - before_window.events
    window_trials = (
        window_end.normalized_volume - before_window.normalized_volume
    ) * config.min_samples_per_minute
    if window_trials < 1:
        return None
    expected_failures = window_trials * (prior_failures + 0.5) / (prior_trials + 1)
    ratio = (observed_failures + 1) / (expected_failures + 1)
    if observed_failures - expected_failures < min_excess_events or ratio < config.min_change_ratio:
        return None
    dispersion = _dispersion(state, prefix_sums, window_minutes)
    tail_probability = beta_binomial_sf(
        observed_failures / dispersion,
        window_trials / dispersion,
        prior_failures / dispersion + 0.5,
        max(0.0, prior_trials - prior_failures) / dispersion + 0.5,
    )
    if tail_probability < max_p_value:
        return WindowHit(
            window_minutes,
            Deviation(
                observed_failures / window_trials,
                expected_failures / window_trials,
                ratio,
                _p_value_to_z_score(tail_probability),
            ),
            reference,
        )
    return None


def _append_prefix_sum(
    prefix_sums: deque[WindowPrefixSum],
    minute: Minute,
    events: float = 0.0,
    expected_events: float = 0.0,
    extrapolation_samples: float = 0.0,
    normalized_volume: float = 0.0,
    seasonal_denominator: float = 0.0,
    baseline_level: Level | None = None,
    *,
    is_missing: bool = False,
) -> None:
    previous = prefix_sums[-1]
    prefix_sums.append(
        WindowPrefixSum(
            minute,
            previous.events + events,
            previous.expected_events + expected_events,
            previous.extrapolation_samples + extrapolation_samples,
            previous.missing_minutes + is_missing,
            previous.normalized_volume + normalized_volume,
            previous.seasonal_denominator + seasonal_denominator,
            baseline_level,
        )
    )


def find_excess_onset(
    prefix_sums: deque[WindowPrefixSum], window_minutes: int, min_change_ratio: float
) -> Minute:
    """Find the suffix of the window with the most excess events."""
    onset_minute = prefix_sums[-1].minute
    max_excess = running_excess = 0.0
    for i in range(-1, -1 - window_minutes, -1):
        after, before = prefix_sums[i], prefix_sums[i - 1]
        running_excess += (
            after.events
            - before.events
            - min_change_ratio * (after.expected_events - before.expected_events)
        )
        if running_excess > max_excess:
            max_excess, onset_minute = running_excess, after.minute
    assert onset_minute is not None
    return onset_minute


def _dispersion(
    state: SeriesState, prefix_sums: deque[WindowPrefixSum], window_minutes: int
) -> float:
    """Poisson inside an open episode, whose own traffic may be anomalous; else Pearson."""
    if state.active_episode is not None:
        return 1.0
    return _pearson_dispersion(prefix_sums, state.last_closed_at, window_minutes)


def _pearson_dispersion(
    prefix_sums: deque[WindowPrefixSum], last_closed_at: Minute | None, window_minutes: int
) -> float:
    """Pearson dispersion in the post-close minutes before the candidate window, floored at Poisson."""
    history_end = len(prefix_sums) - 1 - window_minutes
    history_start = _history_start(prefix_sums, last_closed_at, history_end)
    if history_end - history_start < MIN_HISTORY_MINUTES:
        return 1.0
    squared_residuals = total_expected_events = 0.0
    for i in range(history_start + 1, history_end + 1):
        current, previous = prefix_sums[i], prefix_sums[i - 1]
        if current.missing_minutes != previous.missing_minutes:
            continue
        observed_events = current.events - previous.events
        expected_events = current.expected_events - previous.expected_events
        squared_residuals += (observed_events - expected_events) ** 2
        total_expected_events += expected_events
    return max(1.0, squared_residuals / total_expected_events) if total_expected_events > 0 else 1.0


def _history_start(
    prefix_sums: deque[WindowPrefixSum], last_closed_at: Minute | None, history_end: int
) -> int:
    """Start of the lookback before `history_end`, excluding minutes before `last_closed_at`."""
    history_start = max(0, history_end - LOOKBACK_MINUTES)
    while last_closed_at is not None and history_start < history_end:
        start_minute = prefix_sums[history_start].minute
        if start_minute is not None and start_minute >= last_closed_at:
            break
        history_start += 1
    return history_start


def _trailing_mean_baseline_level(
    prefix_sums: deque[WindowPrefixSum], last_closed_at: Minute | None, window_minutes: int
) -> Level | None:
    """Mean events per seasonal denominator in the minutes after `last_closed_at` before the window."""
    history_end = len(prefix_sums) - 1 - window_minutes
    history_start = _history_start(prefix_sums, last_closed_at, history_end)
    if _measured_minutes(prefix_sums, history_start, history_end) < MIN_HISTORY_MINUTES:
        return None
    before_history, history_last = prefix_sums[history_start], prefix_sums[history_end]
    denominator = history_last.seasonal_denominator - before_history.seasonal_denominator
    if not denominator > 0:
        return Level(0.0)
    return Level((history_last.events - before_history.events) / denominator)


def _measured_minutes(prefix_sums: deque[WindowPrefixSum], start_index: int, end_index: int) -> int:
    missing_minutes = (
        prefix_sums[end_index].missing_minutes - prefix_sums[start_index].missing_minutes
    )
    return end_index - start_index - missing_minutes


def _p_value_to_z_score(tail_probability: float) -> float:
    return math.sqrt(max(0.0, -2 * math.log(max(tail_probability, 1e-300))))
