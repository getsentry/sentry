from __future__ import annotations

import statistics
import zlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from sentry.outage_detector.keys import bucket_start, volume_key
from sentry.outage_detector.settings import ClassSettings
from sentry.outage_detector.store import Client
from sentry.utils import json
from sentry.utils.redis import load_redis_script

RECENT_SLOT_SECONDS = 5 * 60
OLD_SLOT_SECONDS = 60 * 60
RECENT_SECONDS = 24 * 60 * 60
# Redis only adds integers, so squared failing shares are stored in billionths. Even if every
# window had 100k orgs all failing, 8 days of 30-second windows stays under 2**63.
SHARE_SQ_SCALE = 10**9

_TOTALS = ("total:windows", "total:active", "total:failing", "total:share_sq")
_FIRST = "first"
# Start of the first window recorded, usable or not.
_SEEN = "seen"
_COMPACTED = "compacted"
# A level shift moves the old baseline's fields under this prefix, so we can put them
# back if the shift ends.
_STASH = "stash:"
_STASH_HEALTHY = "stash:healthy"
_STASH_AT = "stash:at"
_STASH_FIELDS = (
    "stash:total:windows",
    "stash:total:active",
    "stash:total:failing",
    _STASH_HEALTHY,
    _STASH_AT,
)
_LAST_WINDOW = "last_window"
# Windows, active and failing orgs for each hour of the day (UTC), as of the last compaction.
_HOURS = "hours"
_HOUR_FIELDS = ("windows", "active", "failing")

hash_move_fields = load_redis_script("utils/hash_move_fields.lua")


def baseline_key(window_seconds: int, client_class: str, dependency: str) -> str:
    return f"outage-detector-baseline:{window_seconds}:{client_class}:{dependency}"


def active_orgs_key(window_seconds: int, client_class: str, dependency: str) -> str:
    return f"outage-detector-active-orgs:{window_seconds}:{client_class}:{dependency}"


@dataclass(frozen=True)
class Baseline:
    """A dependency's failing and active orgs, summed over the usable windows we kept."""

    windows: int
    active: int
    failing: int
    # Start of the first usable window.
    first: int | None
    compacted_at: int | None
    # Active orgs in the dependency's recent windows outside outages, newest first.
    recent_active: tuple[int, ...] = ()
    # The last window recorded for the dependency, usable or not.
    last_window: int | None = None
    # Sum of each window's failing share squared times its active orgs, times SHARE_SQ_SCALE.
    share_sq: int = 0
    seen: int | None = None
    # The baseline from before a level shift as (windows, active, failing), how many windows in
    # a row have been healthy against it, and when we stashed it.
    stash: tuple[int, int, int] | None = None
    stash_healthy: int = 0
    stash_at: int | None = None

    @property
    def stash_share(self) -> float | None:
        if self.stash is None or not self.stash[1]:
            return None
        return self.stash[2] / self.stash[1]

    @property
    def failing_share(self) -> float:
        return self.failing / self.active if self.active else 0.0

    @property
    def dispersion(self) -> float | None:
        """How much the failing share varies between windows, divided by what a binomial would give.

        It assumes every window has the mean active orgs, so it's rough when that swings a lot.
        """
        p = self.failing_share
        if self.windows < 2 or not 0 < p < 1:
            return None
        # Weight each window's share by its active orgs, like p is, or this can go negative.
        variance = max(self.share_sq / SHARE_SQ_SCALE / self.active - p * p, 0.0)
        return variance / (p * (1 - p) * self.windows / self.active)

    @property
    def recent_active_orgs(self) -> float | None:
        return statistics.median(self.recent_active) if self.recent_active else None

    def warmed_up(self, now: float, settings: ClassSettings) -> bool:
        return (
            self.first is not None
            and now - self.first >= settings.baseline_min_hours * 3600
            and self.windows >= settings.baseline_min_windows
        )

    def excludes_high_shares(self, now: float, settings: ClassSettings) -> bool:
        """Whether a baseline that's still warming up leaves out windows with a high failing share.

        Only for baseline_min_hours after we first see the dependency, so one that always fails
        that much still warms up.
        """
        return self.windows < settings.baseline_min_windows and (
            self.seen is None or now - self.seen < settings.baseline_min_hours * 3600
        )

    def needs_compaction(self, now: float, dependency: str) -> bool:
        """Due once an hour, offset per dependency so they don't all compact in the same window."""
        if self.compacted_at is None:
            return True
        offset = zlib.crc32(dependency.encode()) % OLD_SLOT_SECONDS
        return (now + offset) // OLD_SLOT_SECONDS > (self.compacted_at + offset) // OLD_SLOT_SECONDS


def read_baselines(
    client: Client,
    window_seconds: int,
    client_class: str,
    dependencies: Sequence[str],
    settings: ClassSettings,
) -> list[Baseline]:
    pipeline = client.pipeline(transaction=False)
    for dependency in dependencies:
        pipeline.hmget(
            baseline_key(window_seconds, client_class, dependency),
            [*_TOTALS, _FIRST, _COMPACTED, _LAST_WINDOW, _SEEN, *_STASH_FIELDS],
        )
        pipeline.lrange(
            active_orgs_key(window_seconds, client_class, dependency),
            0,
            settings.active_orgs_windows - 1,
        )
    results = pipeline.execute()
    baselines = []
    for values, recent in zip(results[::2], results[1::2]):
        windows, active, failing, share_sq, first, compacted, last, seen = values[:8]
        s_windows, s_active, s_failing, s_healthy, s_at = values[8:]
        baselines.append(
            Baseline(
                windows=int(windows or 0),
                active=int(active or 0),
                failing=int(failing or 0),
                first=int(first) if first is not None else None,
                compacted_at=int(compacted) if compacted is not None else None,
                recent_active=tuple(int(count) for count in recent),
                last_window=int(last) if last is not None else None,
                share_sq=int(share_sq or 0),
                seen=int(seen) if seen is not None else None,
                stash=(
                    (int(s_windows), int(s_active or 0), int(s_failing or 0))
                    if s_windows is not None
                    else None
                ),
                stash_healthy=int(s_healthy or 0),
                stash_at=int(s_at) if s_at is not None else None,
            )
        )
    return baselines


@dataclass(frozen=True)
class WindowRecord:
    dependency: str
    active: int
    failing: int
    # Usable windows feed the baseline.
    usable: bool
    # Orgs whose calls hang drop out of an outage's windows, so leave those windows out of the
    # recent active orgs.
    in_outage: bool = False
    # Active orgs with the chronic ones, for the recent active orgs. None means the same as active.
    all_active: int | None = None


def record_windows(
    client: Client,
    window_seconds: int,
    client_class: str,
    bucket: int,
    records: Sequence[WindowRecord],
    settings: ClassSettings,
) -> None:
    slot = bucket - bucket % RECENT_SLOT_SECONDS
    pipeline = client.pipeline(transaction=False)
    for record in records:
        if not record.in_outage:
            key = active_orgs_key(window_seconds, client_class, record.dependency)
            pipeline.lpush(key, record.active if record.all_active is None else record.all_active)
            pipeline.ltrim(key, 0, settings.active_orgs_windows - 1)
            pipeline.expire(key, RECENT_SECONDS)
        key = baseline_key(window_seconds, client_class, record.dependency)
        # So a retry of this window can skip what's already recorded.
        pipeline.hset(key, _LAST_WINDOW, bucket)
        pipeline.hsetnx(key, _SEEN, bucket)
        if record.usable:
            share_sq = record.failing**2 / record.active if record.active else 0.0
            for name, value in (
                ("windows", 1),
                ("active", record.active),
                ("failing", record.failing),
                ("share_sq", round(share_sq * SHARE_SQ_SCALE)),
            ):
                pipeline.hincrby(key, f"{slot}:{name}", value)
                pipeline.hincrby(key, f"total:{name}", value)
            pipeline.hsetnx(key, _FIRST, bucket)
        pipeline.expire(key, (settings.baseline_max_days + 1) * 24 * 60 * 60)
    pipeline.execute()


def _slots(fields: Mapping[str, str]) -> dict[tuple[int, str], int]:
    slots = {}
    for field, value in fields.items():
        slot, _, name = field.partition(":")
        if slot.isdecimal():
            slots[(int(slot), name)] = int(value)
    return slots


def compact_baselines(client: Client, keys: Sequence[str], now: float, max_days: int) -> None:
    """Fold 5-minute slots older than a day into hourly ones, and drop slots past max_days.

    Also store the kept slots' totals for each hour of the day.
    """
    pipeline = client.pipeline(transaction=False)
    for key in keys:
        pipeline.hgetall(key)
    hashes = pipeline.execute()

    pipeline = client.pipeline(transaction=False)
    for key, fields in zip(keys, hashes):
        moves: list[str | int] = []
        hours = [[0] * len(_HOUR_FIELDS) for _ in range(24)]
        for (slot, name), value in _slots(fields).items():
            if slot < now - max_days * 24 * 60 * 60:
                moves += [f"{slot}:{name}", f"total:{name}", -1]
                continue
            if slot < now - RECENT_SECONDS and slot % OLD_SLOT_SECONDS:
                moves += [f"{slot}:{name}", f"{slot - slot % OLD_SLOT_SECONDS}:{name}", 1]
            if name in _HOUR_FIELDS:
                hours[slot % RECENT_SECONDS // OLD_SLOT_SECONDS][_HOUR_FIELDS.index(name)] += value
        if moves:
            hash_move_fields([key], moves, client)
        pipeline.hmset(key, {_COMPACTED: int(now), _HOURS: json.dumps(hours)})
    pipeline.execute()


def delete_baseline_since(client: Client, key: str, since: int) -> None:
    """Delete what was recorded from `since` on, so an outage doesn't raise the baseline."""
    first_slot = since - since % RECENT_SLOT_SECONDS
    moves: list[str | int] = []
    for slot, name in _slots(client.hgetall(key)):
        if slot >= first_slot:
            moves += [f"{slot}:{name}", f"total:{name}", -1]
    if moves:
        hash_move_fields([key], moves, client)


_KEPT_THROUGH_SHIFT = (_LAST_WINDOW, _FIRST, _SEEN)


def stash_baseline(client: Client, key: str, bucket: int) -> None:
    """Move the baseline aside and start it over, keeping when it was first recorded."""
    everything = client.hgetall(key)
    fields = {
        f: v
        for f, v in everything.items()
        if not f.startswith(_STASH) and f not in _KEPT_THROUGH_SHIFT
    }
    if not fields:
        return
    stash: dict[str | bytes, bytes | float | int | str] = {
        f"{_STASH}{f}": v for f, v in fields.items()
    }
    stash[_STASH_AT] = bucket
    pipeline = client.pipeline(transaction=False)
    pipeline.hdel(key, *(f for f in everything if f not in _KEPT_THROUGH_SHIFT))
    pipeline.hmset(key, stash)
    pipeline.execute()


def restore_baseline(client: Client, key: str) -> None:
    """Put back the baseline from before a level shift, dropping what was learned since."""
    fields = client.hgetall(key)
    stashed = {
        f[len(_STASH) :]: v
        for f, v in fields.items()
        if f.startswith(_STASH) and f not in (_STASH_HEALTHY, _STASH_AT)
    }
    current = [f for f in fields if f not in _KEPT_THROUGH_SHIFT]
    pipeline = client.pipeline(transaction=False)
    if current:
        pipeline.hdel(key, *current)
    if stashed:
        pipeline.hmset(key, stashed)
    pipeline.execute()


def drop_stash(client: Client, key: str) -> None:
    stashed = [f for f in client.hkeys(key) if f.startswith(_STASH)]
    if stashed:
        client.hdel(key, *stashed)


def count_stash_healthy(client: Client, healthy: Mapping[str, bool]) -> None:
    """Count each stashed baseline's healthy windows in a row, by baseline key."""
    pipeline = client.pipeline(transaction=False)
    for key, is_healthy in healthy.items():
        if is_healthy:
            pipeline.hincrby(key, _STASH_HEALTHY, 1)
        else:
            pipeline.hset(key, _STASH_HEALTHY, 0)
    pipeline.execute()


def recent_volume(
    client: Client, window_seconds: int, client_class: str, bucket: int, settings: ClassSettings
) -> float | None:
    """Median volume of the windows that started at least ready_max_wait before this one.

    Their volumes are final by now. Returns None if they're all empty.
    """
    last = bucket_start(bucket - settings.ready_max_wait, window_seconds)
    pipeline = client.pipeline(transaction=False)
    for i in range(settings.ready_volume_windows):
        pipeline.get(volume_key(window_seconds, client_class, last - i * window_seconds))
    volumes = [int(volume) for volume in pipeline.execute() if volume]
    return statistics.median(volumes) if volumes else None


def day_failing_shares(client: Client, keys: Sequence[str], now: float) -> list[float | None]:
    """Each baseline's failing share over the last day's usable windows, or None if it has none."""
    first = bucket_start(now - RECENT_SECONDS, RECENT_SLOT_SECONDS)
    fields = [
        f"{slot}:{name}"
        for slot in range(first, int(now) + 1, RECENT_SLOT_SECONDS)
        for name in ("active", "failing")
    ]
    pipeline = client.pipeline(transaction=False)
    for key in keys:
        pipeline.hmget(key, fields)
    shares: list[float | None] = []
    for values in pipeline.execute():
        active = sum(int(value) for value in values[0::2] if value)
        failing = sum(int(value) for value in values[1::2] if value)
        shares.append(failing / active if active else None)
    return shares


def same_hour_counts(
    client: Client, keys: Sequence[str], bucket: int
) -> list[tuple[int, int, int] | None]:
    """Each baseline's windows, active and failing orgs within an hour of the window's hour of day.

    Returns None for a baseline that hasn't been compacted or has no active orgs then.
    """
    hour = bucket % RECENT_SECONDS // OLD_SLOT_SECONDS
    pipeline = client.pipeline(transaction=False)
    for key in keys:
        pipeline.hget(key, _HOURS)
    counts: list[tuple[int, int, int] | None] = []
    for raw in pipeline.execute():
        if raw is None:
            counts.append(None)
            continue
        hours = json.loads(raw)
        near = [hours[(hour + offset) % 24] for offset in (-1, 0, 1)]
        windows, active, failing = (sum(values) for values in zip(*near))
        counts.append((windows, active, failing) if active else None)
    return counts
