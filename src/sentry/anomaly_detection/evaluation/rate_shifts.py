"""Detect sustained increases in aggregate error and failed-request rates.

Compare the median seasonally adjusted log rate in the recent window with the
preceding window. A step must persist and clear both a pooled rate ratio and an
excess-event floor, so short spikes and changes driven by sparse counts do not
open change points.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import timedelta
from typing import NamedTuple

from sentry.anomaly_detection.contracts import (
    ChangeType,
    Episode,
    EpisodeAction,
    Metric,
    Minute,
    SeriesKey,
    ShapeMultiplier,
    Signal,
    hour_of,
)
from sentry.anomaly_detection.evaluation.baseline import Baseline
from sentry.anomaly_detection.evaluation.distributions import MAD_TO_SIGMA, MEDIAN_SE_FACTOR
from sentry.anomaly_detection.evaluation.series import MinuteSeries, rate_parts, uses_trials

MINUTE = timedelta(minutes=1)
RATE_FLOOR = 1e-6
RATES = frozenset({Signal.ERROR_RATE, Signal.FAILED_RATE})


class Observation(NamedTuple):
    """One usable minute of a watched rate series, with what the gates need to judge it."""

    minute: Minute
    # Numerator: errors, or for failed-request rates the failures scaled to sampled requests.
    events: float
    # Denominator: requests, or for failed-request rates the sampled requests behind the rate.
    requests: float
    # Seasonal shape of the minute's hour; dividing by it removes the usual daily pattern.
    shape: ShapeMultiplier
    # Total requests in the minute, used for the `min_requests` volume gate.
    traffic: float

    def log_rate(self, floor: float) -> float:
        # Not `level_of`: the floor is added before removing the shape, so the result is
        # the log of a floored rate's level, only ever compared with other log rates.
        return math.log((self.events / self.requests + floor) / self.shape)


@dataclass(frozen=True)
class RateShiftTrackerConfig:
    """Window sizes and thresholds for opening and closing change-point episodes."""

    # Length of the recent window, in minutes, that is tested for a shift.
    after_min: int = 30
    # Length of the historical window, in minutes, immediately before the recent window.
    before_min: int = 120
    # Check only on minutes of the hour divisible by this; the windows barely move per minute.
    every: int = 5
    # Consecutive qualifying checks needed to open, so a single noisy check cannot.
    persist: int = 3
    # Minimum recent/historical rate ratio, for both the median log shift and the pooled ratio.
    # An episode recovers once the median log shift falls below half of log(min_shift).
    min_shift: float = 1.3
    # Minimum z-score of the median log shift against the spread of the historical window.
    min_z: float = 4.0
    # Minimum extra events per minute attributable to the shift, so a large ratio on a
    # handful of events does not open an episode.
    min_excess: float = 2.0
    # Minimum median requests per minute across both windows for the series to be measurable.
    min_requests: float = 200.0
    # Minutes an episode stays open without observed recovery before it expires.
    hold: int = 150
    # How far back from the detection minute, in minutes, to search for the onset.
    split_min: int = 45
    # Events per minute added to both windows of the pooled ratio, so a step up from zero
    # events has a finite ratio.
    pseudo_events: float = 1.0


@dataclass
class RateShiftSeriesState:
    """Detection progress for one watched series; mutated on every check."""

    # Consecutive checks that cleared every gate; any failing or unmeasurable check resets it.
    hits: int = 0
    # The open change-point episode, if any. At most one is open per series.
    open: Episode | None = None
    # Median seasonally adjusted log rate of the historical window when the episode opened.
    # Recovery is measured against this frozen level, not the moving historical window.
    level_before: float = 0.0
    # While an episode is open, the minute it expires without observed recovery. After a
    # recovery close, the end of the cooldown before detection resumes.
    hold_until: Minute | None = None
    # Minutes covered by open spikes on this series, excluded from its windows.
    spike_minutes: set[Minute] = field(default_factory=set)
    # Last minute a spike episode was open on this series. Checks on that minute are skipped,
    # since the spike detector already reports the change.
    spike_seen: Minute | None = None


@dataclass(frozen=True)
class RateShiftTracker:
    """Track sustained rate shifts for the anomaly handler, not issue state.

    Frozen so `series` and `baseline` cannot be rebound away from the objects the evaluator
    shares with the other detectors; per-series progress lives in the mutable `state` values.
    """

    # Minute series by key, shared with the evaluator. Rates are rebuilt from their count parts.
    series: dict[SeriesKey, MinuteSeries]
    # Hourly seasonal shapes used to remove the daily pattern before comparing windows.
    baseline: Baseline
    cfg: RateShiftTrackerConfig = field(default_factory=RateShiftTrackerConfig)
    # Watched series in scoring order.
    state: dict[SeriesKey, RateShiftSeriesState] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.refresh()

    def refresh(self, *, project_id: int | None = None) -> int:
        new = [
            key
            for key in sorted(self.series)
            if (project_id is None or key.project_id == project_id)
            and key.signal in RATES
            and not key.dim_value
            and key not in self.state
        ]
        for key in new:
            self.state[key] = RateShiftSeriesState()
        return len(new)

    def note_spike(self, episode: Episode, minute: Minute) -> None:
        """Mark minutes covered by an open spike episode on a watched series."""
        state = self.state.get(episode.series_key)
        if state is None:
            return
        # Older minutes cannot enter a detection window again as event time advances.
        window_start = minute - (self.cfg.after_min + self.cfg.before_min) * MINUTE
        state.spike_minutes.intersection_update(_minutes(window_start, minute))
        state.spike_minutes.update(_minutes(max(episode.start - MINUTE, window_start), minute))
        state.spike_seen = minute

    def step(self, minute: Minute, *, project_id: int | None = None) -> list[EpisodeAction]:
        if minute.minute % self.cfg.every:
            return []
        actions = []
        for key in self.state:
            if project_id is not None and key.project_id != project_id:
                continue
            action = self._step(key, minute)
            if action is not None:
                actions.append(action)
        return actions

    def open_keys(self) -> set[SeriesKey]:
        return {key for key, state in self.state.items() if state.open}

    def expire(self, key: SeriesKey, at: Minute) -> Episode | None:
        """End the series' open shift without observing recovery, and reset its state."""
        state = self.state.get(key)
        if state is None or state.open is None:
            return None
        episode = state.open.replace(ended_at=at)
        self.state[key] = RateShiftSeriesState(
            spike_minutes=state.spike_minutes, spike_seen=state.spike_seen
        )
        return episode

    def forget(self, keys: Iterable[SeriesKey]) -> None:
        for key in keys:
            self.state.pop(key, None)

    def drop_projects(self, keep: set[int]) -> None:
        self.forget([key for key in self.state if key.project_id not in keep])

    def _step(self, key: SeriesKey, minute: Minute) -> EpisodeAction | None:
        config, state = self.cfg, self.state[key]
        recent_boundary = minute - config.after_min * MINUTE
        history_start = recent_boundary - config.before_min * MINUTE
        observations = self._observations(key, history_start, minute)
        historical_points = [point for point in observations if point.minute <= recent_boundary]
        recent_points = [point for point in observations if point.minute > recent_boundary]
        measurable = (
            len(recent_points) >= max(1, config.after_min // 2)
            and len(historical_points) >= max(1, config.before_min // 2)
            and statistics.median(point.traffic for point in observations) >= config.min_requests
        )
        min_log_shift = math.log(config.min_shift)

        if episode := state.open:
            # The hold expires even while traffic is too low to measure recovery.
            recovered = changed = False
            if measurable:
                # Recovery uses the frozen pre-change level, not the moving historical window.
                recent_log_rates = [point.log_rate(RATE_FLOOR) for point in recent_points]
                log_shift = statistics.median(recent_log_rates) - state.level_before
                pooled_ratio = self._pooled_ratio(historical_points, recent_points)
                peak_ratio = max(episode.peak_ratio, min(math.exp(log_shift), pooled_ratio))
                if changed := peak_ratio != episode.peak_ratio:
                    state.open = episode = episode.replace(peak_ratio=peak_ratio)
                recovered = log_shift < min_log_shift / 2
            if recovered:
                # Wait until the recent window holds only post-recovery minutes, then resume
                # detection so a new regression opens its own episode.
                state.open = None
                state.hold_until = minute + config.after_min * MINUTE
                return "close", episode.replace(ended_at=minute)
            if state.hold_until is not None and minute >= state.hold_until:
                state.open = None
                return "expire", episode.replace(ended_at=minute)
            return ("update", episode) if changed else None
        if (
            not measurable
            or (state.hold_until is not None and minute < state.hold_until)
            or state.spike_seen == minute
        ):
            state.hits = 0
            return None

        # A fixed rate floor and raw hourly shapes keep the frozen level comparable.
        recent_log_rates = [point.log_rate(RATE_FLOOR) for point in recent_points]
        historical_log_rates = [point.log_rate(RATE_FLOOR) for point in historical_points]
        pooled_ratio = self._pooled_ratio(historical_points, recent_points)
        recent_level = statistics.median(recent_log_rates)
        historical_level = statistics.median(historical_log_rates)

        log_shift = recent_level - historical_level
        median_deviation = statistics.median(
            abs(rate - historical_level) for rate in historical_log_rates
        )
        historical_sigma = max(MAD_TO_SIGMA * median_deviation, 0.05)
        standard_error = (
            MEDIAN_SE_FACTOR
            * historical_sigma
            * math.sqrt(1 / len(recent_log_rates) + 1 / len(historical_log_rates))
        )
        z_score = log_shift / standard_error
        excess_per_minute = statistics.mean(point.events for point in recent_points) * (
            1 - math.exp(-min(log_shift, math.log(max(pooled_ratio, 1.0))))
        )
        if not (
            log_shift >= min_log_shift
            and pooled_ratio >= config.min_shift
            and z_score >= config.min_z
            and excess_per_minute >= config.min_excess
        ):
            state.hits = 0
            return None
        state.hits += 1
        if state.hits < config.persist:
            return None

        onset_search_start = minute - config.split_min * MINUTE
        estimated_onset = _split(
            [
                (point.minute, point.log_rate(RATE_FLOOR))
                for point in observations
                if point.minute > onset_search_start
            ]
        )
        onset = estimated_onset or recent_boundary
        episode = Episode(
            series_key=key,
            change_type=ChangeType.CHANGE_POINT,
            start=onset,
            actual=_rate([point for point in observations if point.minute >= onset]),
            # Minutes from the onset on are part of the shift, even inside the historical window.
            expected=_rate(
                [point for point in historical_points if point.minute < onset] or historical_points
            ),
            confidence=round(min(0.99, 0.5 + 0.05 * z_score), 2),
            detected_at=minute,
            peak_ratio=pooled_ratio,
            open_ratio=pooled_ratio,
        )
        state.open = episode
        state.level_before = historical_level
        state.hits = 0
        state.hold_until = minute + config.hold * MINUTE
        return "open", episode

    def _observations(self, key: SeriesKey, start: Minute, end: Minute) -> list[Observation]:
        parts = rate_parts(key)
        assert parts is not None
        numerator, denominator, samples = (self.series.get(part, {}) for part in parts)
        total_traffic = self.series.get(
            SeriesKey(key.project_id, key.env, Signal.REQUESTS, Metric.COUNT), {}
        )
        spike_minutes = self.state[key].spike_minutes
        observations = []
        for minute in _minutes(start, end):
            if minute in spike_minutes:
                continue
            requests, events = denominator.get(minute), numerator.get(minute)
            if not requests or events is None:
                continue
            if uses_trials(key):
                # Extrapolated failures count each sampled failure many times over, so weigh
                # the rate as failures out of the sampled requests behind it.
                if not (trials := samples.get(minute)):
                    continue
                events, requests = events / requests * trials, trials
            observations.append(
                Observation(
                    minute,
                    events,
                    requests,
                    self.baseline.shape(key, hour_of(minute)),
                    total_traffic.get(minute) or requests,
                )
            )
        return observations

    def _pooled_ratio(self, before: list[Observation], after: list[Observation]) -> float:
        # Add the event prior before normalizing so it has the same units as the observations.
        prior = self.cfg.pseudo_events
        return _seasonal_rate(after, prior) / _seasonal_rate(before, prior)


def _rate(points: list[Observation]) -> float:
    requests = sum(point.requests for point in points)
    return sum(point.events for point in points) / requests if requests else 0.0


def _seasonal_rate(points: list[Observation], prior: float) -> float:
    return (sum(point.events for point in points) + prior * len(points)) / sum(
        point.requests * point.shape for point in points
    )


def _minutes(start: Minute, end: Minute) -> Iterator[Minute]:
    minute = start + MINUTE
    while minute <= end:
        yield minute
        minute += MINUTE


def _split(values: list[tuple[Minute, float]]) -> Minute | None:
    """Find the upward split maximizing the difference in means, weighted by sample sizes."""
    sample_count = len(values)
    if sample_count < 10:
        return None
    cumulative_rates = [0.0]
    for _, log_rate in values:
        cumulative_rates.append(cumulative_rates[-1] + log_rate)
    best_score = 0.0
    best_minute = None
    for split_index in range(5, sample_count - 4):
        recent_count = sample_count - split_index
        historical_mean = cumulative_rates[split_index] / split_index
        recent_mean = (
            cumulative_rates[sample_count] - cumulative_rates[split_index]
        ) / recent_count
        score = (recent_mean - historical_mean) * math.sqrt(
            split_index * recent_count / sample_count
        )
        if score > best_score:
            best_score = score
            best_minute = values[split_index][0]
    return best_minute
