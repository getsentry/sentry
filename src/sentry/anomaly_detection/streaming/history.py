"""Keep each slice's recent totals, merged from the aggregator's closed buckets.

Series analysis runs on these (see `detect`). The history is a trailing window of every
slice at whatever bucket width the aggregator sends. Several of the aggregator's
partitions can each send part of a bucket. The parts wait until the watermark says every
source is past the bucket, then are added up and join the window.

Only totals that arrived are stored. The aggregator sends every slice that had data, so
within the time this stage has been watching, a complete bucket with no totals had no
traffic. Earlier buckets with none are unknown.

Like the aggregator's, the state dumps and restores with nothing lost or repeated. The
consumer commits the offset that fed the oldest bucket still in the window, so without a
dump a restart gets every total back by replaying from Kafka. Buckets that were known to
be empty from before the first progress it replays come back as unknown.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from typing import Any

from pydantic import BaseModel, Field, PrivateAttr, root_validator

from sentry.anomaly_detection.contracts import SeriesSlice
from sentry.anomaly_detection.streaming.aggregate import ProjectPartial, Totals
from sentry.anomaly_detection.streaming.observation import Progress
from sentry.anomaly_detection.streaming.watermark import Sources

logger = logging.getLogger(__name__)


class SlicePoints(BaseModel):
    key: SeriesSlice
    # Merged totals, by bucket start in epoch ms.
    points: dict[int, Totals] = Field(default_factory=dict)


class PartitionHistory(BaseModel):
    """The slices of one input partition's projects."""

    window_ms: int
    sources: Sources
    # The next input offset to apply. Anything below it has been applied already.
    next_offset: int = 0
    # Learned from the partials; None until the first.
    width_ms: int | None = None
    # A complete bucket from here on with no totals had no traffic. None until every source
    # has reported, since a source's buckets before its first progress may have been missed.
    known_from_ms: int | None = None
    # Every bucket before this is complete.
    complete_before_ms: int | None = None
    # The earliest input offset that fed each bucket, by start in epoch ms.
    first_offsets: dict[int, int] = Field(default_factory=dict)
    # Parts of buckets that aren't complete, by start in epoch ms, then by
    # `topic/partition/project`, so that a part sent again replaces the first.
    pending: dict[int, dict[str, ProjectPartial]] = Field(default_factory=dict)
    # A list, because JSON can't key by a slice; `_by_key` indexes it.
    slices: list[SlicePoints] = Field(default_factory=list)
    _by_key: dict[SeriesSlice, SlicePoints] = PrivateAttr(default_factory=dict)

    def __init__(self, **data: Any) -> None:
        super().__init__(**data)
        self._by_key = {points.key: points for points in self.slices}

    def apply_partial(self, offset: int, partial: ProjectPartial) -> bool:
        """Apply one input message. Returns False if it was already applied."""
        if not self._take(offset):
            return False
        start_ms = int(partial.start.timestamp() * 1000)
        if self.width_ms != partial.width_ms:
            if self.width_ms is not None:
                self._restart(start_ms + partial.width_ms, partial.width_ms)
            self.width_ms = partial.width_ms
        if self.complete_before_ms is not None and start_ms < self.complete_before_ms:
            # Its source had already passed this bucket, so it's one sent again after a
            # restart, and the first is merged in.
            return True
        self.first_offsets.setdefault(start_ms, offset)
        source = partial.source
        key = f"{source.topic}/{source.partition}/{partial.project_id}"
        self.pending.setdefault(start_ms, {})[key] = partial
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
        """Drop the history: totals at different bucket widths can't share a window."""
        logger.warning(
            "ad2.history.width_changed",
            extra={"from_width_ms": self.width_ms, "to_width_ms": width_ms},
        )
        self.slices = []
        self._by_key = {}
        self.pending = {}
        self.first_offsets = {}
        self.known_from_ms = known_from_ms

    def complete(self) -> bool:
        """Move the window up one bucket towards the watermark. Returns whether it moved.

        One progress message can complete many buckets, so call this until it returns
        False to see the window at each of them. The first move goes straight to the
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
        self._merge(self.complete_before_ms)
        self._trim(self.complete_before_ms - self.window_ms)
        return True

    def _merge(self, before_ms: int) -> None:
        for start_ms in sorted(s for s in self.pending if s < before_ms):
            # In a fixed order, so that float sums don't depend on arrival order.
            for _, partial in sorted(self.pending.pop(start_ms).items()):
                for key, totals in partial.slices:
                    points = self._by_key.get(key)
                    if points is None:
                        points = self._by_key[key] = SlicePoints(key=key)
                        self.slices.append(points)
                    merged = points.points.get(start_ms, Totals()).merge(totals)
                    points.points[start_ms] = merged

    def _trim(self, oldest_ms: int) -> None:
        self.first_offsets = {s: o for s, o in self.first_offsets.items() if s >= oldest_ms}
        for points in self.slices:
            # Buckets are merged oldest first, so the ones to drop are at the front.
            while points.points and (start_ms := next(iter(points.points))) < oldest_ms:
                del points.points[start_ms]
        # A slice idle for a whole window is all zeros, which is what it'd read as if it
        # came back, so there's nothing to keep.
        self.slices = [points for points in self.slices if points.points]
        self._by_key = {points.key: points for points in self.slices}

    def keys(self) -> Iterable[SeriesSlice]:
        """Every slice with any totals in the window."""
        return self._by_key.keys()

    def totals(self, key: SeriesSlice, start_ms: int, end_ms: int) -> Totals | None:
        """A slice's totals over some complete buckets, or None if any of them is unknown."""
        assert self.width_ms is not None
        points = self._by_key[key].points if key in self._by_key else {}
        merged = Totals()
        for bucket_ms in range(start_ms, end_ms, self.width_ms):
            totals = points.get(bucket_ms)
            if totals is not None:
                merged = merged.merge(totals)
            elif self.known_from_ms is None or bucket_ms < self.known_from_ms:
                return None
        return merged

    def low_water(self) -> int:
        """The offset to resume from so that a replay rebuilds the window."""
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
