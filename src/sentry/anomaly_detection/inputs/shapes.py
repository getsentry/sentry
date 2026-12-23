"""Each organization's hour-of-day shapes, built once a day and kept in Redis.

Detection scales every series by the typical value of the same hour over the last two
weeks. Those shapes only change once a day, so a daily build computes them from hourly
history and stores one value per organization and day (`shape:v1:<date>`, see the key
space in sentry.anomaly_detection.state). Minute runs only read it. The build also keeps
each project's part (`shape-part:v1:<date>:<project_id>`), so it can resume.

A day's value covers that day and the day before, so a run that warms up or catches up
across midnight reads one value. For each series with positive history it holds:

- a scale: the median of the series' positive hourly values over the SHAPE_DAYS before
  the day.
- one byte per covered hour: round(16 * log2(shape / scale)) + 128. That spans 1/256x to
  256x the scale in 4.4% steps, inside detection's 10% sigma floor. 0 means the hour has
  no shape: fewer than three earlier values, or a rate whose median is zero. A count's
  zero median is a quiet hour, stored at the smallest factor, 1.

It also holds each service's median hourly distinct error users over the USER_DAYS
before each covered day, which scales new failure thresholds.
"""

from __future__ import annotations

import math
import zlib
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from statistics import median
from typing import TYPE_CHECKING, NamedTuple

import msgspec
from sentry_sdk import traces

from sentry.anomaly_detection.contracts import (
    Hour,
    Metric,
    SeriesKey,
    Service,
    ShapeMultiplier,
    Signal,
    as_hour,
)
from sentry.anomaly_detection.evaluation.series import HourSeries, build, is_rate
from sentry.anomaly_detection.frame import HOURLY
from sentry.anomaly_detection.inputs.measurements import collect
from sentry.anomaly_detection.inputs.query import project_map
from sentry.anomaly_detection.state import client, org_key
from sentry.locks import locks
from sentry.utils import metrics
from sentry.utils.locking import UnableToAcquireLock

if TYPE_CHECKING:
    from sentry.models.organization import Organization
    from sentry.models.project import Project

HOUR = timedelta(hours=1)
DAY = timedelta(days=1)
SHAPE_DAYS = 14  # Same-hour history behind a shape.
USER_DAYS = 15  # Hourly history behind a day's new failure thresholds.
# Hourly history a build collects: the day before needs its own full history.
LOOKBACK = DAY + timedelta(days=max(SHAPE_DAYS, USER_DAYS))
SHAPE_TTL = timedelta(days=2)
# Collecting every project's history can take minutes. A build that misses its deadline
# keeps the projects it finished, and the next attempt resumes after them.
BUILD_DEADLINE = timedelta(minutes=15)
# A project's part only serves builds of its day, which are requested during that day.
_PART_TTL = DAY
_COVERED_HOURS = 48
_MIN_VALUES = 3
_STEPS_PER_DOUBLING = 16
_CENTER = 128
_NO_SHAPE = 0
_UNSHAPED = bytes([_NO_SHAPE])
_MIN_FACTOR = 1
_MAX_FACTOR = 255


def day_of(t: datetime) -> Hour:
    """Midnight UTC of the day containing t."""
    return as_hour(t.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0))


class SeriesShape(NamedTuple):
    """One series' hourly shapes over two days. A tuple, so checkpoints store it compactly."""

    first_hour: Hour  # Midnight UTC of the day before the build's day.
    scale: float
    factors: bytes  # One per hour from first_hour; see the module docstring.

    def at(self, hour: Hour) -> float | None:
        """The usual value of the hour starting at `hour`, in the series' units, or None
        without one. Detection uses `carried`, which is relative to the scale."""
        index, offset = divmod(hour - self.first_hour, HOUR)
        if offset or not 0 <= index < len(self.factors):
            return None
        factor = self.factors[index]
        if factor == _NO_SHAPE:
            return None
        return self.scale * _relative(factor)

    def carried(self, t: datetime) -> ShapeMultiplier | None:
        """The multiplier of t's hour, or a neighbour's when it has none.

        An hour without a shape takes the nearest earlier covered hour's, so a level keeps
        its recent units; before the first shaped hour it takes that hour's. None if no
        covered hour has a shape.
        """
        index = (t - self.first_hour) // HOUR
        if earlier := self.factors[: max(index + 1, 0)].rstrip(_UNSHAPED):
            return _relative(earlier[-1])
        if later := self.factors.lstrip(_UNSHAPED):
            return _relative(later[0])
        return None


def _relative(factor: int) -> ShapeMultiplier:
    return ShapeMultiplier(2 ** ((factor - _CENTER) / _STEPS_PER_DOUBLING))


@dataclass(frozen=True)
class DailyShapes:
    day: datetime  # Midnight UTC; the value covers this day and the day before.
    projects: frozenset[int]  # Projects whose history the build collected.
    series: dict[SeriesKey, SeriesShape]
    # Median hourly distinct error users of each service over the USER_DAYS before a day,
    # for each covered day.
    users: dict[datetime, dict[Service, float]]


class Stored(msgspec.Struct, array_like=True, frozen=True):
    projects: list[int]
    series: list[tuple[SeriesKey, float, bytes]]
    # Each service's median users before the day before, then before the day.
    users: list[tuple[Service, float | None, float | None]]


_decoder = msgspec.msgpack.Decoder(Stored)


def compute(
    series: Mapping[SeriesKey, HourSeries], day: datetime, projects: Iterable[int]
) -> DailyShapes:
    """Shape every series in hourly `series` for `day` and the day before."""
    if day != day_of(day):
        raise ValueError("Shapes are built for a UTC midnight")
    first_hour = as_hour(day - DAY)
    hours = [first_hour + index * HOUR for index in range(_COVERED_HOURS)]
    shapes: dict[SeriesKey, SeriesShape] = {}
    for key, values in series.items():
        since = day - SHAPE_DAYS * DAY
        positive = [
            value
            for hour, value in values.items()
            if since <= hour < day and value is not None and value > 0
        ]
        if not positive:
            continue
        scale = median(positive)
        rate = is_rate(key)
        factors = bytes(_factor(_hour_shape(values, hour), scale, rate) for hour in hours)
        shapes[key] = SeriesShape(first_hour, scale, factors)

    users: dict[datetime, dict[Service, float]] = {first_hour: {}, day: {}}
    for key, values in series.items():
        if not (
            key.signal == Signal.ERRORS
            and key.metric == Metric.COUNT_UNIQUE_USER
            and not key.dim_value
        ):
            continue
        for covered, medians in users.items():
            since = covered - USER_DAYS * DAY
            samples = [
                value
                for hour, value in values.items()
                if since <= hour < covered and value is not None
            ]
            if samples:
                medians[Service(key.project_id, key.env)] = median(samples)
    return DailyShapes(day, frozenset(projects), shapes, users)


def _hour_shape(values: HourSeries, hour: Hour) -> float | None:
    """The median of the same hour on earlier days, preferring the same day type."""
    observed = [
        (earlier, value)
        for days in range(1, SHAPE_DAYS + 1)
        if (value := values.get(earlier := hour - days * DAY)) is not None
    ]
    weekend = hour.weekday() >= 5
    same_type = [value for earlier, value in observed if (earlier.weekday() >= 5) == weekend]
    selected = same_type if len(same_type) >= _MIN_VALUES else [value for _, value in observed]
    if len(selected) < _MIN_VALUES:
        return None
    return median(selected)


def _factor(shape: float | None, scale: float, rate: bool) -> int:
    if shape is None:
        return _NO_SHAPE
    if shape == 0:
        # A rate's zero median is an hour without failures, which the baseline's pooled level
        # handles; a near-zero shape would scale the level by up to 256x.
        return _NO_SHAPE if rate else _MIN_FACTOR
    step = round(_STEPS_PER_DOUBLING * math.log2(shape / scale)) + _CENTER
    return min(_MAX_FACTOR, max(_MIN_FACTOR, step))


def _key(organization_id: int, day: datetime) -> str:
    return org_key(organization_id, "shape", "v1", day.date().isoformat())


def _part_key(organization_id: int, day: datetime, project_id: int) -> str:
    """One project's share of the day's shapes, kept only so a failed build can resume."""
    return org_key(organization_id, "shape-part", "v1", day.date().isoformat(), str(project_id))


def _encode(shapes: DailyShapes) -> bytes:
    before = shapes.users.get(shapes.day - DAY, {})
    current = shapes.users.get(shapes.day, {})
    payload = msgspec.msgpack.encode(
        Stored(
            projects=sorted(shapes.projects),
            series=[(key, shape.scale, shape.factors) for key, shape in shapes.series.items()],
            users=[
                (service, before.get(service), current.get(service))
                for service in sorted(before.keys() | current.keys())
            ],
        )
    )
    return zlib.compress(payload)


@traces.trace
def store(organization_id: int, shapes: DailyShapes) -> None:
    blob = _encode(shapes)
    metrics.distribution("anomaly_detection.shapes.bytes", len(blob), sample_rate=1.0)
    client().set(_key(organization_id, shapes.day), blob, ex=SHAPE_TTL)


@traces.trace
def load(organization_id: int, day: datetime) -> DailyShapes | None:
    """The organization's shapes for `day`, or None if they weren't built or are unreadable."""
    day = day_of(day)
    return _read(_key(organization_id, day), day)


def _read(key: str, day: datetime) -> DailyShapes | None:
    blob = client().get(key)
    if blob is None:
        return None
    try:
        stored = _decoder.decode(zlib.decompress(blob))
    except (zlib.error, msgspec.DecodeError):
        metrics.incr("anomaly_detection.shapes.unreadable", sample_rate=1.0)
        return None
    first_hour = as_hour(day - DAY)
    users: dict[datetime, dict[Service, float]] = {first_hour: {}, day: {}}
    for service, before, current in stored.users:
        for covered, value in ((first_hour, before), (day, current)):
            if value is not None:
                users[covered][service] = value
    return DailyShapes(
        day,
        frozenset(stored.projects),
        {key: SeriesShape(first_hour, scale, factors) for key, scale, factors in stored.series},
        users,
    )


def collect_shapes(
    organization: Organization, projects: Sequence[Project], day: datetime
) -> DailyShapes:
    """Collect the hourly history behind `day` and shape it, storing nothing."""
    return _merge_projects(organization, projects, day, _project_shapes)


def _merge_projects(
    organization: Organization,
    projects: Sequence[Project],
    day: datetime,
    shape_project: Callable[[Organization, Project, datetime], DailyShapes],
) -> DailyShapes:
    """Shape `projects` one at a time with `shape_project` and merge the results.

    Every series and service belongs to one project, so the result is the same as shaping
    them together, but only one project's history is held at once.
    """
    by_id = project_map(organization, projects)
    # Validates the day before any query and holds the merged shapes.
    shapes = compute({}, day, by_id)
    for project in by_id.values():
        part = shape_project(organization, project, day)
        shapes.series.update(part.series)
        for covered, medians in part.users.items():
            shapes.users[covered].update(medians)
    return shapes


def build_shapes(
    organization: Organization, projects: Sequence[Project], day: datetime
) -> DailyShapes | None:
    """Collect the hourly history behind `day` and store the organization's shapes.

    One build of an organization's day runs at a time: this returns None while another
    holds it, and the stored shapes when they already cover `projects`. Each project's
    shapes are stored as soon as they're computed, so a build that fails or times out
    partway resumes after the projects it finished.
    """
    by_id = project_map(organization, projects)
    # The lock is released when the build ends, failed or not; its duration only bounds
    # a worker that dies mid-build, and outlasts the build task's deadline.
    lock = locks.get(
        f"anomaly-detection:shape-build:{organization.id}:{day.date().isoformat()}",
        duration=int((BUILD_DEADLINE + timedelta(minutes=1)).total_seconds()),
        name="anomaly_detection_shape_build",
    )
    try:
        acquired = lock.acquire()
    except UnableToAcquireLock:
        metrics.incr("anomaly_detection.shapes.build_running", sample_rate=1.0)
        return None
    with acquired:
        stored = load(organization.id, day)
        if stored is not None and stored.projects.issuperset(by_id):
            return stored
        shapes = _merge_projects(organization, projects, day, _resumable_project_shapes)
        store(organization.id, shapes)
    return shapes


def _project_shapes(organization: Organization, project: Project, day: datetime) -> DailyShapes:
    """Collect and shape one project's history for `day`."""
    history = collect(organization, [project], day - LOOKBACK, day, HOURLY)
    return compute(build(history), day, [project.id])


def _resumable_project_shapes(
    organization: Organization, project: Project, day: datetime
) -> DailyShapes:
    """One project's shapes for `day`, reused if an earlier attempt already built them."""
    key = _part_key(organization.id, day, project.id)
    part = _read(key, day)
    if part is not None:
        metrics.incr("anomaly_detection.shapes.part", tags={"outcome": "reused"}, sample_rate=1.0)
        return part
    part = _project_shapes(organization, project, day)
    client().set(key, _encode(part), ex=_PART_TTL)
    metrics.incr("anomaly_detection.shapes.part", tags={"outcome": "built"}, sample_rate=1.0)
    return part
