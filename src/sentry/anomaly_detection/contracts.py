"""Shared data for aggregate series and change episodes.

Timestamps are timezone-aware UTC. Series keys, services and episodes are persisted by
position, in daily shapes and in every organization's evaluator checkpoint, so keep them
small and append fields rather than reorder them.

Terms:
    series: one metric of one signal slice in a project and environment (`SeriesKey`).
    episode: one change on one series, from its start until it closes or expires
        (`Episode`, `EpisodeKey`).
    unusual / routine: admission's verdict on an episode, i.e. whether novelty finds it
        rare enough to report on its own.
    supporting member: a routine episode attached to an anomaly as evidence
        (`MemberState.routine`); it never opens an anomaly.
    anomaly: correlated episodes with one root; the unit the detector reports (`Anomaly`,
        `AnomalyKey`).
    decision: what Workflow Engine is told about an anomaly at a minute (`AnomalyDecision`).
"""

# No `from __future__ import annotations`: msgspec decodes `SeriesRow`, and can't resolve its type
# parameter from a string annotation.
import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Literal, NamedTuple, NewType, TypeGuard, overload

Minute = NewType("Minute", datetime)
"""The start of a one-minute bucket, UTC.

Arithmetic keeps the type without checking alignment, so add only whole minutes; check
external values with `as_minute`.
"""

Hour = NewType("Hour", datetime)
"""The start of a one-hour bucket, UTC.

Hours identify different data than minutes, so the types don't mix: convert with `hour_of`
and `first_minute`. Add only whole hours; check external values with `as_hour`.
"""


def _is_utc(t: datetime) -> bool:
    return t.utcoffset() == timedelta(0)


def is_minute(t: datetime) -> TypeGuard[Minute]:
    """Whether t is a UTC timestamp on a minute boundary."""
    return _is_utc(t) and t.second == 0 and t.microsecond == 0


def is_hour(t: datetime) -> TypeGuard[Hour]:
    """Whether t is a UTC timestamp on an hour boundary."""
    return is_minute(t) and t.minute == 0


def as_minute(t: datetime) -> Minute:
    """t as a Minute; raises ValueError unless it is a UTC minute boundary."""
    if not is_minute(t):
        raise ValueError(f"Expected a UTC minute boundary, got {t!r}")
    return t


def as_hour(t: datetime) -> Hour:
    """t as an Hour; raises ValueError unless it is a UTC hour boundary."""
    if not is_hour(t):
        raise ValueError(f"Expected a UTC hour boundary, got {t!r}")
    return t


def utc_minute(year: int, month: int, day: int, hour: int = 0, minute: int = 0) -> Minute:
    """The UTC minute starting at the given time; aligned by construction."""
    return Minute(datetime(year, month, day, hour, minute, tzinfo=UTC))


def utc_hour(year: int, month: int, day: int, hour: int = 0) -> Hour:
    """The UTC hour starting at the given time; aligned by construction."""
    return Hour(datetime(year, month, day, hour, tzinfo=UTC))


def hour_of(t: Minute) -> Hour:
    """The hour containing minute t."""
    return Hour(t.replace(minute=0))


def first_minute(t: Hour) -> Minute:
    """The first minute of hour t."""
    return Minute(t)


class Signal(StrEnum):
    """The population a series measures within a project and environment."""

    # Collected from the errors dataset.
    ERRORS = "errors"
    ERRORS_BY_RELEASE = "errors_by_release"  # Sliced by release.
    # Collected from transaction spans.
    REQUESTS = "requests"
    FAILED_REQUESTS = "failed_requests"
    # Derived from the totals above (see evaluation.series).
    ERROR_RATE = "error_rate"
    FAILED_RATE = "failed_rate"
    # Collected from spans, sliced by transaction, database or domain.
    ENDPOINTS = "endpoints"
    OUTBOUND_DB = "outbound_db"
    OUTBOUND_HTTP = "outbound_http"
    # A new error issue, sliced by its first group ID. Never a measured series.
    NEW_ISSUE = "new_issue"


class Metric(StrEnum):
    """The aggregate of a series. Values are short persisted identifiers; collectors map
    them to query aggregates."""

    COUNT = "count"
    COUNT_SAMPLE = "count_sample"  # Sampled spans behind an extrapolated aggregate.
    COUNT_UNIQUE_USER = "users"
    P95_DURATION = "p95"
    FAILURE_RATE = "failure_rate"  # A share of the slice's sampled spans.
    # Derived rates (see evaluation.series).
    ERRORS_PER_REQUEST = "errors/req"
    FAILED_PER_REQUEST = "failed/req"

    @property
    def is_count(self) -> bool:
        return self in (Metric.COUNT, Metric.COUNT_SAMPLE, Metric.COUNT_UNIQUE_USER)


class SeriesSlice(NamedTuple):
    """One slice of a project and environment's traffic, across all of its metrics.

    A minute block holds one entry per slice, and its dictionary maps each entry to a slice.
    """

    project_id: int  # Scoped to the current organization.
    env: str  # "" holds events with no environment (null or empty); never "all environments".
    signal: Signal
    # Endpoint, database, domain, release or issue; empty means a project/environment total.
    dim_value: str = ""

    def series(self, metric: Metric) -> "SeriesKey":
        return SeriesKey(self.project_id, self.env, self.signal, metric, self.dim_value)


class SeriesKey(NamedTuple):
    """Identity of one series. A tuple, so checkpoints store it as a compact array."""

    project_id: int  # Scoped to the current organization.
    env: str  # "" holds events with no environment (null or empty); never "all environments".
    signal: Signal
    metric: Metric
    # Endpoint, database, domain, release or issue; empty means a project/environment total.
    dim_value: str = ""

    @property
    def slice(self) -> SeriesSlice:
        return SeriesSlice(self.project_id, self.env, self.signal, self.dim_value)

    def __str__(self) -> str:
        dim = f"[{self.dim_value}]" if self.dim_value else ""
        return f"{self.project_id}/{self.env} {self.signal}{dim} {self.metric}"


class SeriesRow[T: datetime = datetime](NamedTuple):
    """One collected bucket of a series, keyed by its bucket start: `Minute` or `Hour`.

    A collected bucket covers every slice, so a slice with no traffic in it counts 0. Only a
    bucket that was never collected leaves a count absent (None, or no row), which keeps
    zero traffic distinct from no data. A percentile or share of no sampled spans is None.
    """

    ts: T
    key: SeriesKey
    value: float | None  # None is a known-missing measurement, not zero.


class Service(NamedTuple):
    """A project and environment, the unit of call paths and blast radius."""

    project_id: int
    env: str  # "" holds events with no environment (null or empty); never "all environments".

    def __str__(self) -> str:
        return f"{self.project_id}/{self.env}"


AnomalyKey = NewType("AnomalyKey", str)
"""Stable identity of a correlated anomaly; also the Workflow Engine detector group key."""

if TYPE_CHECKING:
    # Static-only. At runtime these are the `NewType`s below, i.e. plain floats, so
    # checkpoints serialize them as floats and arithmetic in the per-minute loops costs no
    # more than float arithmetic. Each class must therefore expose only a subset of float's
    # API: unwrap with `float(x)`, never a new attribute, which would type-check and then
    # raise AttributeError. The operators listed are the only ones allowed.

    class ShapeMultiplier:
        """How high a series usually runs in an hour, relative to its median hour; unitless.

        1.0 is a typical hour and 1.5 one that usually runs 50% higher. Series without a
        stored shape use 1.0 for every hour.
        """

        def __init__(self, value: float, /) -> None: ...
        def __float__(self) -> float: ...
        def __lt__(self, other: "ShapeMultiplier", /) -> bool: ...
        def __le__(self, other: "ShapeMultiplier", /) -> bool: ...
        def __gt__(self, other: "ShapeMultiplier", /) -> bool: ...
        def __ge__(self, other: "ShapeMultiplier", /) -> bool: ...
        def __mul__(self, other: "Level | float", /) -> float: ...
        def __rmul__(self, other: float, /) -> float: ...
        def __rtruediv__(self, other: float, /) -> float: ...

    class Level:
        """A series' usual value with the time-of-day pattern removed, in the series' units.

        A level times an hour's `ShapeMultiplier` is the expected value in that hour.
        Convert a single value with `level_of` and `expected_for`.
        """

        def __init__(self, value: float, /) -> None: ...
        def __float__(self) -> float: ...
        def __bool__(self) -> bool: ...
        def __lt__(self, other: "Level", /) -> bool: ...
        def __le__(self, other: "Level", /) -> bool: ...
        def __gt__(self, other: "Level", /) -> bool: ...
        def __ge__(self, other: "Level", /) -> bool: ...
        def __add__(self, other: "Level", /) -> "Level": ...
        def __sub__(self, other: "Level", /) -> "Level": ...
        # Anything times a level is in the series' units, not a level: wrap the result again
        # only when it is one, as a weighted mean is.
        def __mul__(self, other: ShapeMultiplier | float, /) -> float: ...
        def __rmul__(self, other: float, /) -> float: ...
        def __truediv__(self, other: "Level", /) -> float: ...

    class Size:
        """How far a change moved from normal in either direction, as a multiple.

        3x up and 3x down both have size 3.0, and 1.0 is no change. Make one from a ratio with
        `novelty.size_of`, which never returns less than 1.0; a size divided by a factor, such
        as a similarity cutoff, can be.
        """

        def __init__(self, value: float, /) -> None: ...
        def __float__(self) -> float: ...
        def __lt__(self, other: "Size", /) -> bool: ...
        def __le__(self, other: "Size", /) -> bool: ...
        def __gt__(self, other: "Size", /) -> bool: ...
        def __ge__(self, other: "Size", /) -> bool: ...
        @overload
        def __truediv__(self, other: "Size", /) -> float: ...
        @overload
        def __truediv__(self, other: float, /) -> "Size": ...
        def __truediv__(self, other: "Size | float", /) -> "Size | float": ...

else:
    ShapeMultiplier = NewType("ShapeMultiplier", float)
    Level = NewType("Level", float)
    Size = NewType("Size", float)


def level_of(value: float, shape: ShapeMultiplier) -> Level:
    """The level behind a value observed in an hour with the given shape."""
    return Level(value / shape)


def expected_for(level: Level, shape: ShapeMultiplier) -> float:
    """The value a level is expected to have in an hour with the given shape."""
    return level * shape


class ExpectedValue(NamedTuple):
    """A series' expected value at ts and its band, measured in log space."""

    key: SeriesKey
    ts: Minute
    expected: float
    point_count: int
    sigma: float  # Spread of log((value + offset) / (expected + offset)).
    lower: float
    upper: float
    offset: float  # Added before taking logs, so a zero stays finite.

    def zscore(self, actual: float) -> float:
        """How many sigmas actual sits from expected; the band's edges are at +-k."""
        return math.log((actual + self.offset) / (self.expected + self.offset)) / self.sigma


class ChangeType(StrEnum):
    SPIKE = "spike"
    DROP = "drop"
    SLOWDOWN = "slowdown"
    CHANGE_POINT = "change_point"
    FLAG_REGRESSION = "flag_regression"
    NEW_FAILURE_MODE = "new_failure_mode"
    SILENCE = "silence"


class EpisodeKey(NamedTuple):
    """Identity of one change episode on one series."""

    series_key: SeriesKey
    change_type: ChangeType
    start: Minute


class Episode:
    """An immutable snapshot of one change episode on one series.

    Detectors report each change to an episode as a new snapshot made with `replace`, and
    the organization evaluator swaps the snapshots it holds for the latest one. `==`
    compares field values.

    Deliberately not a dataclass, because msgspec encodes dataclasses inline: the detector,
    correlator, novelty model and admission policy usually hold the same snapshot, and a
    checkpoint stores each instance once and restores it as one shared object.

    Checkpoints store every field positionally, so any change to the fields must bump
    the checkpoint version.
    """

    __slots__ = (
        "series_key",
        "change_type",
        "start",
        "actual",
        "expected",
        "confidence",
        "detected_at",
        "ended_at",
        "peak_ratio",
        "open_ratio",
        "escalations",
        "recent_ratio",
        "sustained_at",
        "issue_ids",
    )

    series_key: SeriesKey
    change_type: ChangeType
    start: Minute
    actual: float
    expected: float
    confidence: float
    detected_at: Minute | None
    ended_at: Minute | None
    peak_ratio: float
    open_ratio: float
    escalations: tuple[tuple[Minute, float], ...]
    recent_ratio: float | None
    sustained_at: Minute | None
    issue_ids: tuple[int, ...]

    def __init__(
        self,
        series_key: SeriesKey,
        change_type: ChangeType,
        start: Minute,
        actual: float,
        expected: float,
        confidence: float,
        detected_at: Minute | None = None,
        ended_at: Minute | None = None,
        peak_ratio: float = 1.0,
        open_ratio: float = 1.0,
        escalations: Sequence[tuple[Minute, float]] = (),
        recent_ratio: float | None = None,
        sustained_at: Minute | None = None,
        issue_ids: tuple[int, ...] = (),
    ) -> None:
        fields = {
            "series_key": series_key,
            "change_type": change_type,
            "start": start,
            "actual": actual,
            "expected": expected,
            "confidence": confidence,
            "detected_at": detected_at,
            "ended_at": ended_at,
            "peak_ratio": peak_ratio,
            "open_ratio": open_ratio,
            "escalations": tuple(escalations),
            "recent_ratio": recent_ratio,
            "sustained_at": sustained_at,
            "issue_ids": tuple(issue_ids),
        }
        for name, value in fields.items():
            object.__setattr__(self, name, value)

    @property
    def key(self) -> EpisodeKey:
        """This episode's identity; its series_key is shared by every episode on the series."""
        return EpisodeKey(self.series_key, self.change_type, self.start)

    def replace(self, **changes: Any) -> "Episode":
        """A new snapshot with the given fields changed."""
        return Episode(**({name: getattr(self, name) for name in self.__slots__} | changes))

    def __setattr__(self, name: str, value: Any) -> None:
        raise AttributeError(f"Episode is immutable; use replace() to change {name}")

    def __delattr__(self, name: str) -> None:
        raise AttributeError(f"Episode is immutable; cannot delete {name}")

    def __repr__(self) -> str:
        return f"Episode({self.series_key}, {self.change_type}, start={self.start.isoformat()})"

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Episode):
            return NotImplemented
        return all(getattr(self, name) == getattr(other, name) for name in self.__slots__)

    def __hash__(self) -> int:
        return hash(tuple(getattr(self, name) for name in self.__slots__))


# A detector's report on an episode at a minute; every change to an episode comes with one.
# "update" is a change with nothing else to report, such as a new peak. "routine" is an open
# episode judged routine, kept as supporting evidence; "expire" ends an episode without
# observing recovery.
EpisodeActionKind = Literal["open", "routine", "escalate", "update", "close", "expire"]
EpisodeAction = tuple[EpisodeActionKind, Episode]


@dataclass(frozen=True)
class Promotion:
    """Admission's decision to report a routine episode, which comes with its "open" action.

    The episode itself keeps the values its detector reported.
    """

    at: Minute  # When admission promoted the episode, i.e. when it was detected as unusual.
    ratio: float  # The ratio it opens with: its escalation's, or the ratio it opened with.
    unusual_since: Minute | None = None  # The escalation that made it unusual, if any.


class Urgency(StrEnum):
    """How soon a correlated anomaly needs attention, declared from least to most urgent."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"

    @property
    def rank(self) -> int:
        """Position in declaration order; compare urgencies by rank, never by their values."""
        return list(Urgency).index(self)
