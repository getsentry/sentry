"""Match episodes using structural evidence without owning anomaly state."""

from __future__ import annotations

import math
import statistics
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from itertools import chain, pairwise
from typing import TYPE_CHECKING, Literal, Protocol

from sentry.anomaly_detection.contracts import Episode, Metric, Minute, SeriesKey, Signal
from sentry.anomaly_detection.correlation import call_graph
from sentry.anomaly_detection.correlation.call_graph import CallDirection
from sentry.anomaly_detection.correlation.footprint import (
    ERROR_SIGNALS,
    TraceFootprint,
    is_service_wide,
    service_of,
    service_slice_of,
)
from sentry.anomaly_detection.correlation.shared_dependencies import (
    SharedDependencies,
    SharedDependencyEvidence,
)

if TYPE_CHECKING:
    from sentry.anomaly_detection.correlation.correlator import CorrelatorConfig, MemberState

# How far a cause's onset may precede the change it explains, and how far apart two
# ongoing changes sharing traces may start.
_CAUSE_LEAD = timedelta(minutes=20)
# A routine downstream slowdown supports an anomaly only if its p95 in the affected traces
# is at least this many times its expected value.
_ROUTINE_SLOW_RATIO = 3.0
# Failures along a known call path have no trace share to measure.
_CALL_PATH_STRENGTH = 0.5

# Footprints leave these out, so one without them isn't evidence of absence.
_AI_SIGNALS = frozenset({Signal.AI_MODELS, Signal.AI_TOOLS})

_MINUTE = timedelta(minutes=1)
# Movement compares the changes between consecutive 10-minute bins, each the median of
# its minutes.
_MOVEMENT_BIN = timedelta(minutes=10)
# Evaluate the same window after checkpoint restoration as in a continuous run.
_MOVEMENT_LOOKBACK = timedelta(hours=26)
# Bin-to-bin moves needed: all but `_MAX_MISSING_MOVES` from the minimum overlap, and never
# fewer than `_MIN_MOVES`.
_MAX_MISSING_MOVES = 3
_MIN_MOVES = 3
# Offsets keep the log of a zero value finite. Failure shares are fractions, so theirs is small.
_FAILURE_SHARE_LOG_OFFSET = 1e-4
_LOG_OFFSET = 1.0

# Why two episodes belong together: "series", "alias" and "part" are one piece of
# evidence measured several ways; "shared" is a learned common dependency; "cause"
# and "effect" orient the incoming episode along a call path; "sibling" is weaker.
LinkKind = Literal["series", "alias", "part", "shared", "cause", "effect", "sibling"]
# Signals that can explain one another within a service.
Family = Literal["latency", "failure"] | Signal


class _Evidence(Protocol):
    """Evidence lookup can load footprints lazily and update the historical call map."""

    @property
    def cfg(self) -> CorrelatorConfig: ...

    @property
    def series(self) -> Mapping[SeriesKey, Mapping[Minute, float | None]]: ...

    @property
    def shared(self) -> SharedDependencies: ...

    def footprint(
        self, member: MemberState, observation_minute: Minute, /
    ) -> TraceFootprint | None: ...

    def direction(
        self,
        from_key: SeriesKey,
        to_key: SeriesKey,
        footprints: Sequence[TraceFootprint | None] = (),
        /,
    ) -> CallDirection | None: ...


@dataclass(frozen=True)
class Link:
    member: MemberState
    kind: LinkKind
    # Evidence strength in [0, 1]: trace share, movement correlation, or 1.0 for exact
    # matches. Only breaks ties between otherwise equal links.
    strength: float
    detail: str
    trace: bool = False

    @property
    def bridges_anomalies(self) -> bool:
        return self.kind in ("alias", "part", "shared")

    @property
    def same_evidence(self) -> bool:
        return self.kind == "series" or self.bridges_anomalies

    def rank(self, episode: Episode) -> tuple[bool, bool, timedelta, float]:
        """Sort key, best first: the same series, then a change this episode is an effect
        of, then the closest start, then the strongest evidence."""
        return (
            self.kind != "series",
            self.kind != "effect",
            abs(episode.start - self.member.episode.start),
            -self.strength,
        )


def link(
    evidence: _Evidence,
    observation_minute: Minute,
    incoming_member: MemberState,
    existing_member: MemberState,
) -> Link | None:
    """Why `incoming_member` belongs with `existing_member`, or None.

    Evidence is tried strongest first: the same series, the same slice, the same service's
    failure totals, a total and its slice, a shared dependency, shared traces, then the
    same service's movement or timing, and finally failures along a known call path.
    A stronger tier that applies but fails its timing check returns None rather than
    falling through to weaker evidence.
    """
    incoming, existing = incoming_member.episode, existing_member.episode
    incoming_key, existing_key = incoming.series_key, existing.series_key
    incoming_onset, existing_onset = incoming_member.onset, existing_member.onset
    onset_gap = abs(incoming_onset - existing_onset)
    cfg = evidence.cfg
    tolerance = cfg.tolerance
    same_service = service_of(incoming_key) == service_of(existing_key)
    incoming_family = _family(incoming_key)
    existing_family = _family(existing_key)
    same_family = incoming_family == existing_family
    failure_pair = incoming_family == existing_family == "failure"
    incoming_service_wide = is_service_wide(incoming_key)
    existing_service_wide = is_service_wide(existing_key)
    service_wide_failures = failure_pair and incoming_service_wide and existing_service_wide
    if incoming_key == existing_key:
        if incoming.change_type != existing.change_type and overlaps(incoming, existing, tolerance):
            return Link(existing_member, "series", 1.0, "same series detected two ways")
        if is_restart(incoming, existing_member, tolerance):
            return Link(existing_member, "alias", 1.0, "same series restarted")
    if (
        not incoming_service_wide
        and service_slice_of(incoming_key) == service_slice_of(existing_key)
        and onset_gap <= tolerance
        and overlaps(incoming, existing, tolerance)
    ):
        return Link(existing_member, "alias", 1.0, "same slice measured two ways")
    if same_service and service_wide_failures:
        if onset_gap <= tolerance:
            return Link(existing_member, "alias", 1.0, "same service's errors measured two ways")
        return None
    if same_service and same_family and incoming_service_wide != existing_service_wide:
        service_wide_member, slice_member = (
            (incoming_member, existing_member)
            if incoming_service_wide
            else (existing_member, incoming_member)
        )
        footprint = evidence.footprint(service_wide_member, observation_minute)
        # A missing or deferred footprint isn't evidence of absence; fall back to timing.
        if footprint is not None and slice_member.episode.series_key.signal not in _AI_SIGNALS:
            stats = footprint.touches(slice_member.episode.series_key, cfg.min_trace_share)
            if stats and overlaps(incoming, existing, tolerance):
                return Link(
                    existing_member,
                    "part",
                    stats.trace_share,
                    "slice contributes to its service total",
                )
            return None

    if shared_evidence := evidence.shared.evidence_for(incoming_key, existing_key):
        if (
            onset_gap <= tolerance
            or abs(incoming.start - existing.start) <= tolerance
            or any(
                worsened_near(change, when, tolerance, observation_minute)
                for change, when in (
                    (incoming_member, existing_onset),
                    (incoming_member, existing.start),
                    (existing_member, incoming_onset),
                    (existing_member, incoming.start),
                )
            )
        ):
            return Link(existing_member, "shared", 1.0, shared_detail(shared_evidence))
        return None

    trace_share = _trace_share(
        evidence, observation_minute, incoming_member, existing_member, failure_pair=failure_pair
    )
    # A trace tie rejected on timing must not fall through to weaker evidence.
    if trace_share is not None:
        direction = evidence.direction(
            incoming_key, existing_key, (incoming_member.footprint, existing_member.footprint)
        )
        if direction == CallDirection.DOWNSTREAM:
            # The incoming change is the existing member's effect.
            if existing_onset > incoming_onset + tolerance or (
                incoming.start < existing_onset - tolerance and onset_gap > tolerance
            ):
                return None
            effect_window = cfg.effect_window
            if (
                effect_window is not None
                and incoming_onset
                - _last_onset(existing_member, incoming_onset + tolerance, observation_minute)
                > effect_window
            ):
                return None
            return Link(
                existing_member,
                "effect",
                trace_share,
                "affected traces pass through a downstream change",
                trace=True,
            )

        if direction == CallDirection.UPSTREAM:
            # The incoming change must explain the existing member.
            existing_worsened = any(
                worsened_near(existing_member, when, tolerance, observation_minute)
                for when in (incoming_onset, incoming.start)
            )
            if incoming_onset > existing_onset + tolerance and not existing_worsened:
                return None
            if incoming_onset < existing_onset - _CAUSE_LEAD and not worsened_near(
                incoming_member, existing_onset, tolerance, observation_minute
            ):
                return None
            return Link(
                existing_member,
                "cause",
                trace_share,
                "affected traces pass through this downstream change",
                trace=True,
            )

        earlier = existing_member if existing_onset <= incoming_onset else incoming_member
        earlier_end = earlier.episode.ended_at if earlier.closed_at is not None else None
        if onset_gap <= tolerance or (
            onset_gap <= _CAUSE_LEAD
            and (earlier_end is None or earlier_end >= max(incoming_onset, existing_onset))
        ):
            return Link(
                existing_member, "sibling", trace_share, "changes share affected traces", trace=True
            )
        return None

    if same_service:
        if (
            same_family
            and (
                correlation := _movement_correlation(
                    evidence.series,
                    cfg.movement_min_overlap,
                    observation_minute,
                    incoming_member,
                    existing_member,
                    failure_family=failure_pair,
                )
            )
            is not None
            and correlation >= cfg.movement_min_correlation
        ):
            return Link(
                existing_member, "sibling", correlation, "same-service changes move together"
            )
        if onset_gap <= (tolerance if same_family else cfg.timing_only_onset_gap):
            return Link(existing_member, "sibling", 1.0, "same service, nearby onset")
    elif onset_gap <= cfg.timing_only_onset_gap and service_wide_failures:
        direction = evidence.direction(incoming_key, existing_key)
        if direction is not None:
            return Link(
                existing_member,
                "effect" if direction == CallDirection.DOWNSTREAM else "cause",
                _CALL_PATH_STRENGTH,
                "errors along a known call path",
            )
    return None


def _trace_share(
    evidence: _Evidence,
    observation_minute: Minute,
    incoming_member: MemberState,
    existing_member: MemberState,
    *,
    failure_pair: bool,
) -> float | None:
    trace_shares = []
    for source, target in ((incoming_member, existing_member), (existing_member, incoming_member)):
        footprint = evidence.footprint(source, observation_minute)
        if footprint is None:
            continue
        if is_service_wide(target.episode.series_key) and not (
            failure_pair
            and _error_path(source.episode.series_key, target.episode.series_key, footprint)
        ):
            continue
        if stats := footprint.touches(target.episode.series_key, evidence.cfg.min_trace_share):
            trace_shares.append(stats.trace_share)
    return max(trace_shares, default=None)


def also_merges(member: MemberState, a: Link, b: Link, max_onset_gap: timedelta) -> bool:
    """Whether `member`'s link `b` to another anomaly is strong enough to merge that anomaly
    with the one its best link `a` joins."""
    onsets = [change.onset for change in (member, a.member, b.member)]
    concurrent = a.trace and b.trace and max(onsets) - min(onsets) <= max_onset_gap
    # A common effect doesn't make two otherwise independent causes the same problem.
    return (b.kind == "cause" and a.kind in ("cause", "effect")) or (
        concurrent and not (a.kind == b.kind == "effect")
    )


def is_restart(episode: Episode, member: MemberState, tolerance: timedelta) -> bool:
    """Whether `episode` resumes `member`'s series within `tolerance` after it ended."""
    end = member.episode.ended_at
    return (
        episode.series_key == member.episode.series_key
        and member.closed_at is not None
        and end is not None
        and timedelta() <= episode.start - end <= tolerance
    )


def is_downstream_support(
    evidence: _Evidence, t: Minute, source: MemberState, routine: Episode
) -> bool:
    episode = source.episode
    tolerance = evidence.cfg.tolerance
    if abs(routine.start - source.onset) > tolerance or is_service_wide(routine.series_key):
        return False
    footprint = evidence.footprint(source, t)
    stats = (
        footprint.touches(routine.series_key, evidence.cfg.min_trace_share) if footprint else None
    )
    if (
        not stats
        or evidence.direction(episode.series_key, routine.series_key, (footprint,))
        != CallDirection.DOWNSTREAM
    ):
        return False
    if routine.series_key.metric == Metric.P95_DURATION and (
        stats.p95_ms is None
        or not routine.expected
        or stats.p95_ms < _ROUTINE_SLOW_RATIO * routine.expected
    ):
        return False
    return True


def _movement_correlation(
    series: Mapping[SeriesKey, Mapping[Minute, float | None]],
    min_overlap: timedelta,
    observation_minute: Minute,
    incoming_member: MemberState,
    existing_member: MemberState,
    *,
    failure_family: bool,
) -> float | None:
    """Correlation of the two members' bin-to-bin moves over their recent overlap, or None
    when the overlap is too short or too sparse to judge."""
    incoming, existing = incoming_member.episode, existing_member.episode
    overlap_start = max(incoming.start, existing.start, observation_minute - _MOVEMENT_LOOKBACK)
    overlap_end = (
        min(observation_minute, existing.ended_at or observation_minute)
        if existing_member.closed_at is not None
        else observation_minute
    )
    if overlap_end - overlap_start < min_overlap:
        return None
    incoming_series = series.get(incoming.series_key)
    existing_series = series.get(existing.series_key)
    if not incoming_series or not existing_series:
        return None
    paired_bins = zip(
        _binned_log_medians(incoming_series, overlap_start, overlap_end, failure_family),
        _binned_log_medians(existing_series, overlap_start, overlap_end, failure_family),
        strict=True,
    )
    moves = [
        (next_incoming - prev_incoming, next_existing - prev_existing)
        for (prev_incoming, prev_existing), (next_incoming, next_existing) in pairwise(paired_bins)
        if prev_incoming is not None
        and prev_existing is not None
        and next_incoming is not None
        and next_existing is not None
    ]
    if len(moves) < max(_MIN_MOVES, min_overlap / _MOVEMENT_BIN - _MAX_MISSING_MOVES):
        return None
    incoming_moves, existing_moves = zip(*moves)
    try:
        return statistics.correlation(incoming_moves, existing_moves)
    except statistics.StatisticsError:  # A constant series has no correlation.
        return None


def _error_path(source: SeriesKey, target: SeriesKey, footprint: TraceFootprint) -> bool:
    caller, callee = service_of(source), service_of(target)
    if caller == callee:
        return False
    return callee in call_graph.CallGraph(footprint.edges).services_called_by(caller)


def worsened_near(
    member: MemberState, at: Minute, tolerance: timedelta, observation_minute: Minute
) -> bool:
    """Whether `member` became unusual or escalated within `tolerance` of `at`, as seen at
    `observation_minute`."""
    episode, change_onset = member.episode, member.onset
    return (
        episode.start < change_onset <= observation_minute and abs(change_onset - at) <= tolerance
    ) or any(
        when <= observation_minute and abs(when - at) <= tolerance
        for when, _ in episode.escalations
    )


def _last_onset(member: MemberState, cutoff: Minute, observation_minute: Minute) -> Minute:
    episode = member.episode
    onsets = chain((episode.start, member.onset), (when for when, _ in episode.escalations))
    return max(
        (when for when in onsets if when <= min(cutoff, observation_minute)), default=episode.start
    )


def overlaps(a: Episode, b: Episode, tolerance: timedelta) -> bool:
    first, later = (a, b) if a.start <= b.start else (b, a)
    return first.ended_at is None or later.start <= first.ended_at + tolerance


def _family(key: SeriesKey) -> Family:
    if key.metric == Metric.P95_DURATION:
        return "latency"
    if key.metric == Metric.FAILURE_RATE or key.signal in ERROR_SIGNALS:
        return "failure"
    return key.signal


def shared_detail(evidence: SharedDependencyEvidence) -> str:
    return (
        f"shared dependency: {evidence.coinciding_onsets} coinciding onsets"
        f" ({evidence.expected_by_chance:.1f} expected by chance)"
    )


def _binned_log_medians(
    series: Mapping[Minute, float | None],
    start: Minute,
    end: Minute,
    failure_family: bool,
) -> Iterable[float | None]:
    offset = _FAILURE_SHARE_LOG_OFFSET if failure_family else _LOG_OFFSET
    bin_start = start
    while bin_start + _MOVEMENT_BIN <= end:
        values = sorted(
            math.log(value + offset)
            for i in range(_MOVEMENT_BIN // _MINUTE)
            if (value := series.get(bin_start + i * _MINUTE)) is not None and value >= 0
        )
        yield values[len(values) // 2] if values else None
        bin_start += _MOVEMENT_BIN
