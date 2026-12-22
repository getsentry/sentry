"""Minute-by-minute anomaly detection over aggregates, independent of collection."""

import math
from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import timedelta
from statistics import median, median_high
from typing import Literal, NamedTuple

from sentry.anomaly_detection.contracts import (
    ChangeType,
    Episode,
    EpisodeAction,
    ExpectedValue,
    Hour,
    Level,
    Metric,
    Minute,
    SeriesKey,
    Signal,
    hour_of,
    level_of,
)
from sentry.anomaly_detection.evaluation import count_windows, quality
from sentry.anomaly_detection.evaluation.baseline import MINUTE, Baseline, weight_key
from sentry.anomaly_detection.evaluation.count_windows import (
    Deviation,
    MinuteObservation,
    TrialReference,
    WindowHit,
    WindowPrefixSum,
)
from sentry.anomaly_detection.evaluation.series import (
    MinuteSeries,
    has_traffic,
    is_share,
    rate_parts,
    samples_key,
    uses_trials,
)


class OpenQuorum(NamedTuple):
    """How many flagged minutes within a rolling window are needed to open an episode."""

    required_minutes: int
    window_minutes: int


@dataclass(frozen=True)
class WatchRule:
    """Which series to watch, which direction of change to look for, and how to label it."""

    signal: Signal
    metric: Metric
    direction: Literal["up", "down"]
    change_type: ChangeType
    is_sliced: bool = False
    only_without_requests: bool = False
    open_quorum: OpenQuorum = OpenQuorum(required_minutes=3, window_minutes=5)


WATCH_RULES = (
    WatchRule(Signal.ERROR_RATE, Metric.ERRORS_PER_REQUEST, "up", ChangeType.SPIKE),
    WatchRule(Signal.FAILED_RATE, Metric.FAILED_PER_REQUEST, "up", ChangeType.SPIKE),
    WatchRule(Signal.ERRORS, Metric.COUNT_UNIQUE_USER, "up", ChangeType.SPIKE),
    WatchRule(Signal.ERRORS, Metric.COUNT, "up", ChangeType.SPIKE, only_without_requests=True),
    WatchRule(
        Signal.REQUESTS,
        Metric.COUNT,
        "down",
        ChangeType.DROP,
        open_quorum=OpenQuorum(required_minutes=8, window_minutes=10),
    ),
    WatchRule(Signal.ENDPOINTS, Metric.P95_DURATION, "up", ChangeType.SLOWDOWN, is_sliced=True),
    WatchRule(Signal.OUTBOUND_DB, Metric.P95_DURATION, "up", ChangeType.SLOWDOWN, is_sliced=True),
    WatchRule(Signal.OUTBOUND_HTTP, Metric.P95_DURATION, "up", ChangeType.SLOWDOWN, is_sliced=True),
    WatchRule(Signal.ENDPOINTS, Metric.FAILURE_RATE, "up", ChangeType.SPIKE, is_sliced=True),
    WatchRule(Signal.OUTBOUND_HTTP, Metric.FAILURE_RATE, "up", ChangeType.SPIKE, is_sliced=True),
    WatchRule(Signal.AI_MODELS, Metric.FAILURE_RATE, "up", ChangeType.SPIKE, is_sliced=True),
    WatchRule(Signal.AI_TOOLS, Metric.FAILURE_RATE, "up", ChangeType.SPIKE, is_sliced=True),
    WatchRule(Signal.AI_CALLS, Metric.COST, "up", ChangeType.SPIKE),
)


class SustainedSlowdownConfig(NamedTuple):
    """Thresholds for marking an open slowdown episode as sustained."""

    min_median_ratio: float
    min_duration_minutes: float


@dataclass(frozen=True)
class DeviationTrackerConfig:
    min_change_ratio: float = 1.5
    min_samples_per_minute: float = 20.0
    min_excess_events: float = 5.0
    min_excess_latency_ms: float = 20.0
    min_excess_cost_usd: float = 1.0
    min_cost_samples: float = 5.0
    ratio_prior_events: float = 1.0
    count_window_minutes: tuple[int, ...] = (5, 15, 60, 240)
    window_open_max_p: float = 3.2e-5
    window_hold_max_p: float = 0.01
    min_model_sigma: float = 0.1
    sustained_slowdown_min_samples: float = 3.0
    escalation_factor: float = 3.0
    escalation_streak_minutes: int = 3
    recovery_minutes_to_close: int = 10
    max_recovery_minutes: int = 20
    chronic_expiry_hours: float = 24.0
    sustained_slowdown: SustainedSlowdownConfig | None = SustainedSlowdownConfig(
        min_median_ratio=3.0, min_duration_minutes=30.0
    )


class MinuteCheck(NamedTuple):
    """A minute's evaluation outcome for the open-quorum buffer."""

    minute: Minute
    is_flagged: bool
    actual: float | None


class MinuteSupport(NamedTuple):
    """Whether a minute has the volume to count toward recovery, and to be flagged."""

    has_min_samples: bool
    can_flag: bool


@dataclass(frozen=True)
class FrozenBaseline:
    """Baseline snapshot frozen when an episode opens, used until it closes."""

    level: Level
    sigma: float
    point_count: int


@dataclass
class SeriesState:
    """Rolling detection state and frozen episode baseline for one watched series."""

    recent_minutes: deque[MinuteCheck] = field(default_factory=lambda: deque(maxlen=5))
    active_episode: Episode | None = None
    frozen_baseline: FrozenBaseline | None = None
    excluded_minutes: set[Minute] = field(default_factory=set)
    recovery_countdown: int = 0
    escalation_base_ratio: float = 1.0
    escalation_streak_ratios: list[float] = field(default_factory=list)
    count_prefix_sums: deque[WindowPrefixSum] | None = None
    active_window_minutes: int | None = None
    frozen_trial_reference: TrialReference | None = None
    last_closed_at: Minute | None = None
    recent_slowdown_ratios: deque[float | None] = field(default_factory=lambda: deque(maxlen=30))


@dataclass
class DeviationTrackerState:
    """Watched series, their rolling detection state, and exclusions; everything a restart needs."""

    watched_rules: dict[SeriesKey, WatchRule] = field(default_factory=dict)
    series_states: dict[SeriesKey, SeriesState] = field(default_factory=dict)
    excluded_series: dict[SeriesKey, str] = field(default_factory=dict)
    # Ratio priors are computed on the first observation in an hour with usual volume, not at
    # the hour boundary; recomputing a prior mid-hour after a restart would change sizing.
    hourly_ratio_priors: dict[tuple[SeriesKey, Hour], float] = field(default_factory=dict)


class DeviationTracker:
    """Evaluate watched series minute by minute and track their change episodes."""

    def __init__(
        self,
        series: dict[SeriesKey, MinuteSeries],
        baseline: Baseline,
        config: DeviationTrackerConfig | None = None,
        state: DeviationTrackerState | None = None,
    ):
        self.series = series
        self.baseline = baseline
        self.config = config or DeviationTrackerConfig()
        self.state = state or DeviationTrackerState()
        self.refresh()

    def refresh(self, *, project_id: int | None = None) -> int:
        """Start watching newly available series; preserve existing episode state."""
        added = 0
        state = self.state
        for key in sorted(
            self.series.keys() - state.watched_rules.keys() - state.excluded_series.keys()
        ):
            if project_id is not None and key.project_id != project_id:
                continue
            for rule in WATCH_RULES:
                if (key.signal, key.metric, bool(key.dim_value)) != (
                    rule.signal,
                    rule.metric,
                    rule.is_sliced,
                ):
                    continue
                if rule.only_without_requests and has_traffic(self.series, key.project_id, key.env):
                    continue
                state.watched_rules[key] = rule
                state.series_states[key] = SeriesState(
                    recent_minutes=deque(maxlen=rule.open_quorum.window_minutes)
                )
                added += 1
                break
        return added

    def prune_ratio_priors(self, current_hour: Hour, *, project_id: int) -> None:
        priors = self.state.hourly_ratio_priors
        for cache_key in list(priors):
            if cache_key[0].project_id == project_id and cache_key[1] != current_hour:
                del priors[cache_key]

    def update_quality_exclusions(self, minute: Minute, *, project_id: int) -> None:
        """Exclude series whose last hour can't support detection; restore recovered ones.

        Uses only observed history and doesn't abandon recovery of an open episode.
        """
        lookback_minutes = [minute - offset * MINUTE for offset in range(60)]
        hourly_series = {
            key: {
                observed_minute: values[observed_minute]
                for observed_minute in lookback_minutes
                if observed_minute in values
            }
            for key, values in self.series.items()
            if key.project_id == project_id
            and key.metric in (Metric.P95_DURATION, Metric.COUNT_SAMPLE)
        }
        state = self.state
        assessment = quality.assess_p95_quality(hourly_series)
        state.excluded_series.update(assessment.broken)
        restored_series = bool(assessment.healthy & state.excluded_series.keys())
        for key in assessment.healthy:
            state.excluded_series.pop(key, None)
        for key in state.excluded_series.keys() & state.watched_rules.keys():
            if key.project_id == project_id and state.series_states[key].active_episode is None:
                del state.watched_rules[key]
                del state.series_states[key]
        if restored_series:
            self.refresh(project_id=project_id)

    def has_novelty_observation(self, key: SeriesKey, minute: Minute) -> bool:
        rule = self.state.watched_rules.get(key)
        if rule is None or key in self.state.excluded_series or self._value_at(key, minute) is None:
            return False
        if rule.change_type == ChangeType.SLOWDOWN:
            samples = self._value_at(samples_key(key), minute)
            return samples is not None and samples >= self.config.min_samples_per_minute
        return True

    def has_anomalous_observation(self, episode: Episode, minute: Minute) -> bool:
        """Whether this tick's minute or window test flagged the active episode."""
        state = self.state.series_states.get(episode.series_key)
        if (
            state is None
            or state.active_episode is not episode
            or episode.series_key in self.state.excluded_series
            or not state.recent_minutes
        ):
            return False
        latest_check = state.recent_minutes[-1]
        return latest_check.minute == minute and latest_check.is_flagged

    def open_keys(self) -> set[SeriesKey]:
        return {
            key
            for key, state in self.state.series_states.items()
            if state.active_episode is not None
        }

    def step(self, minute: Minute) -> list[EpisodeAction]:
        """Evaluate every watched series at `minute` and return the episode actions taken."""
        return [
            action
            for key, rule in self.state.watched_rules.items()
            if (action := self.step_series(key, rule, minute))
        ]

    def expire(self, key: SeriesKey, at: Minute) -> Episode | None:
        """End the series' open episode without observing recovery, and reset its state."""
        state = self.state.series_states.get(key)
        if state is None or state.active_episode is None:
            return None
        episode = state.active_episode
        episode.ended_at = at
        self.state.series_states[key] = SeriesState(
            recent_minutes=deque(maxlen=state.recent_minutes.maxlen)
        )
        return episode

    def forget(self, keys: Iterable[SeriesKey]) -> None:
        state = self.state
        forgotten = set(keys)
        for key in forgotten:
            state.watched_rules.pop(key, None)
            state.series_states.pop(key, None)
            state.excluded_series.pop(key, None)
        for cache_key in list(state.hourly_ratio_priors):
            if cache_key[0] in forgotten:
                del state.hourly_ratio_priors[cache_key]

    def drop_projects(self, keep: set[int]) -> None:
        state = self.state
        keys = (
            state.watched_rules.keys() | state.series_states.keys() | state.excluded_series.keys()
        )
        keys |= {key for key, _ in state.hourly_ratio_priors}
        self.forget(key for key in keys if key.project_id not in keep)

    def _value_at(self, key: SeriesKey, minute: Minute) -> float | None:
        return self.series.get(key, {}).get(minute)

    def _weights(self, key: SeriesKey) -> MinuteSeries | None:
        denominator_key = weight_key(key)
        return self.series.get(denominator_key) if denominator_key else None

    def _trailing_hour_median(self, key: SeriesKey, minute: Minute) -> float:
        series = self.series.get(key, {})
        values = [
            value
            for offset in range(1, 61)
            if (value := series.get(minute - offset * MINUTE)) is not None
        ]
        return median_high(values) if values else 0.0

    def _ratio_prior(self, key: SeriesKey, minute: Minute) -> float:
        """Size changes against a one-event prior at the usual volume, not an exact zero."""
        if key.metric == Metric.COST:
            return self.config.min_excess_cost_usd
        denominator_key = weight_key(key)
        if denominator_key is None:
            return self.config.ratio_prior_events if key.metric.is_count else 1e-9
        cache_key = (key, hour_of(minute))
        priors = self.state.hourly_ratio_priors
        if cache_key not in priors:
            typical_volume = self._trailing_hour_median(denominator_key, minute)
            if typical_volume <= 0:
                # No usual volume to size against yet. Don't hold the widest prior all hour
                # once traffic resumes; it would hide rate changes until the next hour.
                return 1.0
            priors[cache_key] = min(1.0, self.config.ratio_prior_events / typical_volume)
        return priors[cache_key]

    def _baseline_expectation(
        self, key: SeriesKey, state: SeriesState, minute: Minute
    ) -> ExpectedValue | None:
        if state.frozen_baseline is not None:
            frozen = state.frozen_baseline
            return self.baseline.anchored(
                key, minute, frozen.level, frozen.sigma, frozen.point_count
            )
        return self.baseline.expected(
            key,
            self.series.get(key, {}),
            minute,
            state.excluded_minutes,
            weights=self._weights(key),
            pending={check.minute for check in state.recent_minutes if check.is_flagged},
        )

    def step_series(self, key: SeriesKey, rule: WatchRule, minute: Minute) -> EpisodeAction | None:
        config, state = self.config, self.state.series_states[key]
        # An excluded series can finish recovering, but cannot reopen before the
        # next quality check re-enables it.
        if state.active_episode is None and (
            key in self.state.excluded_series
            or (rule.only_without_requests and has_traffic(self.series, key.project_id, key.env))
        ):
            state.recent_minutes.clear()
            state.count_prefix_sums = None
            return None
        actual = self._value_at(key, minute)
        parts = rate_parts(key)
        is_slowdown = rule.change_type == ChangeType.SLOWDOWN
        is_sampled_share = is_share(key)
        sample_key = samples_key(key)
        samples = self._value_at(sample_key, minute)
        uses_count_windows = bool(config.count_window_minutes) and (
            parts is not None
            or is_sampled_share
            or (key.signal, key.metric) == (Signal.ERRORS, Metric.COUNT)
        )
        if uses_count_windows and state.count_prefix_sums is None:
            state.count_prefix_sums = deque(
                [WindowPrefixSum(None, 0, 0, 0, 0, 0, 0, 0, None)],
                maxlen=max(config.count_window_minutes) + count_windows.LOOKBACK_MINUTES + 1,
            )
        prefix_sums = state.count_prefix_sums if uses_count_windows else None
        # Exclusions only affect recent baseline windows; the open episode's reference is frozen.
        baseline_horizon = self.baseline.cfg.window_min + self.baseline.cfg.reach_back_min
        state.excluded_minutes.discard(minute - (baseline_horizon + 1) * MINUTE)

        is_upward = rule.direction == "up"
        numerator_events, denominator_count, denominator_samples = (
            (self._value_at(part_key, minute) for part_key in parts)
            if parts
            else (None, None, None)
        )
        missing_rate_parts = parts is not None and (
            numerator_events is None or not denominator_count or not denominator_samples
        )
        missing_share_samples = is_sampled_share and not samples
        missing_drop_samples = not is_upward and sample_key in self.series and samples is None
        if actual is None or missing_rate_parts or missing_share_samples or missing_drop_samples:
            # Explicit zero sample trials contribute nothing; unknown coverage invalidates the
            # window. A minute without requests has none, even where its events are absent.
            has_zero_trials = (is_sampled_share and samples == 0) or (
                parts is not None and denominator_count == 0
            )
            self._record_unavailable_minute(
                state, prefix_sums, minute, is_slowdown, is_missing=not has_zero_trials
            )
            return None
        expectation = self._baseline_expectation(key, state, minute)
        if expectation is None:
            self._record_unavailable_minute(
                state, prefix_sums, minute, is_slowdown, is_missing=True
            )
            return None
        observation = MinuteObservation(
            actual, samples, numerator_events, denominator_count, denominator_samples
        )

        prior = self._ratio_prior(key, minute)
        ratio = (actual + prior) / (expectation.expected + prior)
        clears_min_ratio = (
            ratio >= config.min_change_ratio if is_upward else ratio <= 1 / config.min_change_ratio
        )
        z_score = expectation.zscore(actual) if clears_min_ratio else 0.0
        z_threshold = self.baseline.cfg.k
        outside_baseline_band = z_score > z_threshold if is_upward else z_score < -z_threshold
        if is_upward:
            support = self._check_upward_support(key, rule, expectation.expected, observation)
        elif samples is None:
            support = MinuteSupport(
                has_min_samples=True,
                can_flag=expectation.expected >= config.min_samples_per_minute,
            )
        else:
            # A genuine drop reduces its own sample count. Judge it against its pre-drop volume,
            # and retain that evidence once the drop is open.
            support = MinuteSupport(
                has_min_samples=samples >= config.min_samples_per_minute,
                can_flag=outside_baseline_band
                and (
                    state.active_episode is not None
                    or self._trailing_hour_median(sample_key, minute)
                    >= config.min_samples_per_minute
                ),
            )
        is_flagged = outside_baseline_band and support.can_flag
        blocks_recovery = outside_baseline_band
        can_count_recovery = support.has_min_samples
        if is_slowdown:
            state.recent_slowdown_ratios.append(
                ratio if (samples or 0) >= config.sustained_slowdown_min_samples else None
            )

        deviation = Deviation(actual, expectation.expected, ratio, z_score)
        window_hit: WindowHit | None = None
        if prefix_sums is not None:
            count_windows.record_observation(
                prefix_sums,
                minute,
                expectation,
                observation,
                config=config,
                shape=self.baseline.shape(key, hour_of(minute)),
                episode_open=state.active_episode is not None,
                last_closed_at=state.last_closed_at,
            )
            if not is_flagged:
                if state.active_episode is None or state.active_window_minutes is not None:
                    window_hit = count_windows.detect_window_excess(
                        state,
                        expectation,
                        config,
                        config.window_open_max_p,
                        fixed_window_minutes=state.active_window_minutes,
                    )
                if window_hit is not None:
                    deviation = window_hit.deviation
                    is_flagged = blocks_recovery = True
                elif state.active_episode is not None and (
                    state.active_window_minutes is not None or not support.has_min_samples
                ):
                    recovery_check = count_windows.evaluate_pooled_recovery(
                        state, expectation, config
                    )
                    can_count_recovery = recovery_check.is_measurable
                    blocks_recovery = blocks_recovery or recovery_check.is_still_elevated

        state.recent_minutes.append(MinuteCheck(minute, is_flagged, actual))
        if state.active_episode is None:
            if (
                is_flagged
                and sum(check.is_flagged for check in state.recent_minutes)
                >= rule.open_quorum.required_minutes
            ):
                return self._open_episode(rule, state, expectation, deviation, window_hit)
            return None
        return self._update_episode(
            state,
            rule,
            minute,
            deviation,
            blocks_recovery=blocks_recovery,
            is_flagged=is_flagged,
            can_count_recovery=can_count_recovery,
            # Pooled recovery can be measurable without making the raw minute
            # trustworthy. Only a strong window hit replaces its deviation.
            can_update_peak=is_flagged or support.has_min_samples,
        )

    @staticmethod
    def _record_unavailable_minute(
        state: SeriesState,
        prefix_sums: deque[WindowPrefixSum] | None,
        minute: Minute,
        is_slowdown: bool,
        *,
        is_missing: bool,
    ) -> None:
        if prefix_sums is not None:
            count_windows.record_gap(prefix_sums, minute, is_missing=is_missing)
        state.recent_minutes.append(MinuteCheck(minute, is_flagged=False, actual=None))
        state.escalation_streak_ratios.clear()
        if is_slowdown:
            state.recent_slowdown_ratios.append(None)

    def _check_upward_support(
        self,
        key: SeriesKey,
        rule: WatchRule,
        expected: float,
        observation: MinuteObservation,
    ) -> MinuteSupport:
        """Return whether normal and anomalous readings are sufficiently supported."""
        config = self.config
        actual, samples, numerator_events, denominator_count, denominator_samples = observation
        if uses_trials(key):
            trials = observation.sampled_trials
            has_min_samples = trials >= config.min_samples_per_minute
            return MinuteSupport(
                has_min_samples,
                has_min_samples and (actual - expected) * trials >= config.min_excess_events,
            )
        if numerator_events is not None and denominator_count and denominator_samples:
            has_min_samples = denominator_samples >= config.min_samples_per_minute
            return MinuteSupport(
                has_min_samples,
                has_min_samples
                and numerator_events - expected * denominator_count >= config.min_excess_events,
            )
        if rule.change_type == ChangeType.SLOWDOWN:
            has_min_samples = (samples or 0.0) >= config.min_samples_per_minute
            return MinuteSupport(
                has_min_samples,
                has_min_samples and actual - expected >= config.min_excess_latency_ms,
            )
        if key.metric == Metric.COST:
            return MinuteSupport(
                True,
                (samples or 0.0) >= config.min_cost_samples
                and actual - expected >= config.min_excess_cost_usd,
            )
        return MinuteSupport(True, actual - expected >= config.min_excess_events)

    def _open_episode(
        self,
        rule: WatchRule,
        state: SeriesState,
        expectation: ExpectedValue,
        deviation: Deviation,
        window_hit: WindowHit | None,
    ) -> EpisodeAction:
        key, minute = expectation.key, expectation.ts
        actual, expected, ratio, z_score = deviation
        flagged_checks = [check for check in state.recent_minutes if check.is_flagged]
        anchor_minute = episode_start = flagged_checks[0].minute
        change_type = rule.change_type
        if change_type == ChangeType.DROP and all(check.actual == 0 for check in flagged_checks):
            change_type = ChangeType.SILENCE
        opening_window_minutes = window_hit.window_minutes if window_hit is not None else None
        if opening_window_minutes is not None:
            assert state.count_prefix_sums is not None
            episode_start = min(
                episode_start,
                count_windows.find_excess_onset(
                    state.count_prefix_sums, opening_window_minutes, self.config.min_change_ratio
                ),
            )
        episode = Episode(
            key,
            change_type,
            episode_start,
            actual,
            expected,
            _confidence_from_z_score(z_score, self.baseline.cfg.k),
            detected_at=minute,
            peak_ratio=ratio,
            open_ratio=ratio,
        )
        anchor_expectation = self.baseline.expected(
            key,
            self.series[key],
            anchor_minute,
            state.excluded_minutes,
            weights=self._weights(key),
        )
        if anchor_expectation is None:
            anchor_minute, anchor_expectation = minute, expectation
        frozen_level = level_of(
            anchor_expectation.expected, self.baseline.shape(key, hour_of(anchor_minute))
        )
        if window_hit is not None and window_hit.baseline_level is not None:
            # The window's excess predates the anchor and inflates its baseline; hold the
            # episode to the level the window was judged against.
            frozen_level = window_hit.baseline_level
        state.frozen_baseline = FrozenBaseline(
            level=frozen_level,
            sigma=anchor_expectation.sigma,
            point_count=anchor_expectation.point_count,
        )
        state.excluded_minutes.update(check.minute for check in flagged_checks)
        if uses_trials(key):
            state.frozen_trial_reference = (
                window_hit.trial_reference
                if window_hit is not None
                else count_windows.trial_reference_from_series(
                    self._value_at, key, state.excluded_minutes, anchor_minute
                )
            )
        state.active_episode = episode
        state.active_window_minutes = opening_window_minutes
        state.recovery_countdown = self.config.recovery_minutes_to_close
        state.escalation_base_ratio = ratio
        state.escalation_streak_ratios.clear()
        return "open", episode

    def _update_episode(
        self,
        state: SeriesState,
        rule: WatchRule,
        minute: Minute,
        deviation: Deviation,
        *,
        blocks_recovery: bool,
        is_flagged: bool,
        can_count_recovery: bool,
        can_update_peak: bool,
    ) -> EpisodeAction | None:
        config = self.config
        episode = state.active_episode
        assert episode is not None
        actual, expected, ratio, z_score = deviation
        if is_flagged:
            state.recovery_countdown = min(
                config.max_recovery_minutes, state.recovery_countdown + 1
            )
        elif can_count_recovery and not blocks_recovery:
            state.recovery_countdown = max(0, state.recovery_countdown - 1)
        if rule.change_type == ChangeType.SLOWDOWN:
            elapsed_minutes = (minute - episode.start) // MINUTE
            episode_slowdown_ratios = [
                ratio_value
                for ratio_value in list(state.recent_slowdown_ratios)[-elapsed_minutes - 1 :]
                if ratio_value is not None
            ]
            episode.recent_ratio = (
                median(episode_slowdown_ratios) if len(episode_slowdown_ratios) >= 15 else None
            )
            sustained = config.sustained_slowdown
            if (
                sustained
                and episode.sustained_at is None
                and episode.recent_ratio is not None
                and episode.recent_ratio >= sustained.min_median_ratio
                and elapsed_minutes >= sustained.min_duration_minutes
            ):
                episode.sustained_at = minute
        state.excluded_minutes.add(minute)
        direction_sign = 1 if rule.direction == "up" else -1
        if can_update_peak and (ratio - episode.peak_ratio) * direction_sign > 0:
            episode.peak_ratio, episode.actual, episode.expected = ratio, actual, expected
            if z_score:
                episode.confidence = max(
                    episode.confidence, _confidence_from_z_score(z_score, self.baseline.cfg.k)
                )
        if is_flagged and direction_sign * math.log(
            ratio / state.escalation_base_ratio
        ) >= math.log(config.escalation_factor):
            state.escalation_streak_ratios.append(ratio)
        else:
            state.escalation_streak_ratios.clear()
        if len(state.escalation_streak_ratios) >= config.escalation_streak_minutes:
            state.escalation_base_ratio = median(state.escalation_streak_ratios)
            episode.escalations.append(
                (
                    minute - (config.escalation_streak_minutes - 1) * MINUTE,
                    state.escalation_base_ratio,
                )
            )
            state.escalation_streak_ratios.clear()
            return "escalate", episode
        if state.recovery_countdown == 0:
            return self._close_episode(state, episode, minute, as_chronic_expiry=False)
        # Elapsed time alone: an episode held between its thresholds never drains or flags.
        if minute - episode.start >= timedelta(hours=config.chronic_expiry_hours):
            return self._close_episode(state, episode, minute, as_chronic_expiry=True)
        return None

    def _close_episode(
        self,
        state: SeriesState,
        episode: Episode,
        minute: Minute,
        *,
        as_chronic_expiry: bool,
    ) -> EpisodeAction:
        episode.ended_at = minute
        if as_chronic_expiry:
            # Not recovered after chronic_expiry_hours: taken as the new level.
            state.excluded_minutes = {
                excluded_minute
                for excluded_minute in state.excluded_minutes
                if excluded_minute < episode.start
            }
        state.active_episode = None
        state.frozen_baseline = None
        state.recovery_countdown = 0
        state.active_window_minutes = None
        state.frozen_trial_reference = None
        state.last_closed_at = minute
        state.recent_minutes.clear()
        state.recent_slowdown_ratios.clear()
        return ("expire" if as_chronic_expiry else "close"), episode


def _confidence_from_z_score(z_score: float, z_threshold: float) -> float:
    return round(min(0.99, 0.5 + 0.1 * (abs(z_score) - z_threshold)), 2)
