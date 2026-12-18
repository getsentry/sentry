"""Keep each series' recent values, built from the aggregator's closed buckets.

Series analysis runs on these (see `detect`). The history is a trailing
window of every series at whatever bucket width the aggregator sends, and a bucket joins
the window once the watermark says every source is past it.

Only values that arrived are stored. The aggregator sends every slice that had data, so
within the time this stage has been watching, a complete bucket with no value had no
traffic: counts read as 0 and rates as None. Earlier buckets with no value read as None,
because nothing is known about them.

Like the aggregator's, the state dumps and restores with nothing lost or repeated. The
consumer commits the offset that fed the oldest bucket still in a window, so without a
dump a restart gets every value back by replaying from Kafka. Zeros from before the first
progress it replays come back as None.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, datetime
from typing import Any, NamedTuple

from pydantic import BaseModel, Field, PrivateAttr, root_validator

from sentry.anomaly_detection.contracts import Metric, SeriesKey
from sentry.anomaly_detection.streaming.aggregate import ProjectBucket
from sentry.anomaly_detection.streaming.observation import Progress
from sentry.anomaly_detection.streaming.watermark import Sources

logger = logging.getLogger(__name__)

# Metrics that are 0 rather than missing in a bucket with no traffic.
ZERO_WHEN_IDLE = frozenset({Metric.COUNT, Metric.COUNT_SAMPLE})


class SeriesWindow(NamedTuple):
    """One series' trailing window: a value per bucket, oldest first."""

    key: SeriesKey
    start: datetime
    width_ms: int
    values: list[float | None]


class SeriesPoints(BaseModel):
    key: SeriesKey
    # Values that arrived, by bucket start in epoch ms.
    points: dict[int, float | None] = Field(default_factory=dict)


class PartitionHistory(BaseModel):
    """The series of one input partition's projects."""

    window_ms: int
    sources: Sources
    # The next input offset to apply. Anything below it has been applied already.
    next_offset: int = 0
    # Learned from the buckets; None until the first.
    width_ms: int | None = None
    # A complete bucket from here on with no value had no traffic. None until every source
    # has reported, since a source's buckets before its first progress may have been missed.
    known_from_ms: int | None = None
    # Every bucket before this is complete.
    complete_before_ms: int | None = None
    # The earliest input offset that fed each bucket, by start in epoch ms.
    first_offsets: dict[int, int] = Field(default_factory=dict)
    # A list, because JSON can't key by a series; `_by_key` indexes it.
    series: list[SeriesPoints] = Field(default_factory=list)
    _by_key: dict[SeriesKey, SeriesPoints] = PrivateAttr(default_factory=dict)

    def __init__(self, **data: Any) -> None:
        super().__init__(**data)
        self._by_key = {series.key: series for series in self.series}

    def apply_bucket(self, offset: int, bucket: ProjectBucket) -> bool:
        """Apply one input message. Returns False if it was already applied."""
        if not self._take(offset):
            return False
        start_ms = int(bucket.start.timestamp() * 1000)
        if self.width_ms != bucket.width_ms:
            if self.width_ms is not None:
                self._restart(start_ms + bucket.width_ms, bucket.width_ms)
            self.width_ms = bucket.width_ms
        self.first_offsets.setdefault(start_ms, offset)
        for key, value in bucket.values:
            series = self._by_key.get(key)
            if series is None:
                series = self._by_key[key] = SeriesPoints(key=key)
                self.series.append(series)
            # Overwrites, because the aggregator can send a bucket again after a restart.
            series.points[start_ms] = value
        return True

    def apply_progress(self, offset: int, progress: Progress) -> bool:
        """Apply one input message. Returns False if it was already applied."""
        if not self._take(offset):
            return False
        self.sources.apply(progress)
        return True

    def _take(self, offset: int) -> bool:
        if offset < self.next_offset:
            return False
        self.next_offset = offset + 1
        return True

    def _restart(self, known_from_ms: int, width_ms: int) -> None:
        """Drop the history: values at different bucket widths can't share a window."""
        logger.warning(
            "ad2.history.width_changed",
            extra={"from_width_ms": self.width_ms, "to_width_ms": width_ms},
        )
        self.series = []
        self._by_key = {}
        self.first_offsets = {}
        self.known_from_ms = known_from_ms

    def complete(self) -> bool:
        """Move the windows up one bucket towards the watermark. Returns whether they moved.

        One progress message can complete many buckets, so call this until it returns
        False to see the windows at each of them. The first move goes straight to the
        watermark, since nothing before it is known to be complete.
        """
        watermark_ms = self.sources.watermark_ms()
        if watermark_ms is None:
            return False
        if self.known_from_ms is None:
            self.known_from_ms = self.sources.furthest_ms()
        if self.complete_before_ms is not None and watermark_ms <= self.complete_before_ms:
            return False
        if self.complete_before_ms is None or self.width_ms is None:
            self.complete_before_ms = watermark_ms
        else:
            next_ms = (self.complete_before_ms // self.width_ms + 1) * self.width_ms
            self.complete_before_ms = min(next_ms, watermark_ms)
        self._trim(self.complete_before_ms - self.window_ms)
        return True

    def _trim(self, oldest_ms: int) -> None:
        self.first_offsets = {s: o for s, o in self.first_offsets.items() if s >= oldest_ms}
        for series in self.series:
            for start_ms in [s for s in series.points if s < oldest_ms]:
                del series.points[start_ms]
        # A series idle for a whole window is all zeros, which is what it'd read as if it
        # came back, so there's nothing to keep.
        self.series = [series for series in self.series if series.points]
        self._by_key = {series.key: series for series in self.series}

    def keys(self) -> Iterable[SeriesKey]:
        return self._by_key.keys()

    def windows(
        self, wanted: Callable[[SeriesKey], bool] | None = None, also: Iterable[SeriesKey] = ()
    ) -> list[SeriesWindow]:
        """Each series' window, ending at the last complete bucket.

        `also` names series to include even if nothing arrived for them in the window.
        """
        if self.width_ms is None or self.complete_before_ms is None:
            return []
        starts = range(
            self.complete_before_ms - self.window_ms, self.complete_before_ms, self.width_ms
        )
        first = datetime.fromtimestamp(starts.start / 1000, UTC)
        included = {
            key: series for key, series in self._by_key.items() if wanted is None or wanted(key)
        }
        for key in also:
            included.setdefault(key, self._by_key.get(key) or SeriesPoints(key=key))
        return [
            SeriesWindow(
                series.key, first, self.width_ms, [self._value(series, start) for start in starts]
            )
            for _, series in sorted(included.items())
        ]

    def _value(self, series: SeriesPoints, start_ms: int) -> float | None:
        if start_ms in series.points:
            return series.points[start_ms]
        if self.known_from_ms is None or start_ms < self.known_from_ms:
            return None
        return 0.0 if series.key.metric in ZERO_WHEN_IDLE else None

    def low_water(self) -> int:
        """The offset to resume from so that a replay rebuilds every window."""
        return min(self.first_offsets.values(), default=self.next_offset)


class HistoryState(BaseModel):
    """Everything the stage holds, by input partition index.

    `.json()` dumps it and `HistoryState.parse_raw` restores it.
    """

    window_ms: int
    source_topics: list[str]
    partitions: dict[int, PartitionHistory] = Field(default_factory=dict)

    @root_validator(skip_on_failure=True, allow_reuse=True)
    def _one_config(cls, values: dict[str, Any]) -> dict[str, Any]:
        config = (values["window_ms"], values["source_topics"])
        for index, partition in values["partitions"].items():
            if (partition.window_ms, partition.sources.topics) != config:
                raise ValueError(f"Partition {index} was built under another config")
        return values

    def assign(self, starting_offsets: Mapping[int, int]) -> None:
        """Keep state for partitions still assigned, and start new ones at their offset."""
        self.partitions = {
            index: self.partitions.get(index)
            or PartitionHistory(
                window_ms=self.window_ms,
                sources=Sources(topics=self.source_topics),
                next_offset=offset,
            )
            for index, offset in sorted(starting_offsets.items())
        }
