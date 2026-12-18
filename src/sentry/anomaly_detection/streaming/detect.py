"""Run detectors on each partition's series history as its minutes complete.

Only the rate-shift detector so far, with flat seasonal shapes. Detectors work in whole
minutes, so this is where narrower buckets are added up into them.
"""

from __future__ import annotations

import zlib
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime, timedelta

from pydantic import BaseModel, Field

from sentry.anomaly_detection.contracts import Minute, SeriesKey, SeriesRow, Signal
from sentry.anomaly_detection.evaluation.baseline import Baseline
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

# The counts that error and failed-request rates are derived from.
_RATE_INPUTS = frozenset({Signal.REQUESTS, Signal.ERRORS, Signal.FAILED_REQUESTS})


# Made up, and unrelated to any real organization.
_FAKE_ORGANIZATION_IDS = (90210417, 90233861, 90275092, 90318654, 90346170, 90389523, 90402738)


def fake_organization_id(project_id: int) -> int:
    """Stand in for looking up a project's organization: always the same one per project."""
    digest = zlib.crc32(str(project_id).encode("ascii"))
    return _FAKE_ORGANIZATION_IDS[digest % len(_FAKE_ORGANIZATION_IDS)]


def rate_shift_window_minutes(config: RateShiftTrackerConfig) -> int:
    return config.before_min + config.after_min


def minute_rows(window: SeriesWindow) -> Iterator[SeriesRow[Minute]]:
    """Add up a count's buckets into minutes. A minute with an unknown bucket is unknown.

    The window has to start on a minute.
    """
    assert window.key.metric in ZERO_WHEN_IDLE
    per_minute = MINUTE_MS // window.width_ms
    for index in range(0, len(window.values), per_minute):
        known = [v for v in window.values[index : index + per_minute] if v is not None]
        minute = Minute(window.start + timedelta(minutes=index // per_minute))
        yield SeriesRow(minute, window.key, sum(known) if len(known) == per_minute else None)


class RateShiftSeries(BaseModel):
    """The tracker's progress on one rate.

    Leaves out the minutes covered by spikes, since nothing detects spikes here yet.
    """

    key: SeriesKey
    hits: int
    open: EpisodeValues | None
    level_before: float
    hold_until: datetime | None

    @classmethod
    def from_state(cls, key: SeriesKey, state: RateShiftSeriesState) -> RateShiftSeries:
        return cls(
            key=key,
            hits=state.hits,
            open=EpisodeValues.from_episode(state.open) if state.open else None,
            level_before=state.level_before,
            hold_until=state.hold_until,
        )

    def to_state(self) -> RateShiftSeriesState:
        return RateShiftSeriesState(
            hits=self.hits,
            open=self.open.to_episode() if self.open else None,
            level_before=self.level_before,
            hold_until=Minute(self.hold_until) if self.hold_until else None,
        )


class RateShifts(BaseModel):
    """Rate-shift detection for one partition.

    The tracker is rebuilt for each check from this and the history, so there's no other
    state to keep in step with them.
    """

    # Rates with an open episode, a cooldown, or checks counting towards one. The rest
    # are in the tracker's initial state.
    active: list[RateShiftSeries] = Field(default_factory=list)

    def step(
        self, history: PartitionHistory, minute: Minute, config: RateShiftTrackerConfig
    ) -> list[EpisodeEvent]:
        """Check every rate at `minute`, the last one in the history's windows."""
        if minute.minute % config.every:
            return []  # The tracker would skip it too, but only after building its input.
        windows = history.windows(
            lambda key: key.signal in _RATE_INPUTS
            and not key.dim_value
            and key.metric in ZERO_WHEN_IDLE
        )
        tracker = RateShiftTracker(
            build(row for window in windows for row in minute_rows(window)),
            Baseline({}),
            config,
            state={series.key: series.to_state() for series in self.active},
        )
        events = [
            EpisodeEvent.from_action(
                fake_organization_id(episode.series_key.project_id), action, minute, episode
            )
            for action, episode in tracker.step(minute)
        ]
        self.active = [
            RateShiftSeries.from_state(key, state)
            for key, state in sorted(tracker.state.items())
            if state.open or state.hits or (state.hold_until and state.hold_until > minute)
        ]
        return events


class DetectorState(BaseModel):
    """Everything the stage holds: each partition's history and its detectors' progress.

    `.json()` dumps it and `DetectorState.parse_raw` restores it. Unlike the history,
    detector progress can't always be rebuilt by replaying from the committed offset: an
    episode can stay open longer than the history that opened it.
    """

    history: HistoryState
    rate_shifts: dict[int, RateShifts] = Field(default_factory=dict)

    def assign(self, starting_offsets: Mapping[int, int]) -> None:
        self.history.assign(starting_offsets)
        self.rate_shifts = {
            index: self.rate_shifts.get(index) or RateShifts() for index in sorted(starting_offsets)
        }

    def advance(self, index: int, config: RateShiftTrackerConfig) -> list[EpisodeEvent]:
        """Move a partition up to its watermark, checking each minute it completes."""
        history = self.history.partitions[index]
        events: list[EpisodeEvent] = []
        while history.complete():
            end_ms = history.complete_before_ms
            assert end_ms is not None
            if end_ms % MINUTE_MS == 0:
                minute = Minute(datetime.fromtimestamp((end_ms - MINUTE_MS) / 1000, UTC))
                events.extend(self.rate_shifts[index].step(history, minute, config))
        return events

    def checked_through_ms(self, index: int) -> int | None:
        """Every minute before this has been checked."""
        end_ms = self.history.partitions[index].complete_before_ms
        return end_ms - end_ms % MINUTE_MS if end_ms is not None else None
