import zlib

import pytest

from sentry.outage_detector.history import (
    Baseline,
    WindowRecord,
    baseline_key,
    compact_baselines,
    count_stash_healthy,
    day_failing_shares,
    delete_baseline_since,
    drop_stash,
    hash_move_fields,
    read_baselines,
    recent_volume,
    record_windows,
    restore_baseline,
    same_hour_counts,
    stash_baseline,
)
from sentry.outage_detector.keys import volume_key
from sentry.outage_detector.settings import ClassSettings
from sentry.outage_detector.store import Client
from sentry.utils import redis

DAY = 24 * 60 * 60
# Midnight, so slots line up with hours.
NOW = 1700006400
KEY = baseline_key(30, "backend", "stripe")
SETTINGS = ClassSettings(active_orgs_windows=3, baseline_min_hours=1, baseline_min_windows=2)


@pytest.fixture(params=["default", "cluster"])
def client(request: pytest.FixtureRequest) -> Client:
    return redis.redis_clusters.get(request.param)


def record(client: Client, bucket: int, active: int, failing: int, usable: bool = True) -> None:
    records = [WindowRecord("stripe", active, failing, usable)]
    record_windows(client, 30, "backend", bucket, records, SETTINGS)


def read(client: Client) -> Baseline:
    return read_baselines(client, 30, "backend", ["stripe"], SETTINGS)[0]


def test_baseline_shares_and_warm_up(client: Client) -> None:
    assert read(client) == Baseline(windows=0, active=0, failing=0, first=None, compacted_at=None)
    assert read(client).recent_active_orgs is None
    assert not read(client).warmed_up(NOW, SETTINGS)

    record(client, NOW - 3600, active=100, failing=1)
    assert not read(client).warmed_up(NOW, SETTINGS)
    record(client, NOW - 3570, active=100, failing=3)

    baseline = read(client)
    assert baseline == Baseline(
        windows=2,
        active=200,
        failing=4,
        first=NOW - 3600,
        compacted_at=None,
        recent_active=(100, 100),
        last_window=NOW - 3570,
        share_sq=100_000_000,
        seen=NOW - 3600,
    )
    assert baseline.failing_share == 0.02
    # Shares of 1% and 3% vary half as much as a binomial with 100 orgs at 2%.
    assert baseline.dispersion == pytest.approx((0.0005 - 0.0004) / (0.02 * 0.98 / 100))
    assert baseline.warmed_up(NOW, SETTINGS)
    assert not baseline.warmed_up(NOW - 1, SETTINGS)


def test_dispersion_weights_windows_by_active_orgs(client: Client) -> None:
    record(client, NOW - 60, active=100, failing=1)
    record(client, NOW - 30, active=200, failing=4)

    p = 5 / 300
    variance = (1 / 100 + 16 / 200) / 300 - p * p
    assert read(client).dispersion == pytest.approx(variance / (p * (1 - p) * 2 / 300))


def test_dispersion_is_zero_for_the_same_share_in_windows_of_different_sizes(
    client: Client,
) -> None:
    record(client, NOW - 60, active=100, failing=1)
    record(client, NOW - 30, active=400, failing=4)

    assert read(client).dispersion == pytest.approx(0, abs=1e-9)


def test_recent_active_orgs_is_the_median_of_recent_windows(client: Client) -> None:
    # Windows that can't feed the baseline still count, so a quiet night sets the median.
    for active in (1000, 10, 500, 400):
        record(client, NOW, active=active, failing=0, usable=active < 1000)
    record(client, NOW, active=600, failing=0, usable=False)

    baseline = read(client)
    assert baseline.recent_active == (600, 400, 500)
    assert baseline.recent_active_orgs == 500
    assert baseline.windows == 3
    assert baseline.last_window == NOW


def test_outage_windows_dont_feed_the_recent_active_orgs(client: Client) -> None:
    record(client, NOW - 30, active=500, failing=0)
    records = [WindowRecord("stripe", 50, 40, usable=False, in_outage=True)]
    record_windows(client, 30, "backend", NOW, records, SETTINGS)

    baseline = read(client)
    assert baseline.recent_active == (500,)
    assert baseline.last_window == NOW


def test_compact_folds_old_slots_into_hours_and_drops_expired_ones(client: Client) -> None:
    record(client, NOW - 8 * DAY, active=50, failing=50)
    for offset in (0, 300, 600):
        record(client, NOW - 2 * DAY + offset, active=10, failing=1)
    record(client, NOW - 600, active=10, failing=1)
    assert read(client).needs_compaction(NOW, "stripe")

    compact_baselines(client, [KEY, baseline_key(30, "backend", "openai")], NOW, max_days=7)

    fields = client.hgetall(KEY)
    hour = NOW - 2 * DAY
    assert {k for k in fields if k[0].isdigit()} == {
        f"{slot}:{name}"
        for slot in (hour, NOW - 600)
        for name in ("windows", "active", "failing", "share_sq")
    }
    assert fields[f"{hour}:active"] == "30"
    # Totals drop what expired but keep what was folded.
    baseline = read(client)
    assert (baseline.windows, baseline.active, baseline.failing) == (4, 40, 4)
    assert baseline.first == NOW - 8 * DAY
    # The slots at midnight and 23:50 count toward each other's hour, and the expired one doesn't.
    assert same_hour_counts(client, [KEY], NOW + 300) == [(4, 40, 4)]
    assert same_hour_counts(client, [KEY], NOW - 2 * 3600) == [(1, 10, 1)]
    other = baseline_key(30, "backend", "anthropic")
    assert same_hour_counts(client, [KEY, other], NOW + 12 * 3600) == [None, None]
    # Each dependency is due once an hour, at its own offset.
    due = NOW + 3600 - zlib.crc32(b"stripe") % 3600
    assert not baseline.needs_compaction(due - 1, "stripe")
    assert baseline.needs_compaction(due, "stripe")


def test_delete_since_drops_recent_slots_from_totals(client: Client) -> None:
    record(client, NOW - 3600, active=100, failing=1)
    record(client, NOW - 600, active=100, failing=40)
    record(client, NOW - 570, active=100, failing=60)

    # `since` is mid-slot, but the whole slot goes.
    delete_baseline_since(client, KEY, NOW - 570)

    baseline = read(client)
    assert (baseline.windows, baseline.active, baseline.failing) == (1, 100, 1)


def test_a_retried_move_changes_nothing(client: Client) -> None:
    record(client, NOW - 8 * DAY, active=50, failing=0)
    record(client, NOW - 2 * DAY + 300, active=10, failing=1)
    record(client, NOW - 600, active=10, failing=1)
    hour = NOW - 2 * DAY

    # A lost reply makes the client send the same script call again.
    for _ in range(2):
        hash_move_fields(
            [KEY],
            [f"{NOW - 8 * DAY}:active", "total:active", -1]
            + [f"{NOW - 8 * DAY}:failing", "total:failing", -1],
            client,
        )
        hash_move_fields([KEY], [f"{hour + 300}:active", f"{hour}:active", 1], client)

    fields = client.hgetall(KEY)
    assert fields["total:active"] == "20"
    assert fields["total:failing"] == "2"
    assert fields[f"{hour}:active"] == "10"
    assert f"{hour + 300}:active" not in fields


def test_a_warming_baseline_leaves_out_high_shares_until_min_hours(client: Client) -> None:
    record(client, NOW - 3600, active=100, failing=50, usable=False)
    baseline = read(client)
    assert (baseline.first, baseline.seen) == (None, NOW - 3600)
    assert baseline.excludes_high_shares(NOW - 1, SETTINGS)
    assert not baseline.excludes_high_shares(NOW, SETTINGS)

    record(client, NOW - 60, active=100, failing=1)
    record(client, NOW - 30, active=100, failing=1)
    assert not read(client).excludes_high_shares(NOW - 1, SETTINGS)


def test_stash_and_restore_a_baseline(client: Client) -> None:
    record(client, NOW - 3600, active=100, failing=1)
    record(client, NOW - 3570, active=100, failing=3)
    stash_baseline(client, KEY, NOW - 600)

    shifted = read(client)
    assert (shifted.windows, shifted.active, shifted.failing) == (0, 0, 0)
    assert (shifted.first, shifted.seen, shifted.last_window) == (
        NOW - 3600,
        NOW - 3600,
        NOW - 3570,
    )
    assert shifted.stash == (2, 200, 4)
    assert shifted.stash_share == 0.02
    assert shifted.stash_at == NOW - 600

    record(client, NOW - 540, active=100, failing=30)
    count_stash_healthy(client, {KEY: True})
    count_stash_healthy(client, {KEY: True})
    assert read(client).stash_healthy == 2
    count_stash_healthy(client, {KEY: False})
    assert read(client).stash_healthy == 0

    restore_baseline(client, KEY)
    restored = read(client)
    assert (restored.windows, restored.active, restored.failing) == (2, 200, 4)
    assert restored.stash is None
    assert restored.first == NOW - 3600
    assert restored.last_window == NOW - 540


def test_drop_stash_keeps_the_new_baseline(client: Client) -> None:
    record(client, NOW - 3600, active=100, failing=1)
    stash_baseline(client, KEY, NOW - 600)
    record(client, NOW - 540, active=100, failing=30)

    drop_stash(client, KEY)

    baseline = read(client)
    assert baseline.stash is None
    assert (baseline.windows, baseline.active, baseline.failing) == (1, 100, 30)


def test_recent_volume_is_the_median_of_final_volumes(client: Client) -> None:
    settings = ClassSettings(ready_max_wait=90, ready_volume_windows=3)
    assert recent_volume(client, 30, "backend", NOW, settings) is None

    # Windows within the max wait aren't final yet, and empty windows don't count.
    for offset, volume in ((0, 9), (30, 9), (60, 9), (90, 0), (120, 400), (150, 600), (180, 50)):
        if volume:
            client.set(volume_key(30, "backend", NOW - offset), volume)
    assert recent_volume(client, 30, "backend", NOW, settings) == 500
    assert recent_volume(client, 30, "mobile", NOW, settings) is None


def test_day_failing_share_only_reads_the_last_day(client: Client) -> None:
    record(client, NOW - DAY - 3600, active=1000, failing=1)
    record(client, NOW - 3600, active=100, failing=4)
    record(client, NOW - 600, active=100, failing=6)
    record(client, NOW - 300, active=100, failing=90, usable=False)
    compact_baselines(client, [KEY], NOW, max_days=7)

    other = baseline_key(30, "backend", "openai")
    assert day_failing_shares(client, [KEY, other], NOW) == [0.05, None]
    assert read(client).failing_share == 11 / 1200
