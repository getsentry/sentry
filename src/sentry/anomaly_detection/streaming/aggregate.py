"""Aggregate observations into per-bucket series values.

Aggregation is the first stateful step: it buckets observations by event time per
series, and once a bucket is complete it emits the bucket's values as `SeriesRow`s,
the same rows the polling version collects from Snuba. The consumer sends them on as
one `ProjectBucket` per project and bucket.

A bucket is 1/N of a minute; one minute is the default. The width is configuration,
not an assumption: it's stored in the state and carried by every `ProjectBucket`, so
a stage that needs minutes can check what it receives.

All state is in `AggregatorState`, a pydantic model with one `PartitionState` per
input partition. Every project's observations arrive on one partition, so partitions
close buckets independently. Each partition's state records the next input offset it
hasn't applied, and applying skips anything below it. A dump taken at any point,
restored and fed from any offset at or before its `next_offset`, therefore continues
with nothing lost and nothing counted twice.

The consumer commits each partition's low-water offset: the earliest offset still
feeding an open bucket. Without a dump, replay from there rebuilds the open buckets.

A bucket closes once the watermark is `lateness` past its end. The watermark is the
slowest of extraction's input partitions, from their `Progress` messages, so a source
that's behind or stopped holds buckets open rather than leaving its data out of them.
Aggregation passes its own progress on the same way: after a partition's closed buckets
it sends a `Progress` saying everything before `closed_before` is out.

Not yet covered: unique users and p95 (they need mergeable sketches), new issues,
derived rates, and zeros for tracked series with no data in a bucket. The watermark
implies those zeros, so the stage that tracks series can fill them.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import BaseModel, Field, PrivateAttr, root_validator, validator

from sentry.anomaly_detection.contracts import Metric, SeriesKey, SeriesRow, SeriesSlice, Signal
from sentry.anomaly_detection.streaming.observation import (
    Kind,
    Observation,
    Progress,
    Source,
)

MINUTE_MS = 60_000
# Observations this far ahead of their message's Kafka timestamp are dropped. A skewed
# client clock would otherwise open a bucket that holds the low-water offset back until
# the watermark reaches it.
MAX_FUTURE_MS = 5 * MINUTE_MS

# Dev-only topic of closed buckets, keyed by project ID. It isn't registered in
# sentry-kafka-schemas.
SERIES_BUCKETS_TOPIC = "ad2-series-buckets"


def bucket_width_ms(buckets_per_minute: int) -> int:
    """The width of 1/N of a minute, which must be a whole number of milliseconds."""
    if buckets_per_minute < 1 or MINUTE_MS % buckets_per_minute:
        raise ValueError(f"A minute doesn't split into {buckets_per_minute} whole-ms buckets")
    return MINUTE_MS // buckets_per_minute


def bucket_of(ms: int, width_ms: int) -> datetime:
    """The start of the bucket holding epoch-ms `ms`, as a UTC datetime."""
    return datetime.fromtimestamp(ms // width_ms * width_ms / 1000, UTC)


def _check_bucket_start(value: datetime | None) -> datetime | None:
    if value is not None and value.utcoffset() != timedelta(0):
        raise ValueError(f"Expected a UTC bucket start, got {value!r}")
    return value


@dataclass(frozen=True)
class SignalSpec:
    """Which observations count toward a signal, how they're sliced, and what's emitted."""

    signal: Signal
    kind: Kind
    metrics: tuple[Metric, ...]
    match: Callable[[Observation], bool] = lambda o: True
    # The slice dimension; None for project/environment totals.
    dim: Callable[[Observation], str] | None = None


SIGNALS = (
    SignalSpec(Signal.ERRORS, Kind.ERROR, (Metric.COUNT,)),
    SignalSpec(
        Signal.ERRORS_BY_RELEASE,
        Kind.ERROR,
        (Metric.COUNT,),
        match=lambda o: bool(o.release),
        dim=lambda o: o.release or "",
    ),
    SignalSpec(Signal.REQUESTS, Kind.SEGMENT, (Metric.COUNT, Metric.COUNT_SAMPLE)),
    SignalSpec(
        Signal.FAILED_REQUESTS,
        Kind.SEGMENT,
        (Metric.COUNT, Metric.COUNT_SAMPLE),
        match=lambda o: o.http_status is not None and o.http_status >= 500,
    ),
    SignalSpec(
        Signal.ENDPOINTS,
        Kind.SEGMENT,
        (Metric.COUNT, Metric.COUNT_SAMPLE, Metric.FAILURE_RATE),
        match=lambda o: bool(o.dim),
        dim=lambda o: o.dim,
    ),
    SignalSpec(
        Signal.OUTBOUND_DB,
        Kind.DB_SPAN,
        (Metric.COUNT, Metric.COUNT_SAMPLE),
        match=lambda o: bool(o.dim),
        dim=lambda o: o.dim,
    ),
    SignalSpec(
        Signal.OUTBOUND_HTTP,
        Kind.HTTP_CLIENT_SPAN,
        (Metric.COUNT, Metric.COUNT_SAMPLE, Metric.FAILURE_RATE),
        match=lambda o: bool(o.dim),
        dim=lambda o: o.dim,
    ),
)
SIGNAL_METRICS = {spec.signal: spec.metrics for spec in SIGNALS}


class Partial(BaseModel):
    """One slice's running totals for one open bucket."""

    key: SeriesSlice
    # Sum of sample weights: EAP's extrapolated count().
    count: float = 0.0
    # Number of observations: count_sample().
    count_sample: int = 0
    # Sum of sample weights with a failed status, for the failure rate.
    failed: float = 0.0

    def add(self, observation: Observation) -> None:
        self.count += observation.weight
        self.count_sample += 1
        if observation.failed_status:
            self.failed += observation.weight

    def value(self, metric: Metric) -> float | None:
        match metric:
            case Metric.COUNT:
                return self.count
            case Metric.COUNT_SAMPLE:
                return float(self.count_sample)
            case Metric.FAILURE_RATE:
                # A weighted share; None without sampled spans, as from Snuba.
                return self.failed / self.count if self.count else None
        raise ValueError(f"{metric} isn't aggregated yet")


class OpenBucket(BaseModel):
    start: datetime
    # The earliest input offset that fed this bucket, so a replay from it rebuilds the bucket.
    first_offset: int
    # A list, because JSON can't key by a slice; `_by_key` indexes it.
    partials: list[Partial] = Field(default_factory=list)
    _by_key: dict[SeriesSlice, Partial] = PrivateAttr(default_factory=dict)

    _check_start = validator("start", allow_reuse=True)(_check_bucket_start)

    def __init__(self, **data: Any) -> None:
        super().__init__(**data)
        self._by_key = {partial.key: partial for partial in self.partials}

    def partial(self, key: SeriesSlice) -> Partial:
        partial = self._by_key.get(key)
        if partial is None:
            partial = self._by_key[key] = Partial(key=key)
            self.partials.append(partial)
        return partial


class PartitionState(BaseModel):
    """One input partition's aggregation."""

    width_ms: int = MINUTE_MS
    # Extraction's input topics. Every partition of each has to report progress.
    source_topics: list[str] = Field(default_factory=list)
    # The next input offset to apply. Anything below it has been applied already.
    next_offset: int = 0
    # How far each source has been consumed, in epoch ms, by `topic/partition`.
    through_ms: dict[str, int] = Field(default_factory=dict)
    # Partition count of each source topic, from its progress messages.
    source_partitions: dict[str, int] = Field(default_factory=dict)
    # Every bucket before this has been emitted. None until something is applied.
    closed_before: datetime | None = None
    # A list, because JSON can't key by a datetime; `_by_start` indexes it.
    open: list[OpenBucket] = Field(default_factory=list)
    # Observations dropped: for buckets already closed, or too far in the future.
    late: int = 0
    early: int = 0
    _by_start: dict[datetime, OpenBucket] = PrivateAttr(default_factory=dict)

    _check_closed_before = validator("closed_before", allow_reuse=True)(_check_bucket_start)

    def __init__(self, **data: Any) -> None:
        super().__init__(**data)
        self._by_start = {bucket.start: bucket for bucket in self.open}

    def apply_observations(
        self, offset: int, timestamp_ms: int, observations: Iterable[Observation]
    ) -> bool:
        """Apply one input message. Returns False if it was already applied."""
        if not self._take(offset):
            return False
        for observation in observations:
            if observation.timestamp_ms > timestamp_ms + MAX_FUTURE_MS:
                self.early += 1
                continue
            start = bucket_of(observation.timestamp_ms, self.width_ms)
            if self.closed_before is None:
                # Replay from the low-water offset begins with the first message of the
                # earliest open bucket, and every bucket before that had closed. Accepting
                # older ones would re-emit a closed bucket holding only its late events.
                self.closed_before = start
            if start < self.closed_before:
                self.late += 1
                continue
            bucket = self._open_bucket(start, offset)
            for spec in SIGNALS:
                if spec.kind is not observation.kind or not spec.match(observation):
                    continue
                dim = spec.dim(observation) if spec.dim is not None else ""
                key = SeriesSlice(observation.project_id, observation.env, spec.signal, dim)
                bucket.partial(key).add(observation)
        return True

    def apply_progress(self, offset: int, progress: Progress) -> bool:
        """Apply one input message. Returns False if it was already applied."""
        if not self._take(offset):
            return False
        topic = progress.source.topic
        key = f"{topic}/{progress.source.partition}"
        # A restarted extractor can report less than it did before, so never move back.
        self.through_ms[key] = max(self.through_ms.get(key, 0), progress.through_ms)
        self.source_partitions[topic] = progress.source_partitions
        return True

    def _take(self, offset: int) -> bool:
        if offset < self.next_offset:
            return False
        self.next_offset = offset + 1
        return True

    def watermark_ms(self) -> int | None:
        """The slowest source's progress; None until every source has reported."""
        through: list[int] = []
        for topic in self.source_topics:
            for partition in range(self.source_partitions.get(topic, 1)):
                source_ms = self.through_ms.get(f"{topic}/{partition}")
                if source_ms is None:
                    return None
                through.append(source_ms)
        return min(through, default=None)

    def _open_bucket(self, start: datetime, offset: int) -> OpenBucket:
        bucket = self._by_start.get(start)
        if bucket is None:
            bucket = self._by_start[start] = OpenBucket(start=start, first_offset=offset)
            self.open.append(bucket)
        return bucket

    def close(self, lateness: timedelta) -> list[SeriesRow[datetime]]:
        """Emit and drop every open bucket that ended `lateness` before the watermark."""
        watermark_ms = self.watermark_ms()
        if watermark_ms is None:
            return []
        lateness_ms = int(lateness.total_seconds() * 1000)
        before = bucket_of(watermark_ms - lateness_ms, self.width_ms)
        if self.closed_before is not None and before <= self.closed_before:
            return []
        closing = sorted((b for b in self.open if b.start < before), key=lambda b: b.start)
        rows: list[SeriesRow[datetime]] = []
        for bucket in closing:
            del self._by_start[bucket.start]
            for partial in sorted(bucket.partials, key=lambda p: p.key):
                for metric in SIGNAL_METRICS[partial.key.signal]:
                    key = partial.key.series(metric)
                    rows.append(SeriesRow(bucket.start, key, partial.value(metric)))
        self.open = [b for b in self.open if b.start >= before]
        self.closed_before = before
        return rows

    def low_water(self) -> int:
        """The offset to resume from so that a replay rebuilds every open bucket."""
        return min((b.first_offset for b in self.open), default=self.next_offset)


class AggregatorState(BaseModel):
    """Everything the aggregator holds, by input partition index.

    `.json()` dumps it and `AggregatorState.parse_raw` restores it.
    """

    width_ms: int = MINUTE_MS
    source_topics: list[str] = Field(default_factory=list)
    partitions: dict[int, PartitionState] = Field(default_factory=dict)

    @root_validator(skip_on_failure=True, allow_reuse=True)
    def _one_config(cls, values: dict[str, Any]) -> dict[str, Any]:
        width_ms = values["width_ms"]
        if width_ms < 1 or MINUTE_MS % width_ms:
            raise ValueError(f"{width_ms}ms isn't a whole fraction of a minute")
        for index, partition in values["partitions"].items():
            if partition.width_ms != width_ms or partition.source_topics != values["source_topics"]:
                raise ValueError(f"Partition {index} was aggregated under another config")
        return values

    def assign(self, starting_offsets: Mapping[int, int]) -> None:
        """Keep state for partitions still assigned, and start new ones at their offset."""
        self.partitions = {
            index: self.partitions.get(index)
            or PartitionState(
                width_ms=self.width_ms, source_topics=self.source_topics, next_offset=offset
            )
            for index, offset in sorted(starting_offsets.items())
        }


class ProjectBucket(BaseModel):
    """One project's values for one closed bucket: a value per series and metric.

    A project closes a bucket for all its series at once, so its values travel together.
    A replay can send a bucket again, so consumers should treat (project, start) as a key
    to overwrite, not to add to.
    """

    project_id: int
    start: datetime
    width_ms: int
    values: list[tuple[SeriesKey, float | None]]

    _check_start = validator("start", allow_reuse=True)(_check_bucket_start)

    def rows(self) -> list[SeriesRow[datetime]]:
        return [SeriesRow(self.start, key, value) for key, value in self.values]


def by_project_bucket(rows: Iterable[SeriesRow[datetime]], width_ms: int) -> list[ProjectBucket]:
    """Group closed rows into one message per project and bucket."""
    grouped: dict[tuple[int, datetime], list[tuple[SeriesKey, float | None]]] = {}
    for row in rows:
        grouped.setdefault((row.key.project_id, row.ts), []).append((row.key, row.value))
    return [
        ProjectBucket(project_id=project_id, start=start, width_ms=width_ms, values=values)
        for (project_id, start), values in grouped.items()
    ]


class SeriesMessage(BaseModel):
    """A message on `ad2-series-buckets`: a project's closed bucket, or progress."""

    bucket: ProjectBucket | None = None
    progress: Progress | None = None


def closed_progress(
    state: PartitionState, source: Source, source_partitions: int
) -> Progress | None:
    """Progress saying every bucket before `closed_before` is out, for the next stage."""
    if state.closed_before is None:
        return None
    through_ms = int(state.closed_before.timestamp() * 1000)
    return Progress(source=source, through_ms=through_ms, source_partitions=source_partitions)
