"""The update a data source hands to anomaly detection.

A source, such as a Snuba query, a Kafka consumer, a replay, or a Dataflow or Flink job, turns
what it reads into `Frame`s, so that nothing after it depends on which source made them.
"""

# No `from __future__ import annotations`: msgspec can't resolve `Frame`'s type parameter from a
# string annotation.
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from math import isfinite

from sentry.anomaly_detection.contracts import (
    Hour,
    Minute,
    SeriesKey,
    SeriesRow,
    as_hour,
    as_minute,
)

# The most a source sends per project: this many environments per signal, and this many slices
# per environment and signal, busiest first. Errors also cover the request environments, beyond
# this many. Retention is sized from these, and evicts series beyond them.
MAX_ENVIRONMENTS = 8
MAX_SLICES = 10


class Interval[T: datetime]:
    """How long a bucket lasts, and the type of its start.

    Not a dataclass, because msgspec would try to encode `as_bucket`. Store the name instead.
    """

    __slots__ = ("name", "step", "as_bucket")

    def __init__(self, name: str, step: timedelta, as_bucket: Callable[[datetime], T]) -> None:
        self.name = name
        self.step = step
        self.as_bucket = as_bucket  # Raises ValueError unless given the start of a bucket.

    def __repr__(self) -> str:
        return f"Interval({self.name!r})"


MINUTELY: Interval[Minute] = Interval("1m", timedelta(minutes=1), as_minute)
HOURLY: Interval[Hour] = Interval("1h", timedelta(hours=1), as_hour)


@dataclass(frozen=True, slots=True)
class Frame[T: datetime]:
    """Measurements from one source for one project in one closed bucket.

    - Closed: the source won't revise it. Open buckets and partial counts stay in the source. The
      Frame keeps the mapping it is given, so don't change it afterwards.
    - Self-contained: reading it takes no query and no knowledge of the source.
    - Maybe partial: a bucket can have several Frames, for example one per query. Each series is
      in only one of them, and all metrics of a slice are in the same one. Nothing checks this.

    In `measurements`, a number was measured, and 0 is real zero traffic. None is covered but
    unknown, such as a percentile of no spans. A key that is in none of the
    bucket's Frames was not measured. Detection judges only numbers: None and an absent key are
    both a gap, never a 0. An empty Frame says its source found nothing to measure, not that the
    bucket is complete.
    """

    interval: Interval[T]
    started_at: T  # When the bucket starts.
    project_id: int
    # One final, finite number per measured series. A distribution or a set of users is reduced to
    # its number in the source, which measures each interval itself: hourly p95s and distinct
    # users can't be computed from the minutes'. `evaluation.series.build` derives service rates.
    measurements: Mapping[SeriesKey, float | None]

    def __post_init__(self) -> None:
        self.interval.as_bucket(self.started_at)
        for key, value in self.measurements.items():
            if key.project_id != self.project_id:
                raise ValueError(f"A Frame for project {self.project_id} can't measure {key}")
            if value is not None and not isfinite(value):
                raise ValueError(f"{key} must be a finite number or None, got {value}")


def frames_from_rows[T: datetime](
    interval: Interval[T], project_id: int, buckets: Iterable[T], rows: Iterable[SeriesRow[T]]
) -> list[Frame[T]]:
    """One Frame for each of `buckets`, empty where no row has that bucket.

    Keeps the order of rows within a bucket: checkpoints store series in the order they arrive.
    """
    measurements: dict[T, dict[SeriesKey, float | None]] = {bucket: {} for bucket in buckets}
    for row in rows:
        measurements[row.ts][row.key] = row.value
    return [Frame(interval, bucket, project_id, values) for bucket, values in measurements.items()]
