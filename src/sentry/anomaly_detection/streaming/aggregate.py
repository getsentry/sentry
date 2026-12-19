"""Aggregate observations into per-bucket partial totals.

Aggregation is the first stateful step: it buckets observations by event time per
slice, and once a bucket is complete it emits each slice's `Totals`. The consumer sends
them on as one `ProjectPartial` per project and bucket.

They're partials because the next stage has to merge them: it adds up what each source
partition sent for a bucket, and only then works out values such as failure rates. A
project's observations all arrive on one partition for now, so there's one partial to
merge, but nothing downstream relies on that. Spreading a busy project over several
partitions would only change how observations are routed.

A bucket is 1/N of a minute; one minute is the default. The width is configuration,
not an assumption: it's stored in the state and carried by every `ProjectPartial`, so
a stage that needs minutes can check what it receives.

All state is in `AggregatorState`, a pydantic model with one `PartitionState` per
input partition, and partitions close buckets independently. Each partition's state records the next input offset it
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

from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, NamedTuple

from pydantic import BaseModel, Field, PrivateAttr, root_validator, validator

from sentry.anomaly_detection.contracts import Metric, SeriesRow, SeriesSlice, Signal
from sentry.anomaly_detection.streaming.observation import (
    Kind,
    Observation,
    Progress,
    Source,
)
from sentry.anomaly_detection.streaming.watermark import Sources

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


class Totals(NamedTuple):
    """What's summed for one slice of a bucket. Parts of a bucket merge by adding up.

    Anything added here has to merge too, so p95s and unique users need sketches.
    """

    # Sum of sample weights: EAP's extrapolated count().
    weight: float = 0.0
    # Number of observations: count_sample().
    samples: int = 0
    # Sum of sample weights with a failed status, for the failure rate.
    failed_weight: float = 0.0

    def merge(self, other: Totals) -> Totals:
        return Totals(
            self.weight + other.weight,
            self.samples + other.samples,
            self.failed_weight + other.failed_weight,
        )

    def value(self, metric: Metric) -> float | None:
        match metric:
            case Metric.COUNT:
                return self.weight
            case Metric.COUNT_SAMPLE:
                return float(self.samples)
            case Metric.FAILURE_RATE:
                # A weighted share; None without sampled spans, as from Snuba.
                return self.failed_weight / self.weight if self.weight else None
        raise ValueError(f"{metric} isn't aggregated yet")


class Partial(BaseModel):
    """One slice's running totals for one open bucket."""

    key: SeriesSlice
    totals: Totals = Totals()

    def add(self, observation: Observation) -> None:
        weight = observation.weight
        self.totals = self.totals.merge(
            Totals(weight, 1, weight if observation.failed_status else 0.0)
        )


class ClosedSlice(NamedTuple):
    start: datetime
    key: SeriesSlice
    totals: Totals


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
    # Extraction's input partitions, whose progress is what closes buckets.
    sources: Sources
    # The next input offset to apply. Anything below it has been applied already.
    next_offset: int = 0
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
        self.sources.apply(progress)
        return True

    def _take(self, offset: int) -> bool:
        if offset < self.next_offset:
            return False
        self.next_offset = offset + 1
        return True

    def _open_bucket(self, start: datetime, offset: int) -> OpenBucket:
        bucket = self._by_start.get(start)
        if bucket is None:
            bucket = self._by_start[start] = OpenBucket(start=start, first_offset=offset)
            self.open.append(bucket)
        return bucket

    def close(self, lateness: timedelta) -> list[ClosedSlice]:
        """Emit and drop every open bucket that ended `lateness` before the watermark."""
        watermark_ms = self.sources.watermark_ms()
        if watermark_ms is None:
            return []
        lateness_ms = int(lateness.total_seconds() * 1000)
        before = bucket_of(watermark_ms - lateness_ms, self.width_ms)
        if self.closed_before is not None and before <= self.closed_before:
            return []
        closing = sorted((b for b in self.open if b.start < before), key=lambda b: b.start)
        closed: list[ClosedSlice] = []
        for bucket in closing:
            del self._by_start[bucket.start]
            for partial in sorted(bucket.partials, key=lambda p: p.key):
                closed.append(ClosedSlice(bucket.start, partial.key, partial.totals))
        self.open = [b for b in self.open if b.start >= before]
        self.closed_before = before
        return closed

    def low_water(self) -> int:
        """The offset to resume from so that a replay rebuilds every open bucket."""
        return min((b.first_offset for b in self.open), default=self.next_offset)


class AggregatorState(BaseModel):
    """Everything the aggregator holds, by input partition index.

    `.json()` dumps it and `AggregatorState.parse_raw` restores it.
    """

    width_ms: int = MINUTE_MS
    source_topics: list[str]
    partitions: dict[int, PartitionState] = Field(default_factory=dict)

    @root_validator(skip_on_failure=True, allow_reuse=True)
    def _one_config(cls, values: dict[str, Any]) -> dict[str, Any]:
        width_ms = values["width_ms"]
        if width_ms < 1 or MINUTE_MS % width_ms:
            raise ValueError(f"{width_ms}ms isn't a whole fraction of a minute")
        for index, partition in values["partitions"].items():
            if (partition.width_ms, partition.sources.topics) != (
                width_ms,
                values["source_topics"],
            ):
                raise ValueError(f"Partition {index} was aggregated under another config")
        return values

    def assign(self, starting_offsets: Mapping[int, int]) -> None:
        """Keep state for partitions still assigned, and start new ones at their offset."""
        self.partitions = {
            index: self.partitions.get(index)
            or PartitionState(
                width_ms=self.width_ms,
                sources=Sources(topics=self.source_topics),
                next_offset=offset,
            )
            for index, offset in sorted(starting_offsets.items())
        }


def slice_rows(
    start: datetime, key: SeriesSlice, totals: Totals | None
) -> Iterator[SeriesRow[datetime]]:
    """A slice's value for each of its metrics. None is an unknown bucket."""
    for metric in SIGNAL_METRICS[key.signal]:
        yield SeriesRow(start, key.series(metric), totals.value(metric) if totals else None)


class ProjectPartial(BaseModel):
    """What one source partition saw of one project in one closed bucket.

    A project closes a bucket for all its slices at once, so they travel together. A
    replay can send one again, so a partial replaces an earlier one with the same source,
    project and start. Partials from different sources add up.
    """

    # The aggregator's input partition.
    source: Source
    project_id: int
    start: datetime
    width_ms: int
    slices: list[tuple[SeriesSlice, Totals]]

    _check_start = validator("start", allow_reuse=True)(_check_bucket_start)

    def rows(self) -> list[SeriesRow[datetime]]:
        """The values this partial alone would give."""
        return [row for key, totals in self.slices for row in slice_rows(self.start, key, totals)]


def project_partials(
    closed: Iterable[ClosedSlice], source: Source, width_ms: int
) -> list[ProjectPartial]:
    """Group closed slices into one message per project and bucket."""
    grouped: dict[tuple[int, datetime], list[tuple[SeriesSlice, Totals]]] = {}
    for start, key, totals in closed:
        grouped.setdefault((key.project_id, start), []).append((key, totals))
    return [
        ProjectPartial(
            source=source, project_id=project_id, start=start, width_ms=width_ms, slices=slices
        )
        for (project_id, start), slices in grouped.items()
    ]


class SeriesMessage(BaseModel):
    """A message on `ad2-series-buckets`: part of a project's bucket, or progress."""

    partial: ProjectPartial | None = None
    progress: Progress | None = None


def closed_progress(
    state: PartitionState, source: Source, source_partitions: int
) -> Progress | None:
    """Progress saying every bucket before `closed_before` is out, for the next stage."""
    if state.closed_before is None:
        return None
    through_ms = int(state.closed_before.timestamp() * 1000)
    return Progress(source=source, through_ms=through_ms, source_partitions=source_partitions)
