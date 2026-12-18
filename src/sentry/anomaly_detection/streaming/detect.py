"""Run detectors on each partition's series history as its minutes complete.

Runs the point-by-point detector, then the rate-shift detector, as the organization
evaluator does, but with flat seasonal shapes and without the series that aren't
aggregated yet (p95s and unique users). Detectors work in whole minutes, so this is where
narrower buckets are added up into them.
"""

from __future__ import annotations

import zlib
from collections import deque
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, get_args, get_origin

import msgspec
from pydantic import BaseModel, Field

from sentry.anomaly_detection.contracts import (
    Episode,
    EpisodeAction,
    Hour,
    Metric,
    Minute,
    SeriesKey,
    SeriesRow,
    Signal,
    hour_of,
)
from sentry.anomaly_detection.evaluation.baseline import Baseline
from sentry.anomaly_detection.evaluation.deviations import (
    DeviationTracker,
    DeviationTrackerState,
    SeriesState,
    WatchRule,
)
from sentry.anomaly_detection.evaluation.rate_shifts import (
    RateShiftSeriesState,
    RateShiftTracker,
    RateShiftTrackerConfig,
)
from sentry.anomaly_detection.evaluation.series import build
from sentry.anomaly_detection.streaming.aggregate import MINUTE_MS
from sentry.anomaly_detection.streaming.episodes import EpisodeEvent, EpisodeValues
from sentry.anomaly_detection.streaming.history import (
    ZERO_WHEN_IDLE,
    HistoryState,
    PartitionHistory,
    SeriesWindow,
)

# Every signal a detector watches or needs to judge one it watches.
_DETECTED_SIGNALS = frozenset(
    {
        Signal.REQUESTS,
        Signal.ERRORS,
        Signal.FAILED_REQUESTS,
        Signal.ENDPOINTS,
        Signal.OUTBOUND_HTTP,
    }
)
# What a service that serves requests always has, if only as zeros.
_SERVICE_TOTALS = (
    (Signal.REQUESTS, Metric.COUNT),
    (Signal.REQUESTS, Metric.COUNT_SAMPLE),
    (Signal.ERRORS, Metric.COUNT),
    (Signal.FAILED_REQUESTS, Metric.COUNT),
)

# Made up, and unrelated to any real organization.
_FAKE_ORGANIZATION_IDS = (90210417, 90233861, 90275092, 90318654, 90346170, 90389523, 90402738)


def fake_organization_id(project_id: int) -> int:
    """Stand in for looking up a project's organization: always the same one per project."""
    digest = zlib.crc32(str(project_id).encode("ascii"))
    return _FAKE_ORGANIZATION_IDS[digest % len(_FAKE_ORGANIZATION_IDS)]


def rate_shift_window_minutes(config: RateShiftTrackerConfig) -> int:
    return config.before_min + config.after_min


def minute_rows(windows: Sequence[SeriesWindow]) -> Iterator[SeriesRow[Minute]]:
    """Combine buckets into minutes. A minute with an unknown bucket is unknown.

    Counts add up, and failure rates average weighted by their slice's count, which has to
    be among the windows. Windows have to start on a minute.
    """
    by_key = {window.key: window for window in windows}
    for window in windows:
        is_count = window.key.metric in ZERO_WHEN_IDLE
        assert is_count or window.key.metric == Metric.FAILURE_RATE
        counts = by_key[window.key.slice.series(Metric.COUNT)].values if not is_count else []
        per_minute = MINUTE_MS // window.width_ms
        for index in range(0, len(window.values), per_minute):
            values = window.values[index : index + per_minute]
            minute = Minute(window.start + timedelta(minutes=index // per_minute))
            value = (
                _total(values) if is_count else _average(values, counts[index : index + per_minute])
            )
            yield SeriesRow(minute, window.key, value)


def _total(values: list[float | None]) -> float | None:
    known = [value for value in values if value is not None]
    return sum(known) if len(known) == len(values) else None


def _average(values: list[float | None], weights: list[float | None]) -> float | None:
    total = _total(weights)
    if not total:
        return None
    if len(values) == 1:
        return values[0]
    return sum(v * w for v, w in zip(values, weights) if v is not None and w) / total


@dataclass
class _Dump:
    """`Detectors` with its mappings as pairs, because JSON can't key by a series."""

    watched: list[tuple[SeriesKey, WatchRule, SeriesState]]
    ratio_priors: list[tuple[SeriesKey, Hour, float]]
    rate_shifts: list[tuple[SeriesKey, RateShiftSeriesState]]


def _to_builtin(value: Any) -> Any:
    if isinstance(value, Episode):
        return EpisodeValues.from_episode(value).dict()
    if isinstance(value, deque):
        return value.maxlen, list(value)
    raise NotImplementedError(f"Cannot dump {type(value).__name__}")


def _from_builtin(type_: Any, value: Any) -> Any:
    if type_ is Episode:
        return EpisodeValues.parse_obj(value).to_episode()
    if get_origin(type_) is deque:
        maxlen, items = value
        (item_type,) = get_args(type_)
        return deque((msgspec.convert(i, item_type, dec_hook=_from_builtin) for i in items), maxlen)
    raise NotImplementedError(f"Cannot restore {type_}")


@dataclass
class Detectors:
    """One partition's detector progress.

    The trackers' own state classes, which they update in place. The trackers themselves
    are rebuilt each minute around this and the history. Pydantic models can hold it, given
    a JSON encoder that calls `dump`.
    """

    deviations: DeviationTrackerState = field(default_factory=DeviationTrackerState)
    rate_shifts: dict[SeriesKey, RateShiftSeriesState] = field(default_factory=dict)

    def step(
        self, history: PartitionHistory, minute: Minute, config: RateShiftTrackerConfig
    ) -> list[EpisodeAction]:
        """Judge every series at `minute`, the last one in the history's windows.

        Episodes in the result are updated by later steps.
        """
        series = build(minute_rows(self._windows(history)))
        baseline = Baseline({})
        deviations = DeviationTracker(series, baseline, state=self.deviations)
        rate_shifts = RateShiftTracker(series, baseline, config, state=self.rate_shifts)

        actions = self._forget_idle(deviations, rate_shifts, minute)
        if minute.minute == 0:
            for project_id in {key.project_id for key in series}:
                deviations.prune_ratio_priors(hour_of(minute), project_id=project_id)
        actions.extend(deviations.step(minute))
        for key in self.rate_shifts:
            # A spike explains its own minutes, so they don't count towards a rate shift.
            if (state := self.deviations.series_states.get(key)) and state.active_episode:
                rate_shifts.note_spike(state.active_episode, minute)
        actions.extend(rate_shifts.step(minute))
        return actions

    def _windows(self, history: PartitionHistory) -> list[SeriesWindow]:
        # The history has no series for a total until something arrives for it. Include the
        # zeros, so that a service's first errors are judged against having had none. Keep
        # them for a service that has stopped serving until that episode ends.
        services = {
            (key.project_id, key.env)
            for key in history.keys()
            if key.signal == Signal.REQUESTS and not key.dim_value
        } | {
            (key.project_id, key.env)
            for key, state in self.deviations.series_states.items()
            if key.signal == Signal.REQUESTS and state.active_episode
        }
        return history.windows(
            lambda key: key.signal in _DETECTED_SIGNALS,
            also=[
                SeriesKey(project_id, env, signal, metric)
                for project_id, env in services
                for signal, metric in _SERVICE_TOTALS
            ],
        )

    @staticmethod
    def _forget_idle(
        deviations: DeviationTracker, rate_shifts: RateShiftTracker, minute: Minute
    ) -> list[EpisodeAction]:
        """Stop watching series with nothing left in the history.

        They can't be measured, so an episode still open on one would never end.
        """
        watched = deviations.state.watched_rules.keys() | rate_shifts.state.keys()
        idle = sorted(watched - deviations.series.keys())
        if not idle:
            return []
        expired: list[EpisodeAction] = [
            ("expire", episode)
            for key in idle
            for episode in (deviations.expire(key, minute), rate_shifts.expire(key, minute))
            if episode is not None
        ]
        deviations.forget(idle)
        rate_shifts.forget(idle)
        return expired

    def dump(self) -> Any:
        state = self.deviations
        # Only p95 quality checks exclude series, and nothing runs those here yet.
        assert not state.excluded_series
        return msgspec.to_builtins(
            _Dump(
                [
                    (key, rule, state.series_states[key])
                    for key, rule in state.watched_rules.items()
                ],
                [(key, hour, prior) for (key, hour), prior in state.hourly_ratio_priors.items()],
                list(self.rate_shifts.items()),
            ),
            enc_hook=_to_builtin,
        )

    @classmethod
    def load(cls, value: Any) -> Detectors:
        if isinstance(value, cls):
            return value
        dump = msgspec.convert(value, _Dump, dec_hook=_from_builtin)
        return cls(
            DeviationTrackerState(
                watched_rules={key: rule for key, rule, _ in dump.watched},
                series_states={key: state for key, _, state in dump.watched},
                hourly_ratio_priors={(key, hour): p for key, hour, p in dump.ratio_priors},
            ),
            dict(dump.rate_shifts),
        )

    @classmethod
    def __get_validators__(cls) -> Iterator[Callable[[Any], Detectors]]:
        yield cls.load


class DetectorState(BaseModel):
    """Everything the stage holds: each partition's history and its detectors' progress.

    `.json()` dumps it and `DetectorState.parse_raw` restores it. Unlike the history,
    detector progress can't always be rebuilt by replaying from the committed offset: an
    episode can stay open longer than the history that opened it.
    """

    history: HistoryState
    detectors: dict[int, Detectors] = Field(default_factory=dict)

    class Config:
        json_encoders = {Detectors: Detectors.dump}

    def assign(self, starting_offsets: Mapping[int, int]) -> None:
        self.history.assign(starting_offsets)
        self.detectors = {
            index: self.detectors.get(index) or Detectors() for index in sorted(starting_offsets)
        }

    def advance(self, index: int, config: RateShiftTrackerConfig) -> list[EpisodeEvent]:
        """Move a partition up to its watermark, checking each minute it completes."""
        history = self.history.partitions[index]
        events: list[EpisodeEvent] = []
        while history.complete():
            end_ms = history.complete_before_ms
            assert end_ms is not None
            if end_ms % MINUTE_MS:
                continue
            minute = Minute(datetime.fromtimestamp((end_ms - MINUTE_MS) / 1000, UTC))
            # Copies the episodes, before the next minute updates them.
            events.extend(
                EpisodeEvent.from_action(
                    fake_organization_id(episode.series_key.project_id), action, minute, episode
                )
                for action, episode in self.detectors[index].step(history, minute, config)
            )
        return events

    def checked_through_ms(self, index: int) -> int | None:
        """Every minute before this has been checked."""
        end_ms = self.history.partitions[index].complete_before_ms
        return end_ms - end_ms % MINUTE_MS if end_ms is not None else None
