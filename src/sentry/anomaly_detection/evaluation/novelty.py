"""Judge whether an episode is unusual for its series, by size or by duration.

An episode is routine when similar episodes happen often on its series, and unusual otherwise.
How often they happen is estimated from the series' own recent history together with its peers
(see NoveltyKind and NoveltyConfig). Routine episodes are recorded as well as unusual ones so the
estimate keeps learning, and the live episode is kept so its final size and duration are learned
too.

For the statistically inclined: the episode rate has a Gamma posterior whose shape is the
series' similar count plus pooled_rate times peer_weight_days, and whose rate parameter is the
series' observed days plus peer_weight_days. An episode is routine when the posterior probability
that the rate is at least 1 / max_days_between_similar reaches routine_confidence.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import NamedTuple

from sentry.anomaly_detection.contracts import (
    Episode,
    Hour,
    Metric,
    Minute,
    SeriesKey,
    Signal,
    Size,
    first_minute,
    hour_of,
)
from sentry.anomaly_detection.evaluation.distributions import gamma_sf

DAY = 86400.0
_MINUTE = timedelta(minutes=1)
_NEVER = Minute(datetime.min.replace(tzinfo=UTC))

# One bit per minute keeps a full hour of observations in a single JSON-safe integer.
HourlyCoverage = dict[Hour, int]


class NoveltyKind(NamedTuple):
    """A series' peers: every other tracked series with the same signal and metric.

    For example, the p95 duration of the /checkout endpoint has the p95 duration of every other
    tracked endpoint as its peers. A series with little history of its own starts from how often
    its peers have similar episodes (Verdict.pooled_rate).
    """

    signal: Signal
    metric: Metric

    def __str__(self) -> str:
        return f"{self.signal}|{self.metric}"


@dataclass(frozen=True)
class NoveltyConfig:
    """Settings for deciding whether an episode is routine or unusual for its series.

    An episode is routine when similar episodes happen often on its series: at least once every
    max_days_between_similar days, with at least routine_confidence certainty. Otherwise it is
    unusual. Similar means moving in the same direction (up or down) and at least as big (or as
    long) as the episode divided by comparable.

    How often similar episodes happen is estimated from two sources:
    - The series' own history: its similar episodes in the last lookback_days, divided by the
      days it was actually observed.
    - Its peers (see NoveltyKind): how often they had similar episodes, pooled into one rate.
      This gives a new series a sensible starting point, and counts as much as peer_weight_days
      of the series' own data.

    A series with little history leans on its peers, and its own history takes over as it
    builds up. Little history also means less certainty, so a new series needs more evidence
    before its episodes count as routine.
    """

    # How far back, in days, episodes and observations are kept and counted. Older ones are
    # dropped.
    lookback_days: float = 14.0
    # How much the peers' pooled rate counts, as days of the series' own observation. At 2, a
    # series observed for 2 days weighs its own history and its peers equally; after 10 days,
    # its own history counts five times as much.
    peer_weight_days: float = 2.0
    # How far apart similar episodes can be and still be routine. At 3, an endpoint that slows
    # down 2x every day is routine, and one that does so once a week is unusual.
    max_days_between_similar: float = 3.0
    # How sure, from 0 to 1, the model must be that similar episodes are no more than
    # max_days_between_similar apart before it calls an episode routine. Higher means fewer
    # episodes are called routine.
    routine_confidence: float = 0.8
    # Which past episodes count as similar: those in the same direction and at least this
    # episode's size (or duration) divided by this ratio. Bigger ones count too. At 1.5, past
    # episodes of 2x and up count as similar to a 3x episode, but 2x drops do not.
    comparable: float = 1.5
    # Assumed similar episodes per day before any peer has data. It counts as one extra day of
    # peer data in the pooled rate, so it fades as peers are observed. Big or long episodes are
    # assumed to be rarer and get proportionally less; see base_size and base_minutes.
    default_episodes_per_day: float = 0.25
    # The most similar episodes per observed day that any one peer can add to the pooled rate,
    # so a single flapping series cannot make every episode of its kind look routine.
    peer_cap_per_day: float = 2.0
    # Episodes whose similarity cutoff (size / comparable) is at most this size get the full
    # default_episodes_per_day. Bigger ones get proportionally less: a 3x episode has a cutoff
    # of 2x, so it gets 1.5 / 2 = 0.75 of the default.
    base_size: Size = Size(1.5)
    # The same as base_size, for duration: episodes whose similarity cutoff
    # (minutes / comparable) is at most this many minutes get the full default, and longer ones
    # proportionally less.
    base_minutes: float = 30.0


@dataclass(frozen=True)
class Verdict:
    """Whether an episode is unusual for its series, and the numbers behind the call."""

    # True when routine_probability is below NoveltyConfig.routine_confidence: the model is not
    # sure enough that similar episodes are no more than max_days_between_similar apart.
    unusual: bool
    # How big the episode is, as a multiple of normal in either direction: 3 for 3x above or
    # 3x below (see size_of).
    size: Size
    # The model's best estimate of how many days pass between similar episodes on this series;
    # inf when there is no evidence of any.
    days_between_similar: float
    # Similar episodes this series had in the lookback window, not counting this one.
    similar: int
    # How much of the lookback window this series was actually observed, in days. Minutes
    # without data are left out, so this can be less than the series' age.
    observed_days: float
    # How often the series' peers (see NoveltyKind) had similar episodes, in episodes per day,
    # blended with NoveltyConfig.default_episodes_per_day. It is the starting point for a series
    # with little history of its own, and matters less as the series builds up history.
    pooled_rate: float
    # The series' peer group.
    kind: NoveltyKind
    # How likely, from 0 to 1, it is that similar episodes on this series are no more than
    # max_days_between_similar apart; 0 when there is no evidence of any.
    routine_probability: float = 0.0
    # How long the episode had lasted, for verdicts on duration (Novelty.judge_duration); None
    # for verdicts on size.
    lasting_minutes: float | None = None

    def text(self) -> str:
        basis = (
            f"{self.similar} similar in {self.observed_days:.1f} days of this series' history"
            if self.observed_days >= 0.5
            else "mostly similar series, little history of its own yet"
        )
        what = (
            "this big"
            if self.lasting_minutes is None
            else f"lasting {_minutes(self.lasting_minutes)}+"
        )
        label = "unusual" if self.unusual else "normal"
        every = _days(self.days_between_similar)
        return f"{label} here: episodes {what} happen about once every {every} ({basis})"


@dataclass
class NoveltyState:
    """Recorded episodes and observed minutes per series, within the rolling horizon."""

    history: dict[SeriesKey, list[Episode]] = field(default_factory=dict)
    coverage: dict[SeriesKey, HourlyCoverage] = field(default_factory=dict)
    # The start of a series' earliest episode left after cap_history dropped older ones. Its
    # observed minutes before then are not counted, because their episodes are gone.
    complete_since: dict[SeriesKey, Minute] = field(default_factory=dict)


class Novelty:
    def __init__(self, cfg: NoveltyConfig | None = None, state: NoveltyState | None = None):
        self.cfg = cfg or NoveltyConfig()
        self.state = state or NoveltyState()

    def observe(self, key: SeriesKey, minute: Minute) -> None:
        hour = hour_of(minute)
        hours = self.state.coverage.setdefault(key, {})
        hours[hour] = hours.get(hour, 0) | (1 << minute.minute)

    def observed_duration(self, episode: Episode, now: Minute) -> int:
        end = min(episode.ended_at, now) if episode.ended_at is not None else now
        return self._covered_minutes(episode.series_key, episode.start, end)

    def judge(self, episode: Episode, size: Size, t: Minute) -> Verdict:
        cfg = self.cfg
        cutoff = size / cfg.comparable
        default_rate = cfg.default_episodes_per_day
        if float(cutoff) > 0:
            default_rate *= min(1.0, cfg.base_size / cutoff)
        is_up = episode.peak_ratio >= 1
        return self._judge(
            episode,
            t,
            lambda record: (record.peak_ratio >= 1) == is_up
            and size_of(record.peak_ratio) >= cutoff,
            default_rate,
            size,
        )

    def judge_duration(self, episode: Episode, minutes: float, t: Minute) -> Verdict:
        """Rejudge an episode that may be routine in size but has lasted unusually long."""
        cfg = self.cfg
        cutoff = minutes / cfg.comparable
        default_rate = cfg.default_episodes_per_day
        if cutoff > 0:
            default_rate *= min(1.0, cfg.base_minutes / cutoff)
        is_up = episode.peak_ratio >= 1
        return self._judge(
            episode,
            t,
            lambda record: (record.peak_ratio >= 1) == is_up
            and self.observed_duration(record, t) >= cutoff,
            default_rate,
            size_of(episode.peak_ratio),
            lasting_minutes=minutes,
        )

    def refresh(self, episode: Episode) -> None:
        """Hold `episode` in place of an earlier snapshot of it in the history."""
        history = self.state.history.get(episode.series_key)
        if history:
            key = episode.key
            history[:] = [episode if record.key == key else record for record in history]

    def record(self, episode: Episode) -> None:
        self.state.history.setdefault(episode.series_key, []).append(episode)

    def prune(self, t: Minute) -> None:
        """Drop episodes and observations outside the rolling history horizon."""
        state = self.state
        horizon = t - timedelta(days=self.cfg.lookback_days)
        for key in list(state.history):
            within_horizon = [record for record in state.history[key] if record.start >= horizon]
            if within_horizon:
                state.history[key] = within_horizon
            else:
                del state.history[key]
        first_hour = hour_of(horizon)
        for key, hours in list(state.coverage.items()):
            for hour in list(hours):
                if hour < first_hour:
                    del hours[hour]
            if not hours:
                del state.coverage[key]
        for key, since in list(state.complete_since.items()):
            if since <= horizon or key not in state.history:
                del state.complete_since[key]

    def cap_history(self, max_records: int) -> None:
        """Keep each series' latest episodes, remembering where its history is complete."""
        for key, records in self.state.history.items():
            if len(records) > max_records:
                del records[:-max_records]
                self.state.complete_since[key] = records[0].start

    def keys(self) -> set[SeriesKey]:
        return self.state.coverage.keys() | self.state.history.keys()

    def last_seen(self, key: SeriesKey) -> Minute:
        """The latest observed minute or recorded episode start of a series."""
        latest_observation = _NEVER
        if hours := self.state.coverage.get(key):
            latest_hour = max(hours)
            latest_observation = Minute(
                latest_hour + (hours[latest_hour].bit_length() - 1) * _MINUTE
            )
        latest_episode = max(
            (record.start for record in self.state.history.get(key, ())), default=_NEVER
        )
        return max(latest_observation, latest_episode)

    def forget(self, keys: Iterable[SeriesKey]) -> None:
        state = self.state
        for key in keys:
            state.history.pop(key, None)
            state.coverage.pop(key, None)
            state.complete_since.pop(key, None)

    def _judge(
        self,
        episode: Episode,
        t: Minute,
        similar: Callable[[Episode], bool],
        default_rate: float,
        size: Size,
        lasting_minutes: float | None = None,
    ) -> Verdict:
        cfg, key = self.cfg, episode.series_key
        kind = kind_of(key)
        horizon = t - timedelta(days=cfg.lookback_days)
        own_key = episode.key
        similar_count = sum(
            1
            for record in self.state.history.get(key, [])
            if record.key != own_key and record.start >= horizon and similar(record)
        )
        observed_days = self._observed_days(key, t)
        pooled_rate = self._pooled_rate(kind, similar, default_rate, t, horizon, exclude=key)
        # Blend the series' own count with its peers' pooled rate, the peers counting as
        # peer_weight_days of observation. shape and rate_param describe how likely each possible
        # episode rate is (a Gamma distribution): more observed days make it more certain.
        shape = similar_count + cfg.peer_weight_days * pooled_rate
        rate_param = observed_days + cfg.peer_weight_days
        mean_rate = shape / rate_param
        routine_probability = (
            gamma_sf(shape, rate_param / cfg.max_days_between_similar) if shape > 0 else 0.0
        )
        return Verdict(
            unusual=routine_probability < cfg.routine_confidence,
            size=size,
            days_between_similar=1 / mean_rate if mean_rate > 0 else float("inf"),
            similar=similar_count,
            observed_days=observed_days,
            pooled_rate=pooled_rate,
            kind=kind,
            routine_probability=routine_probability,
            lasting_minutes=lasting_minutes,
        )

    def _observed_days(self, key: SeriesKey, now: Minute) -> float:
        """Days `key` was observed in the lookback window while its recorded history is complete.

        Coverage before `complete_since` is skipped: counting it without the episodes that
        cap_history dropped would understate how often the series has episodes.
        """
        start = max(
            now - timedelta(days=self.cfg.lookback_days),
            self.state.complete_since.get(key, _NEVER),
        )
        return self._covered_minutes(key, start, now) / (DAY / 60)

    def _covered_minutes(self, key: SeriesKey, start: Minute, end: Minute) -> int:
        return sum(
            mask.bit_count()
            for _, mask in coverage_between(self.state.coverage.get(key, {}), start, end)
        )

    def _pooled_rate(
        self,
        kind: NoveltyKind,
        similar: Callable[[Episode], bool],
        default_rate: float,
        t: Minute,
        horizon: Minute,
        exclude: SeriesKey,
    ) -> float:
        count, days = 0.0, 0.0
        for key in sorted(self.state.coverage):
            if key == exclude or kind_of(key) != kind:
                continue
            observed_days = self._observed_days(key, t)
            if observed_days <= 0:
                continue
            hits = sum(
                1
                for record in self.state.history.get(key, [])
                if record.start >= horizon and similar(record)
            )
            count += min(hits, self.cfg.peer_cap_per_day * observed_days)
            days += observed_days
        # The default rate counts as one extra day of peer data, and each peer's share is capped.
        return (count + default_rate) / (days + 1.0)


_POD = re.compile(r"-[0-9a-f]{8,10}-[0-9a-z]{5}$")
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_HEX = re.compile(r"(?<![0-9a-z])[0-9a-f]{12,}(?![0-9a-z])")


def mask_dim(v: str) -> str:
    """Mask ephemeral pod suffixes, UUIDs, and long hex IDs in correlation labels."""
    v = _POD.sub("-*", v)
    v = _UUID.sub("*", v)
    return _HEX.sub("*", v)


def kind_of(key: SeriesKey) -> NoveltyKind:
    return NoveltyKind(key.signal, key.metric)


def size_of(ratio: float) -> Size:
    """A change's size in either direction: 3x up and 3x down are both 3."""
    if not ratio or ratio <= 0:
        return Size(1.0)
    return Size(max(ratio, 1 / ratio))


def coverage_between(
    hours: HourlyCoverage, start: Minute, end: Minute
) -> Iterator[tuple[Hour, int]]:
    """Yield observed-minute masks clipped to the minute-aligned interval [start, end)."""
    if start >= end:
        return
    first_hour = hour_of(start)
    last_hour = hour_of(end - _MINUTE)
    for hour, mask in hours.items():
        if not first_hour <= hour <= last_hour:
            continue
        if hour == first_hour:
            mask &= ~((1 << start.minute) - 1)
        if hour == last_hour:
            minute_count = int((end - first_minute(hour)) / _MINUTE)
            mask &= (1 << minute_count) - 1
        if mask:
            yield hour, mask


def _minutes(m: float) -> str:
    return f"{m / 60:.0f}h" if m >= 120 else f"{m:.0f}m"


def _days(d: float) -> str:
    if d > 365:
        return "year+"
    if d >= 2:
        return f"{d:.0f} days"
    if d >= 1:
        return "day"
    return f"{d * 24:.0f} hours"
