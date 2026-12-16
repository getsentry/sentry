"""Learn which same-named dependencies of different services are one shared dependency.

Two services calling a database named `orders` may share it, or only share the name. A
pair is shared when its onsets coincide more often than chance explains. Chance is
estimated per minute of the hour, so services on the same schedule don't look shared.

Terms:
    dependency slice: one service's calls to one database or HTTP domain.
    onset: the start of an incident on a slice. Episodes on several of its metrics that
        start together are one onset.
    coinciding onsets: one onset on each slice, within the tolerance, each matched once.
    joint coverage: the minutes both slices were observed. Pairs are compared only there.
"""

import math
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from typing import NamedTuple

from sentry.anomaly_detection.contracts import (
    Episode,
    Metric,
    Minute,
    SeriesKey,
    Service,
    Signal,
    hour_of,
)
from sentry.anomaly_detection.correlation.footprint import ServiceLayer, layer_of, service_of
from sentry.anomaly_detection.evaluation.distributions import poisson_sf
from sentry.anomaly_detection.evaluation.novelty import HourlyCoverage, coverage_between


class DependencySlice(NamedTuple):
    """One service's calls to one database or HTTP domain, across all its metrics.

    A NamedTuple because it is a dict key; append fields, never reorder them.
    """

    service: Service  # The calling service.
    signal: Signal  # OUTBOUND_DB, OUTBOUND_HTTP or AI_MODELS.
    dim_value: str  # The database, domain or AI model name.


@dataclass
class SharedDependencyConfig:
    """Settings for deciding which same-named dependency slices are one dependency."""

    # Days of episodes to compare.
    lookback_days: float = 14.0
    # Max minutes between coinciding onsets, and between episodes merged into one onset.
    onset_tolerance_minutes: int = 3
    # Fewest coinciding onsets for a pair to be considered.
    min_coinciding_onsets: int = 3
    # Chance that any pair is called shared by coincidence in one run. Split evenly
    # across the compared pairs (Bonferroni).
    max_chance_probability: float = 1e-4


@dataclass(frozen=True)
class SharedDependencyEvidence:
    """Why two dependency slices are treated as one dependency."""

    # Onsets on one slice within the tolerance of an onset on the other.
    coinciding_onsets: int
    # Coinciding onsets expected by chance, from each slice's onsets per minute of the hour.
    expected_by_chance: float


@dataclass
class SharedDependencies:
    """Shared dependency pairs, rebuilt whole by `learn_shared_dependencies`."""

    # Keyed by frozenset so lookups don't depend on order.
    pairs: dict[frozenset[DependencySlice], SharedDependencyEvidence] = field(default_factory=dict)

    def evidence_for(self, key: SeriesKey, other_key: SeriesKey) -> SharedDependencyEvidence | None:
        """Evidence that two series measure one dependency shared by different services."""
        dependency, other_dependency = _dependency_slice_of(key), _dependency_slice_of(other_key)
        if dependency is None or other_dependency is None or dependency == other_dependency:
            return None
        return self.pairs.get(frozenset((dependency, other_dependency)))

    def drop_projects(self, keep: set[int]) -> None:
        """Remove every pair that has a slice in a project outside `keep`."""
        for pair in list(self.pairs):
            if any(dependency.service.project_id not in keep for dependency in pair):
                del self.pairs[pair]


def _dependency_slice_of(key: SeriesKey) -> DependencySlice | None:
    """The dependency slice a series measures. None if it measures something else."""
    if layer_of(key) is ServiceLayer.DEPENDENCY:
        return DependencySlice(service_of(key), key.signal, key.dim_value)
    return None


def learn_shared_dependencies(
    history: Mapping[SeriesKey, Sequence[Episode]],
    until: Minute,
    *,
    coverage: Mapping[SeriesKey, HourlyCoverage],
    complete_since: Mapping[SeriesKey, Minute] | None = None,
    config: SharedDependencyConfig | None = None,
) -> SharedDependencies:
    """Find shared dependencies among episodes in the `lookback_days` before `until`.

    `history`, `coverage` and `complete_since` come from `NoveltyState`. A slice is only
    compared from the latest `complete_since` of its series: earlier coverage has lost its
    onsets and would understate chance.
    """
    config = config or SharedDependencyConfig()
    complete_since = complete_since or {}
    window_start = until - timedelta(days=config.lookback_days)
    series_by_slice: dict[DependencySlice, list[SeriesKey]] = defaultdict(list)
    for key in history:
        if (dependency := _dependency_slice_of(key)) is not None:
            series_by_slice[dependency].append(key)

    # Per slice: its series' episodes tagged with metric, and the union of their coverage.
    episodes_by_slice: dict[DependencySlice, list[tuple[Metric, Episode]]] = defaultdict(list)
    coverage_by_slice: dict[DependencySlice, HourlyCoverage] = defaultdict(dict)
    for dependency, keys in series_by_slice.items():
        slice_start = max(
            [window_start, *(complete_since[key] for key in keys if key in complete_since)]
        )
        slice_episodes = episodes_by_slice[dependency]
        slice_coverage = coverage_by_slice[dependency]
        for key in keys:
            series_coverage = dict(coverage_between(coverage.get(key, {}), slice_start, until))
            slice_episodes.extend(
                (key.metric, episode)
                for episode in history[key]
                if slice_start <= episode.start < until
                and _observed_at(series_coverage, episode.start)
            )
            for hour, mask in series_coverage.items():
                slice_coverage[hour] = slice_coverage.get(hour, 0) | mask
        # Sorted once; `_distinct_onsets` reads them for every pair.
        slice_episodes.sort(key=lambda item: (item[1].start, item[0]))

    # Only slices with the same signal and name can be the same dependency.
    slices_by_name: dict[tuple[Signal, str], list[DependencySlice]] = defaultdict(list)
    for dependency in sorted(episodes_by_slice):
        if len(episodes_by_slice[dependency]) >= config.min_coinciding_onsets:
            slices_by_name[dependency.signal, dependency.dim_value].append(dependency)

    # Bonferroni: split the threshold across every compared pair.
    compared_pairs = sum(math.comb(len(slices), 2) for slices in slices_by_name.values())
    max_pair_chance_probability = config.max_chance_probability / max(compared_pairs, 1)

    tolerance = timedelta(minutes=config.onset_tolerance_minutes)
    pairs: dict[frozenset[DependencySlice], SharedDependencyEvidence] = {}
    for same_named_slices in slices_by_name.values():
        for first, second in _pairs_with_close_starts(
            same_named_slices, episodes_by_slice, tolerance, config.min_coinciding_onsets
        ):
            joint_coverage = _joint_coverage(coverage_by_slice[first], coverage_by_slice[second])
            if not joint_coverage:
                continue
            first_onsets = _distinct_onsets(episodes_by_slice[first], joint_coverage, tolerance)
            second_onsets = _distinct_onsets(episodes_by_slice[second], joint_coverage, tolerance)
            evidence = _measure_pair(first_onsets, second_onsets, joint_coverage, config)
            if (
                evidence is not None
                and poisson_sf(evidence.coinciding_onsets, evidence.expected_by_chance)
                <= max_pair_chance_probability
            ):
                pairs[frozenset((first, second))] = evidence
    return SharedDependencies(pairs)


def _pairs_with_close_starts(
    slices: Sequence[DependencySlice],
    episodes_by_slice: Mapping[DependencySlice, Sequence[tuple[Metric, Episode]]],
    tolerance: timedelta,
    min_close_starts: int,
) -> list[tuple[DependencySlice, DependencySlice]]:
    """Pairs of `slices` with at least `min_close_starts` episode starts within `tolerance`.

    Other pairs can't be shared, so they're skipped unmeasured. One sweep over the sorted
    starts costs in proportion to close starts, not to pairs of slices.
    """
    starts = sorted(
        {
            (episode.start, index)
            for index, dependency in enumerate(slices)
            for _, episode in episodes_by_slice[dependency]
        }
    )
    close_starts: Counter[tuple[int, int]] = Counter()
    window_start = 0
    for position, (start, index) in enumerate(starts):
        while start - starts[window_start][0] > tolerance:
            window_start += 1
        for earlier_position in range(window_start, position):
            earlier_index = starts[earlier_position][1]
            if earlier_index != index:
                close_starts[min(index, earlier_index), max(index, earlier_index)] += 1
    return [
        (slices[first_index], slices[second_index])
        for (first_index, second_index), count in sorted(close_starts.items())
        if count >= min_close_starts
    ]


def _joint_coverage(coverage: HourlyCoverage, other_coverage: HourlyCoverage) -> HourlyCoverage:
    """The minutes that are observed in both coverages."""
    if len(coverage) > len(other_coverage):
        coverage, other_coverage = other_coverage, coverage
    return {
        hour: common
        for hour, mask in coverage.items()
        if (common := mask & other_coverage.get(hour, 0))
    }


def _observed_at(coverage: HourlyCoverage, minute: Minute) -> bool:
    """Whether `minute` is one of the observed minutes in `coverage`."""
    return bool(coverage.get(hour_of(minute), 0) & (1 << minute.minute))


def _distinct_onsets(
    episodes: Sequence[tuple[Metric, Episode]], joint_coverage: HourlyCoverage, tolerance: timedelta
) -> list[Minute]:
    """Sorted onsets of one slice within `joint_coverage`. `episodes` must be sorted by
    start, then metric.

    One incident often opens episodes on several metrics (latency, then failures). An
    episode starting within `tolerance` of an open episode of an onset is part of that
    onset, unless the onset already has an episode on its metric.
    """
    onsets: set[Minute] = set()
    # Onsets that can still take episodes: the episode on each of their metrics.
    open_onsets: list[dict[Metric, Episode]] = []
    for metric, episode in episodes:
        if not _observed_at(joint_coverage, episode.start):
            continue
        open_onsets = [
            members
            for members in open_onsets
            if any(
                episode.start - other.start <= tolerance
                and ((end := other.ended_at) is None or episode.start < end)
                for other in members.values()
            )
        ]
        # Join the nearest onset at most once per metric, so a long episode can't absorb
        # repeated starts.
        for members in reversed(open_onsets):
            if metric not in members:
                members[metric] = episode
                break
        else:
            onsets.add(episode.start)
            open_onsets.append({metric: episode})
    return sorted(onsets)


def _measure_pair(
    first_onsets: list[Minute],
    second_onsets: list[Minute],
    joint_coverage: HourlyCoverage,
    config: SharedDependencyConfig,
) -> SharedDependencyEvidence | None:
    """Count coinciding onsets of two sorted onset lists, and the number chance explains.

    None if fewer than `min_coinciding_onsets`.
    """
    # Match each onset at most once.
    tolerance = timedelta(minutes=config.onset_tolerance_minutes)
    first_index = second_index = coinciding_onsets = 0
    while first_index < len(first_onsets) and second_index < len(second_onsets):
        gap = first_onsets[first_index] - second_onsets[second_index]
        if abs(gap) <= tolerance:
            coinciding_onsets += 1
            first_index += 1
            second_index += 1
        elif gap < timedelta():
            first_index += 1
        else:
            second_index += 1
    if coinciding_onsets < config.min_coinciding_onsets:
        return None

    # Hours of joint coverage at each minute of the hour that has an onset.
    observed_hours_by_minute_of_hour = {
        minute_of_hour: sum(1 for mask in joint_coverage.values() if mask & (1 << minute_of_hour))
        for minute_of_hour in {onset.minute for onset in (*first_onsets, *second_onsets)}
    }
    tolerance_offsets = [
        timedelta(minutes=offset)
        for offset in range(-config.onset_tolerance_minutes, config.onset_tolerance_minutes + 1)
    ]
    # The estimate depends on which slice is held fixed; take the larger, stricter one.
    expected_by_chance = max(
        _expected_by_chance(
            first_onsets,
            second_onsets,
            tolerance_offsets,
            joint_coverage,
            observed_hours_by_minute_of_hour,
        ),
        _expected_by_chance(
            second_onsets,
            first_onsets,
            tolerance_offsets,
            joint_coverage,
            observed_hours_by_minute_of_hour,
        ),
    )
    return SharedDependencyEvidence(coinciding_onsets, expected_by_chance)


def _expected_by_chance(
    onsets: list[Minute],
    other_onsets: list[Minute],
    tolerance_offsets: list[timedelta],
    joint_coverage: HourlyCoverage,
    observed_hours_by_minute_of_hour: Mapping[int, int],
) -> float:
    """Expected number of `onsets` with one of `other_onsets` within tolerance, if the two
    slices were unrelated.

    The other slice's chance of an onset at a minute is its onsets at that minute of the
    hour over the hours observed then. Each onset sums that over its tolerance window,
    capped at 1 because it matches at most once.
    """
    other_onsets_by_minute_of_hour = Counter(onset.minute for onset in other_onsets)

    def chance_of_other_onset_at(minute: Minute) -> float:
        other_onsets_at_minute = other_onsets_by_minute_of_hour[minute.minute]
        if not other_onsets_at_minute or not _observed_at(joint_coverage, minute):
            return 0.0
        return other_onsets_at_minute / observed_hours_by_minute_of_hour[minute.minute]

    # Offsets cross hour boundaries; each minute uses its own observed-hour count.
    return sum(
        min(1.0, sum(chance_of_other_onset_at(onset + offset) for offset in tolerance_offsets))
        for onset in onsets
    )
