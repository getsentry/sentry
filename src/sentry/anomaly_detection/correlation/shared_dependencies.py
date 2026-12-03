"""Learn which same-named dependencies of different services are really one dependency.

Two services can both query a database named `orders`, or both call `api.example.com`.
Sometimes that is one dependency they share, and its trouble shows up in both services
at once. Sometimes the two only have the name in common. The name can't tell these
apart, so this module looks at history: a pair is shared when its episodes have started
together more often than chance explains.

Chance is estimated per minute of the hour, because unrelated services often run on the
same schedule: two hourly jobs that both slow down at :05 start together every hour
without sharing anything.

Terms:
    dependency slice: one service's calls to one database or HTTP domain
        (`DependencySlice`).
    onset: the start of an incident on a dependency slice. Episodes on different metrics
        of the slice that start close together are one onset (see `_distinct_onsets`).
    coinciding onsets: one onset on each of two slices, no more than
        `SharedDependencyConfig.onset_tolerance_minutes` apart. Each onset coincides
        with at most one onset of the other slice.
    coverage: the minutes a series was observed (`HourlyCoverage`). A pair is only
        compared over its joint coverage, the minutes both slices were observed.
"""

import math
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import NamedTuple

from sentry.anomaly_detection.contracts import Episode, Metric, SeriesKey, Service, Signal
from sentry.anomaly_detection.correlation.footprint import DEPENDENCY_SIGNALS, service_of
from sentry.anomaly_detection.evaluation.distributions import poisson_sf
from sentry.anomaly_detection.evaluation.novelty import HourlyCoverage, coverage_between


class DependencySlice(NamedTuple):
    """One service's calls to one database or HTTP domain, e.g. checkout's queries to
    the `orders` database.

    Every series of those calls (p95 duration, failure rate, ...) belongs to the same
    `DependencySlice`. Slices of different services with the same `signal` and
    `dim_value` are the candidates for being one shared dependency.

    A NamedTuple because it is a dict key; append fields, never reorder them.
    """

    service: Service  # The calling service.
    signal: Signal  # OUTBOUND_DB or OUTBOUND_HTTP (see DEPENDENCY_SIGNALS).
    dim_value: str  # The database or domain name.


@dataclass
class SharedDependencyConfig:
    """Settings for deciding which same-named dependency slices are one dependency."""

    # How far back, in days, episodes are compared.
    lookback_days: float = 14.0
    # How far apart, in minutes, onsets on two slices can be and still coincide. Also
    # how close episodes on different metrics of one slice must start to be one onset.
    onset_tolerance_minutes: int = 3
    # How many times a pair's onsets must coincide before it is considered at all. A
    # slice with fewer episodes than this is skipped.
    min_coinciding_onsets: int = 3
    # The most likely it may be that chance alone gets any pair called shared in one
    # run. Every pair is held to this divided by the number of same-named pairs
    # compared, so the more pairs there are, the more evidence each one needs. Lower
    # means fewer pairs are called shared.
    max_chance_probability: float = 1e-4
    # Pairs to treat as shared whatever their history, for dependencies known to be the
    # same. The two slices don't need the same name.
    always_shared: list[tuple[DependencySlice, DependencySlice]] = field(default_factory=list)


@dataclass(frozen=True)
class SharedDependencyEvidence:
    """Why two dependency slices are treated as one dependency."""

    # How many times an onset on one slice was within the tolerance of an onset on the
    # other.
    coinciding_onsets: int
    # How many coinciding onsets chance alone would produce, given how often each slice
    # has onsets at each minute of the hour.
    expected_by_chance: float
    # True for a pair from `SharedDependencyConfig.always_shared`. Nothing was counted
    # for it, so both numbers above are zero.
    configured: bool = False


@dataclass
class SharedDependencies:
    """Every pair of dependency slices currently treated as one dependency.

    Built by `learn_shared_dependencies`, which replaces the whole set each time.
    """

    # The evidence for each shared pair. Keyed by the pair's two slices as a frozenset,
    # so a lookup doesn't depend on their order.
    pairs: dict[frozenset[DependencySlice], SharedDependencyEvidence] = field(default_factory=dict)

    def evidence_for(self, key: SeriesKey, other_key: SeriesKey) -> SharedDependencyEvidence | None:
        """The evidence that two series measure one dependency from different services.

        None if either series doesn't measure a dependency, if both measure the same
        slice, or if their slices aren't a shared pair.
        """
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
    """The dependency slice a series measures. None if it doesn't measure a named
    dependency."""
    # A null database or domain can be collected as the string "None".
    if key.signal in DEPENDENCY_SIGNALS and key.dim_value not in ("", "None"):
        return DependencySlice(service_of(key), key.signal, key.dim_value)
    return None


def learn_shared_dependencies(
    history: Mapping[SeriesKey, Sequence[Episode]],
    until: datetime,
    *,
    coverage: Mapping[SeriesKey, HourlyCoverage],
    complete_since: Mapping[SeriesKey, datetime] | None = None,
    config: SharedDependencyConfig | None = None,
) -> SharedDependencies:
    """Find the shared dependencies among the episodes of the `lookback_days` before
    `until`.

    `history`, `coverage` and `complete_since` are the fields of `NoveltyState`: each
    series' recorded episodes, the minutes it was observed, and, for a series whose older
    episodes were dropped, the start of the earliest one left.

    A slice is only compared from the latest `complete_since` of its series onwards. Its
    coverage before then would count chances to coincide without the onsets that
    happened in them, and so understate chance.
    """
    config = config or SharedDependencyConfig()
    complete_since = complete_since or {}
    window_start = until - timedelta(days=config.lookback_days)
    series_by_slice: dict[DependencySlice, list[SeriesKey]] = defaultdict(list)
    for key in history:
        if (dependency := _dependency_slice_of(key)) is not None:
            series_by_slice[dependency].append(key)

    # Per slice: the episodes of all its series, each with its metric, and the minutes
    # any of its series was observed.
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
        # Sorted once here: `_distinct_onsets` reads them in this order for every pair
        # the slice is in.
        slice_episodes.sort(key=lambda item: (item[1].start, item[0]))

    # Only slices with the same signal and name can be the same dependency.
    slices_by_name: dict[tuple[Signal, str], list[DependencySlice]] = defaultdict(list)
    for dependency in sorted(episodes_by_slice):
        if len(episodes_by_slice[dependency]) >= config.min_coinciding_onsets:
            slices_by_name[dependency.signal, dependency.dim_value].append(dependency)

    # Each pair compared is one more chance for a coincidence to look like a shared
    # dependency, so the threshold is split evenly between them (a Bonferroni
    # correction).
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
    for first, second in config.always_shared:
        pairs[frozenset((first, second))] = SharedDependencyEvidence(
            coinciding_onsets=0, expected_by_chance=0.0, configured=True
        )
    return SharedDependencies(pairs)


def _pairs_with_close_starts(
    slices: Sequence[DependencySlice],
    episodes_by_slice: Mapping[DependencySlice, Sequence[tuple[Metric, Episode]]],
    tolerance: timedelta,
    min_close_starts: int,
) -> list[tuple[DependencySlice, DependencySlice]]:
    """The pairs of `slices` that could reach `min_close_starts` coinciding onsets, in
    the order of `slices`.

    Coinciding onsets are distinct pairs of episode starts, one from each slice, within
    `tolerance` of each other. A pair of slices with fewer such pairs of starts than
    `min_close_starts` can't be shared, and is ruled out here without being measured.

    One pass over every start in time order finds them. Its cost grows with the number
    of starts that are close together, not with the number of pairs of slices, which
    matters when hundreds of services call a dependency of the same name.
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


def _observed_at(coverage: HourlyCoverage, minute: datetime) -> bool:
    """Whether `minute` is one of the observed minutes in `coverage`."""
    hour = minute.replace(minute=0)
    return bool(coverage.get(hour, 0) & (1 << minute.minute))


def _distinct_onsets(
    episodes: Sequence[tuple[Metric, Episode]], joint_coverage: HourlyCoverage, tolerance: timedelta
) -> list[datetime]:
    """The onsets of one slice within `joint_coverage`, sorted, with each incident
    counted once. `episodes` must be sorted by start, then metric.

    One incident often opens an episode on each metric of a slice: its latency rises,
    then its failure rate. Counting both would make one incident coincide twice with
    the other slice. So an episode is left out when it starts within `tolerance` after
    an episode on another metric of the slice that is still open.
    """
    onsets: set[datetime] = set()
    # Episodes counted as an onset that are still open, started within `tolerance`, and
    # haven't yet been paired with an episode on another metric.
    unpaired: list[tuple[Metric, Episode]] = []
    for metric, episode in episodes:
        if not _observed_at(joint_coverage, episode.start):
            continue
        unpaired = [
            (other_metric, other)
            for other_metric, other in unpaired
            if episode.start - other.start <= tolerance
            and ((end := other.ended_at) is None or episode.start < end)
        ]
        # Pair the nearest overlapping cross-metric start once; a long episode
        # must not hide repeated starts on the other metric.
        for index in range(len(unpaired) - 1, -1, -1):
            if unpaired[index][0] != metric:
                unpaired.pop(index)
                break
        else:
            onsets.add(episode.start)
            unpaired.append((metric, episode))
    return sorted(onsets)


def _measure_pair(
    first_onsets: list[datetime],
    second_onsets: list[datetime],
    joint_coverage: HourlyCoverage,
    config: SharedDependencyConfig,
) -> SharedDependencyEvidence | None:
    """Count how many times the onsets of two slices coincide, and how many times
    chance alone would make them.

    None if they coincide fewer than `min_coinciding_onsets` times. Both onset lists
    must be sorted.
    """
    # Match each onset at most once, even if one slice flaps around the other's onset.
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

    # For each minute of the hour (0-59) at which either slice has an onset, the number
    # of hours in which both slices were observed at that minute. The other minutes of
    # the hour are never looked up.
    observed_hours_by_minute_of_hour = {
        minute_of_hour: sum(1 for mask in joint_coverage.values() if mask & (1 << minute_of_hour))
        for minute_of_hour in {onset.minute for onset in (*first_onsets, *second_onsets)}
    }
    tolerance_offsets = [
        timedelta(minutes=offset)
        for offset in range(-config.onset_tolerance_minutes, config.onset_tolerance_minutes + 1)
    ]
    # The estimate depends on which slice's onsets are held fixed. Take the larger one,
    # which makes a pair harder to call shared.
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
    onsets: list[datetime],
    other_onsets: list[datetime],
    tolerance_offsets: list[timedelta],
    joint_coverage: HourlyCoverage,
    observed_hours_by_minute_of_hour: Mapping[int, int],
) -> float:
    """How many of `onsets` would have one of `other_onsets` within the tolerance if the
    two slices were unrelated.

    Unrelated means the other slice keeps its onsets at the same minutes of the hour,
    but in hours that have nothing to do with `onsets`. Then the chance of it having an
    onset at a given minute is its onsets at that minute of the hour, divided by the
    hours observed at that minute of the hour. For each of `onsets`, add up that chance
    over the observed minutes within the tolerance, to at most 1 because an onset is
    matched at most once.
    """
    other_onsets_by_minute_of_hour = Counter(onset.minute for onset in other_onsets)

    def chance_of_other_onset_at(minute: datetime) -> float:
        other_onsets_at_minute = other_onsets_by_minute_of_hour[minute.minute]
        if not other_onsets_at_minute or not _observed_at(joint_coverage, minute):
            return 0.0
        return other_onsets_at_minute / observed_hours_by_minute_of_hour[minute.minute]

    # Datetime offsets carry the window across hour boundaries; each neighbor uses the
    # observed hours of its own minute of the hour.
    return sum(
        min(1.0, sum(chance_of_other_onset_at(onset + offset) for offset in tolerance_offsets))
        for onset in onsets
    )
