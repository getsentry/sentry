"""Run detectors on each partition's series history as its minutes complete.

Runs the point-by-point detector, then the rate-shift detector, as the organization
evaluator does, but with flat seasonal shapes and without the series that aren't
aggregated yet (p95s and unique users). Detectors work in whole minutes, so this is where
narrower buckets are added up into them.
"""

from __future__ import annotations

import zlib
from collections import deque
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, get_args, get_origin

import msgspec
from pydantic import BaseModel, Field

from sentry.anomaly_detection.contracts import (
    Episode,
    EpisodeAction,
    Hour,
    Minute,
    SeriesKey,
    SeriesRow,
    SeriesSlice,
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
from sentry.anomaly_detection.evaluation.series import MinuteSeries, build, rate_parts
from sentry.anomaly_detection.streaming.aggregate import MINUTE_MS, slice_rows
from sentry.anomaly_detection.streaming.episodes import EpisodeEvent, EpisodeValues
from sentry.anomaly_detection.streaming.history import HistoryState, PartitionHistory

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
_SERVICE_TOTALS = (Signal.REQUESTS, Signal.ERRORS, Signal.FAILED_REQUESTS)

# Made up, and unrelated to any real organization.
_FAKE_ORGANIZATION_IDS = (90210417, 90233861, 90275092, 90318654, 90346170, 90389523, 90402738)


def fake_organization_id(project_id: int) -> int:
    """Stand in for looking up a project's organization: always the same one per project."""
    digest = zlib.crc32(str(project_id).encode("ascii"))
    return _FAKE_ORGANIZATION_IDS[digest % len(_FAKE_ORGANIZATION_IDS)]


def rate_shift_window_minutes(config: RateShiftTrackerConfig) -> int:
    return config.before_min + config.after_min


@dataclass
class LiveSeries:
    """The minute series detectors read, kept up to date with a partition's history.

    Building them from the whole history costs far more than judging them, so each minute
    only adds itself. They hold nothing the history doesn't, and are rebuilt from it
    whenever they aren't exactly one minute behind, such as after a restart.
    """

    series: dict[SeriesKey, MinuteSeries] = field(default_factory=dict)
    slices: set[SeriesSlice] = field(default_factory=set)
    # What the series were built up to, and from which bucket width.
    end_ms: int | None = None
    width_ms: int | None = None

    def advance(self, history: PartitionHistory, slices: set[SeriesSlice]) -> None:
        """Bring the series of `slices` up to the end of the history, and drop any others.

        The history has to end on a minute.
        """
        end_ms = history.complete_before_ms
        assert end_ms is not None
        if self.end_ms != end_ms - MINUTE_MS or self.width_ms != history.width_ms:
            self.series, self.slices = {}, set()
        self._drop(self.slices - slices)

        oldest_ms = end_ms - history.window_ms
        expired = _minute(oldest_ms - MINUTE_MS)
        for values in self.series.values():
            values.pop(expired, None)

        rows = [
            *_minute_rows(history, slices & self.slices, end_ms - MINUTE_MS, end_ms),
            *_minute_rows(history, slices - self.slices, oldest_ms, end_ms),
        ]
        for key, values in build(rows).items():
            self.series.setdefault(key, {}).update(values)
        self.slices, self.end_ms, self.width_ms = slices, end_ms, history.width_ms

    def _drop(self, slices: set[SeriesSlice]) -> None:
        if not slices:
            return
        for key in list(self.series):
            # A derived rate goes with the counts it's derived from.
            events_and_requests = (rate_parts(key) or ())[:2]
            if key.slice in slices or any(part.slice in slices for part in events_and_requests):
                del self.series[key]


def _minute(start_ms: int) -> Minute:
    return Minute(datetime.fromtimestamp(start_ms / 1000, UTC))


def _minute_rows(
    history: PartitionHistory, slices: set[SeriesSlice], start_ms: int, end_ms: int
) -> Iterator[SeriesRow[Minute]]:
    """The slices' values for each minute from `start_ms` to `end_ms`."""
    minutes = [(ms, _minute(ms)) for ms in range(start_ms, end_ms, MINUTE_MS)]
    for key in slices:
        for minute_ms, minute in minutes:
            totals = history.totals(key, minute_ms, minute_ms + MINUTE_MS)
            for _, series_key, value in slice_rows(minute, key, totals):
                yield SeriesRow(minute, series_key, value)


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
    # Not dumped, because it's rebuilt from the history.
    live: LiveSeries = field(default_factory=LiveSeries, compare=False, repr=False)

    def step(
        self, history: PartitionHistory, minute: Minute, config: RateShiftTrackerConfig
    ) -> list[EpisodeAction]:
        """Judge every series at `minute`, the last one in the history's windows.

        Episodes in the result are updated by later steps.
        """
        self.live.advance(history, self._slices(history))
        series = self.live.series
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

    def _slices(self, history: PartitionHistory) -> set[SeriesSlice]:
        if history.width_ms is None:
            return set()
        slices = {key for key in history.keys() if key.signal in _DETECTED_SIGNALS}
        # The history has no slice for a total until something arrives for it. Include the
        # zeros, so that a service's first errors are judged against having had none. Keep
        # them for a service that has stopped serving until that episode ends.
        services = {
            (key.project_id, key.env)
            for key in slices
            if key.signal == Signal.REQUESTS and not key.dim_value
        } | {
            (key.project_id, key.env)
            for key, state in self.deviations.series_states.items()
            if key.signal == Signal.REQUESTS and state.active_episode
        }
        return slices | {
            SeriesSlice(project_id, env, signal)
            for project_id, env in services
            for signal in _SERVICE_TOTALS
        }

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
            minute = _minute(end_ms - MINUTE_MS)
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
