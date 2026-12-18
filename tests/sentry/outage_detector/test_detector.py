import logging
from collections.abc import Callable
from typing import Any
from unittest import mock

import pytest

from sentry.locks import locks
from sentry.outage_detector import detector as detector_module
from sentry.outage_detector.chronic import FailureRate, failure_rates_key, record_failure_rates
from sentry.outage_detector.client_classes import BACKEND, MOBILE, ClientClass
from sentry.outage_detector.detector import (
    MAX_LEAD_UPS_PER_RUN,
    ORGS_PER_LOG_LINE,
    ClassDetector,
    last_scored_key,
    run_detector,
)
from sentry.outage_detector.history import (
    Baseline,
    WindowRecord,
    baseline_key,
    compact_baselines,
    count_stash_healthy,
    read_baselines,
    record_windows,
    stash_baseline,
)
from sentry.outage_detector.keys import (
    BUCKET_TTL_SECONDS,
    bucket_key,
    count_field,
    volume_key,
)
from sentry.outage_detector.outcomes import Outcome
from sentry.outage_detector.score import binomial_tail_score, score_window
from sentry.outage_detector.settings import ClassSettings
from sentry.outage_detector.state import OutageState, Status, load_states, save_states, state_key
from sentry.outage_detector.store import Client
from sentry.outage_detector.windows import org_rates_key
from sentry.testutils.helpers.options import override_options
from sentry.testutils.pytest.fixtures import django_db_all
from sentry.utils import redis

WINDOW = 30
# Window starts. NOW is 10 s after the fourth window ends.
W0 = 1700000010
NOW = W0 + 4 * WINDOW + 10
FAILURES = frozenset({Outcome.SERVER_ERROR, Outcome.NO_RESPONSE})
SETTINGS = ClassSettings(baseline_min_windows=1)
DETECTOR_OPTIONS = {
    "outage_detector.thresholds.backend": {"baseline_min_windows": 1},
}


@pytest.fixture(params=["default", "cluster"])
def client(request: pytest.FixtureRequest) -> Client:
    return redis.redis_clusters.get(request.param)


def never() -> float:
    return 1.0


def detector(
    client: Client,
    client_class: ClientClass = BACKEND,
    settings: ClassSettings = SETTINGS,
    sample: Callable[[], float] = never,
    exclude_chronic_orgs: bool = False,
) -> ClassDetector:
    """A detector whose random log sample is empty unless the test passes its own draws."""
    return ClassDetector(
        client, client_class, settings, WINDOW, FAILURES, sample, exclude_chronic_orgs
    )


def warm_baseline(client: Client, dependency: str, client_class: str = "backend") -> None:
    """A day of history at a 1% failing share, usually with 200 active orgs."""
    for active, failing in ((200_000, 2_000), (200, 2), (200, 2)):
        records = [WindowRecord(dependency, active, failing, usable=True)]
        record_windows(client, WINDOW, client_class, W0 - 25 * 3600, records, SETTINGS)


def write_window(
    client: Client,
    dependency: str,
    bucket: int,
    healthy: int,
    failing: int,
    client_class: str = "backend",
    failure: Outcome = Outcome.SERVER_ERROR,
) -> None:
    """Failing orgs send 5 ok calls and 5 failures, as failed spans or error events."""
    key = bucket_key(WINDOW, client_class, dependency, bucket)
    for org_id in range(1, healthy + failing + 1):
        client.hincrby(key, count_field(org_id, 1, Outcome.OK, 1), 5 if org_id > healthy else 10)
        if org_id > healthy:
            client.hincrby(key, count_field(org_id, 1, failure, 1), 5)
    spans = 10 * healthy + (5 if failure is Outcome.ERROR_EVENT else 10) * failing
    client.incrby(volume_key(WINDOW, client_class, bucket), spans)


def set_recent_volume(client: Client, bucket: int, volume: int) -> None:
    """Set the volumes of the earlier windows recent_volume reads for this one."""
    last = bucket - SETTINGS.ready_max_wait
    for i in range(SETTINGS.ready_volume_windows):
        client.set(volume_key(WINDOW, "backend", last - i * WINDOW), volume)


def start_at(client: Client, bucket: int, client_class: str = "backend") -> None:
    client.set(last_scored_key(WINDOW, client_class), bucket - WINDOW)


def cursor(client: Client, client_class: str = "backend") -> int | None:
    value = client.get(last_scored_key(WINDOW, client_class))
    return int(value) if value is not None else None


def stored_states(client: Client) -> dict[str, OutageState]:
    return load_states(client, state_key(WINDOW, "backend"))[0]


def states(client: Client) -> dict[str, Status]:
    return {dep: state.status for dep, state in stored_states(client).items()}


def baseline(client: Client, dependency: str) -> Baseline:
    return read_baselines(client, WINDOW, "backend", [dependency], SETTINGS)[0]


def test_strong_outage_fast_confirms_and_logs(
    client: Client, caplog: pytest.LogCaptureFixture
) -> None:
    warm_baseline(client, "stripe")
    for i in range(4):
        write_window(client, "stripe", W0 + i * WINDOW, healthy=140, failing=60)
    start_at(client, W0)

    with caplog.at_level(logging.INFO, logger="sentry.outage_detector.detector"):
        detector(client).score_ready_windows(NOW)

    stored = stored_states(client)["stripe"]
    assert stored.status is Status.CONFIRMED
    assert stored.started_at == W0
    transitions = [r for r in caplog.records if r.message == "outage_detector.transition"]
    assert [(r.__dict__["from"], r.__dict__["to"]) for r in transitions] == [
        ("healthy", "suspected"),
        ("suspected", "confirmed"),
    ]
    assert transitions[0].__dict__["failing"] == 60
    assert transitions[0].__dict__["outcomes"] == {"ok": 1700, "5xx": 300}
    assert transitions[0].__dict__["vote_kinds"] == {"spans": 200}
    assert transitions[1].__dict__["progress"] == {
        "confirmed_seconds": 0,
        "fast_confirm_streak": 2,
        "paused_seconds": 0,
        "healthy_seconds": 0,
        "suspect_at": W0,
        "scored_at": W0 + WINDOW,
    }
    # The outage didn't feed the baseline or the recent active orgs.
    assert baseline(client, "stripe").windows == 3
    assert baseline(client, "stripe").recent_active == (200, 200, 200_000)


def test_healthy_windows_feed_the_baseline_once(client: Client) -> None:
    warm_baseline(client, "stripe")
    for i in range(4):
        write_window(client, "stripe", W0 + i * WINDOW, healthy=200, failing=1)
    start_at(client, W0)

    detector(client).score_ready_windows(NOW)
    detector(client).score_ready_windows(NOW)

    assert states(client) == {}
    assert cursor(client) == W0 + 3 * WINDOW
    result = baseline(client, "stripe")
    assert (result.windows, result.active, result.failing) == (7, 200_400 + 4 * 201, 2_004 + 4)
    assert result.recent_active == (201, 201, 201, 201, 200, 200, 200_000)
    assert result.compacted_at == int(NOW)
    assert len(client.hgetall(org_rates_key(WINDOW, "backend", "stripe", W0))) == 201


def test_waits_for_the_window_to_be_ready(client: Client) -> None:
    warm_baseline(client, "stripe")
    write_window(client, "stripe", W0, healthy=200, failing=0)
    start_at(client, W0)

    detector(client).score_ready_windows(W0 + WINDOW + 2)
    # Most of the recent volume hasn't arrived yet.
    set_recent_volume(client, W0, 10_000)
    detector(client).score_ready_windows(W0 + WINDOW + 100)

    assert states(client) == {}
    assert cursor(client) == W0 - WINDOW


def test_timed_out_windows_score_spans_only_and_arent_recorded(client: Client) -> None:
    warm_baseline(client, "stripe")
    warm_baseline(client, "openai")
    # The errors arrived on time, but the failed calls' spans haven't.
    for i in range(3):
        write_window(
            client,
            "stripe",
            W0 + i * WINDOW,
            healthy=140,
            failing=60,
            failure=Outcome.ERROR_EVENT,
        )
        write_window(client, "openai", W0 + i * WINDOW, healthy=200, failing=0)
        set_recent_volume(client, W0 + i * WINDOW, 100_000)
    start_at(client, W0)

    detector(client).score_ready_windows(W0 + 3 * WINDOW + 180)

    assert cursor(client) == W0 + 2 * WINDOW
    # The errors alone would be strong enough to fast confirm.
    assert states(client) == {}
    assert baseline(client, "openai") == Baseline(
        windows=3,
        active=200_400,
        failing=2_004,
        first=W0 - 25 * 3600,
        compacted_at=W0 + 3 * WINDOW + 180,
        recent_active=(200, 200, 200_000),
        last_window=W0 - 25 * 3600,
        share_sq=20_040_000_000,
        seen=W0 - 25 * 3600,
    )


def test_volume_gate_recovers_after_a_volume_bump(client: Client) -> None:
    # 30% more calls for 4 minutes, then back to normal.
    healthy = [200] * 12 + [260] * 8 + [200] * 30
    for i, orgs in enumerate(healthy):
        write_window(client, "stripe", W0 + i * WINDOW, healthy=orgs, failing=0)
    start_at(client, W0)

    cursors = []
    for tick in range(W0, W0 + (len(healthy) + 1) * WINDOW, 10):
        detector(client).score_ready_windows(tick)
        cursors.append((tick, cursor(client) or 0))
    delays = [
        min(tick for tick, scored in cursors if scored >= bucket) - (bucket + WINDOW)
        for bucket in range(W0, W0 + len(healthy) * WINDOW, WINDOW)
    ]

    # While bumped windows make up most of the median, normal windows wait out the max wait.
    # Once the bump is over, they're ready as soon as they end.
    assert sum(delay >= 180 for delay in delays) < 8
    assert max(delays[40:]) <= 10


@pytest.mark.parametrize("client_class,delay", [(BACKEND, 5), (MOBILE, 90)])
def test_cold_start_scores_each_window_once(
    client: Client, client_class: ClientClass, delay: int
) -> None:
    name = client_class.name
    warm_baseline(client, "stripe", name)
    for i in range(-2, 20):
        write_window(client, "stripe", W0 + i * WINDOW, healthy=200, failing=1, client_class=name)

    cursors: set[str] = set()
    for tick in range(0, 10 * 60, 10):
        detector(client, client_class).score_ready_windows(W0 + tick)
        cursors.add(str(cursor(client, name)))

    scored = sorted(int(c) for c in cursors)
    # The first cursor is the window before the latest finished one, which is never scored.
    assert scored[0] == W0 - 2 * WINDOW
    assert scored[1:] == [W0 - WINDOW + i * WINDOW for i in range(len(scored) - 1)]
    # Each window was scored once, as soon as it was ready.
    assert scored[-1] == W0 + (10 * 60 - 10 - delay) // WINDOW * WINDOW - WINDOW
    windows = read_baselines(client, WINDOW, name, ["stripe"], SETTINGS)[0].windows
    assert windows == len(scored) + 2


def test_catch_up_starts_where_buckets_still_exist(client: Client) -> None:
    start_at(client, W0 - 3600)
    now = W0 + 10
    detector(client).score_ready_windows(now)
    assert cursor(client) == W0 - BUCKET_TTL_SECONDS + WINDOW + 9 * WINDOW


def test_one_failing_leaf_doesnt_fire_its_parents(client: Client) -> None:
    for dependency in ("aws/s3/us-east-1", "aws/s3", "aws/*/us-east-1"):
        warm_baseline(client, dependency)
    for i in range(4):
        write_window(client, "aws/s3/us-east-1", W0 + i * WINDOW, healthy=140, failing=60)
    start_at(client, W0)

    detector(client).score_ready_windows(NOW)

    assert states(client)["aws/s3/us-east-1"] is Status.CONFIRMED
    assert states(client).get("aws/s3", Status.HEALTHY) is Status.ABNORMAL
    assert states(client).get("aws/*/us-east-1", Status.HEALTHY) is Status.ABNORMAL


def test_two_failing_leaves_fire_their_service(
    client: Client, caplog: pytest.LogCaptureFixture
) -> None:
    leaves = ("aws/s3/us-east-1", "aws/s3/us-west-2")
    for dependency in (*leaves, "aws/s3", "aws/*/us-east-1", "aws/*/us-west-2"):
        warm_baseline(client, dependency)
    for i in range(4):
        for dependency in leaves:
            write_window(client, dependency, W0 + i * WINDOW, healthy=140, failing=60)
    start_at(client, W0)

    with caplog.at_level(logging.INFO, logger="sentry.outage_detector.detector"):
        detector(client).score_ready_windows(NOW)

    assert states(client)["aws/s3"] is Status.CONFIRMED
    assert states(client)["aws/*/us-east-1"] is Status.ABNORMAL
    # The leaves' outages are part of the service's.
    assert {stored_states(client)[leaf].parent for leaf in leaves} == {"aws/s3"}
    moved = [r for r in caplog.records if r.message == "outage_detector.moved_under_parent"]
    assert sorted(r.__dict__["dependency"] for r in moved) == list(leaves)
    # A parent's log counts each org once, across its leaves.
    transitions = [r.__dict__ for r in caplog.records if r.message == "outage_detector.transition"]
    assert {t["vote_kinds"]["spans"] for t in transitions if t["dependency"] == "aws/s3"} == {200}


def test_abnormal_windows_dont_feed_the_baseline(client: Client) -> None:
    warm_baseline(client, "stripe")
    # Abnormal but not suspect, for 10 minutes.
    for i in range(20):
        write_window(client, "stripe", W0 + i * WINDOW, healthy=191, failing=9)
    write_window(client, "stripe", W0 + 20 * WINDOW, healthy=200, failing=1)
    start_at(client, W0)

    for i in range(21):
        detector(client).score_ready_windows(W0 + (i + 1) * WINDOW + 10)
        if i == 19:
            assert states(client) == {"stripe": Status.ABNORMAL}

    assert states(client) == {}
    result = baseline(client, "stripe")
    assert (result.windows, result.active, result.failing) == (4, 200_400 + 201, 2_004 + 1)


def test_windows_with_too_few_failing_orgs_feed_the_baseline(client: Client) -> None:
    records = [WindowRecord("openai", 20, 0, usable=True)]
    record_windows(client, WINDOW, "backend", W0 - 25 * 3600, records, SETTINGS)
    # 2 of 20 scores over abnormal_score at the floored baseline.
    for i in range(4):
        write_window(client, "openai", W0 + i * WINDOW, healthy=18, failing=2)
    start_at(client, W0)

    detector(client).score_ready_windows(NOW)

    assert states(client) == {}
    result = baseline(client, "openai")
    assert (result.windows, result.active, result.failing) == (5, 20 + 80, 8)


def test_open_outage_without_calls_pauses_then_expires(
    client: Client, caplog: pytest.LogCaptureFixture
) -> None:
    warm_baseline(client, "stripe")
    confirmed = OutageState(status=Status.CONFIRMED, started_at=W0 - 600, scored_at=W0 - WINDOW)
    save_states(client, state_key(WINDOW, "backend"), W0 - WINDOW, {"stripe": confirmed})
    for i in range(34):
        write_window(client, "openai", W0 + i * WINDOW, healthy=200, failing=0)
    start_at(client, W0)

    detector(client).score_ready_windows(NOW)
    assert states(client) == {"stripe": Status.CONFIRMED}

    with caplog.at_level(logging.INFO, logger="sentry.outage_detector.detector"):
        for tick in range(NOW, NOW + 900, 30):
            detector(client).score_ready_windows(tick)
    assert states(client) == {}
    transitions = [r for r in caplog.records if r.message == "outage_detector.transition"]
    assert [r.__dict__["to"] for r in transitions] == ["expired"]


def test_compacts_once_an_hour(client: Client) -> None:
    # A 5-minute slot that isn't on the hour.
    old_slot = W0 - 10 - 2 * 24 * 3600 + 300
    records = [WindowRecord("stripe", active=10, failing=1, usable=True)]
    record_windows(client, WINDOW, "backend", old_slot, records, SETTINGS)
    warm_baseline(client, "stripe")
    for i in range(2):
        write_window(client, "stripe", W0 + i * WINDOW, healthy=200, failing=1)
    start_at(client, W0)

    detector(client).score_ready_windows(W0 + WINDOW + 10)
    key = baseline_key(WINDOW, "backend", "stripe")
    assert f"{old_slot}:windows" not in client.hgetall(key)
    assert baseline(client, "stripe").compacted_at == W0 + WINDOW + 10

    detector(client).score_ready_windows(W0 + 2 * WINDOW + 10)
    assert baseline(client, "stripe").compacted_at == W0 + WINDOW + 10


def test_compacts_during_an_outage(client: Client) -> None:
    warm_baseline(client, "stripe")
    confirmed = OutageState(status=Status.CONFIRMED, started_at=W0 - 600, scored_at=W0 - WINDOW)
    save_states(client, state_key(WINDOW, "backend"), W0 - WINDOW, {"stripe": confirmed})
    write_window(client, "stripe", W0, healthy=140, failing=60)
    start_at(client, W0)

    detector(client).score_ready_windows(W0 + WINDOW + 10)

    assert states(client) == {"stripe": Status.CONFIRMED}
    assert baseline(client, "stripe").compacted_at == W0 + WINDOW + 10


def test_a_long_outage_ends_as_a_level_shift_and_the_baseline_starts_over(
    client: Client, caplog: pytest.LogCaptureFixture
) -> None:
    warm_baseline(client, "stripe")
    confirmed = OutageState(status=Status.CONFIRMED, started_at=W0 - 600, scored_at=W0 - WINDOW)
    save_states(client, state_key(WINDOW, "backend"), W0 - WINDOW, {"stripe": confirmed})
    for i in range(4):
        write_window(client, "stripe", W0 + i * WINDOW, healthy=160, failing=40)
    start_at(client, W0)
    settings = ClassSettings(baseline_min_windows=1, max_outage_seconds=600)

    with caplog.at_level(logging.INFO, logger="sentry.outage_detector.detector"):
        detector(client, settings=settings).score_ready_windows(NOW)

    transitions = [r.__dict__ for r in caplog.records if r.message == "outage_detector.transition"]
    assert [(t["to"], t["level_shift"]) for t in transitions] == [
        ("resolved", True),
        ("healthy", False),
    ]
    # Only windows at the new level are in the baseline, so it doesn't reopen.
    assert states(client) == {}
    result = baseline(client, "stripe")
    assert (result.windows, result.active, result.failing) == (4, 800, 160)
    assert result.first == W0 - 25 * 3600
    assert result.stash == (3, 200_400, 2_004)


def stash_stripe(client: Client, stashed_at: int, healthy: int = 0) -> None:
    """Move stripe's 1% baseline aside, as a level shift would."""
    key = baseline_key(WINDOW, "backend", "stripe")
    stash_baseline(client, key, stashed_at)
    for _ in range(healthy):
        count_stash_healthy(client, {key: True})


@pytest.mark.parametrize("hours,kept", [(23, True), (24, False)])
def test_a_stashed_baseline_is_dropped_after_a_day(client: Client, hours: int, kept: bool) -> None:
    warm_baseline(client, "stripe")
    now = W0 + WINDOW + 10
    stash_stripe(client, now - hours * 3600)
    write_window(client, "stripe", W0, healthy=200, failing=0)
    start_at(client, W0)

    detector(client).score_ready_windows(now)

    result = baseline(client, "stripe")
    assert (result.stash is not None, result.stash_healthy) == (kept, int(kept))


@pytest.mark.parametrize("failing,healthy", [(0, 4), (20, 0)])
def test_a_window_against_a_stashed_baseline_adds_to_or_resets_its_healthy_count(
    client: Client, failing: int, healthy: int
) -> None:
    warm_baseline(client, "stripe")
    stash_stripe(client, W0 - 600, healthy=3)
    write_window(client, "stripe", W0, healthy=200 - failing, failing=failing)
    start_at(client, W0)

    detector(client).score_ready_windows(W0 + WINDOW + 10)

    assert baseline(client, "stripe").stash_healthy == healthy


def test_timed_out_windows_dont_count_toward_restoring_a_stashed_baseline(client: Client) -> None:
    warm_baseline(client, "stripe")
    stash_stripe(client, W0 - 600, healthy=3)
    write_window(client, "stripe", W0, healthy=200, failing=0)
    set_recent_volume(client, W0, 100_000)
    start_at(client, W0)

    detector(client).score_ready_windows(W0 + WINDOW + 180)

    assert cursor(client) == W0
    assert baseline(client, "stripe").stash_healthy == 3


def test_an_outage_while_a_new_baseline_warms_up_after_a_level_shift_isnt_opened(
    client: Client,
) -> None:
    warm_baseline(client, "stripe")
    stash_stripe(client, W0 - 600)
    for i in range(4):
        write_window(client, "stripe", W0 + i * WINDOW, healthy=50, failing=150)
    start_at(client, W0)

    detector(client).score_ready_windows(NOW)

    # A known gap: the new baseline can't open an outage until it has enough windows.
    assert states(client) == {}


def test_a_full_outage_isnt_a_level_shift_until_max_full_outage_seconds(client: Client) -> None:
    warm_baseline(client, "stripe")
    confirmed = OutageState(status=Status.CONFIRMED, started_at=W0 - 600, scored_at=W0 - WINDOW)
    save_states(client, state_key(WINDOW, "backend"), W0 - WINDOW, {"stripe": confirmed})
    for i in range(4):
        write_window(client, "stripe", W0 + i * WINDOW, healthy=140, failing=60)
    start_at(client, W0)
    settings = ClassSettings(baseline_min_windows=1, max_outage_seconds=600)

    detector(client, settings=settings).score_ready_windows(NOW)
    assert states(client) == {"stripe": Status.CONFIRMED}

    write_window(client, "stripe", W0 + 4 * WINDOW, healthy=140, failing=60)
    settings = ClassSettings(
        baseline_min_windows=1, max_outage_seconds=600, max_full_outage_seconds=720
    )
    detector(client, settings=settings).score_ready_windows(NOW + WINDOW)
    assert stored_states(client)["stripe"].level_shift


def test_the_old_baseline_comes_back_when_a_level_shift_ends(client: Client) -> None:
    warm_baseline(client, "stripe")
    confirmed = OutageState(status=Status.CONFIRMED, started_at=W0 - 600, scored_at=W0 - WINDOW)
    save_states(client, state_key(WINDOW, "backend"), W0 - WINDOW, {"stripe": confirmed})
    # One window at the new level, then back to the old one for 5 minutes.
    windows = [40] + [2] * 10
    for i, failing in enumerate(windows):
        write_window(client, "stripe", W0 + i * WINDOW, healthy=200 - failing, failing=failing)
    start_at(client, W0)
    settings = ClassSettings(baseline_min_windows=1, max_outage_seconds=600)

    for i in range(len(windows)):
        detector(client, settings=settings).score_ready_windows(W0 + (i + 1) * WINDOW + 10)
        if i == len(windows) - 2:
            assert baseline(client, "stripe").stash_healthy == 9

    result = baseline(client, "stripe")
    assert result.stash is None
    # The old baseline and the window that brought it back.
    assert (result.windows, result.active, result.failing) == (4, 200_600, 2_006)


@pytest.mark.parametrize(
    "min_hours,min_windows,failing,recorded",
    [
        # Abnormal windows stay out once the baseline has enough windows to judge by.
        (48, 3, 40, 0),
        # Until then, only windows with more than 25% of orgs failing stay out.
        (48, 4, 40, 1),
        (48, 4, 60, 0),
        # A dependency first seen more than min_hours ago learns whatever share it has.
        (24, 10, 60, 4),
    ],
)
def test_warming_up_baselines_skip_high_shares_then_abnormal_windows(
    client: Client, min_hours: int, min_windows: int, failing: int, recorded: int
) -> None:
    warm_baseline(client, "stripe")
    for i in range(4):
        write_window(client, "stripe", W0 + i * WINDOW, healthy=200 - failing, failing=failing)
    start_at(client, W0)
    settings = ClassSettings(baseline_min_hours=min_hours, baseline_min_windows=min_windows)

    detector(client, settings=settings).score_ready_windows(NOW)

    assert states(client) == {}
    assert baseline(client, "stripe").windows == 3 + recorded


def test_resolves_and_reopens_and_drops_the_baseline_again(client: Client) -> None:
    warm_baseline(client, "stripe")
    # Strong, healthy for 6 min, then strong again.
    windows = [60] * 3 + [0] * 12 + [60]
    for i, failing in enumerate(windows):
        write_window(client, "stripe", W0 + i * WINDOW, healthy=200 - failing, failing=failing)
    start_at(client, W0)

    seen = []
    baseline_windows = []
    for i in range(len(windows)):
        detector(client).score_ready_windows(W0 + (i + 1) * WINDOW + 10)
        seen.append(states(client).get("stripe"))
        baseline_windows.append(baseline(client, "stripe").windows)

    assert seen == [Status.SUSPECTED] + [Status.CONFIRMED] * 11 + [Status.RESOLVED] * 3 + [
        Status.CONFIRMED
    ]
    stored = stored_states(client)["stripe"]
    assert (stored.started_at, stored.ended_at) == (W0, None)
    # Windows since it resolved go into the baseline, and reopening drops them again.
    assert baseline_windows[12:] == [4, 5, 6, 3]


def test_retry_after_the_states_are_saved_doesnt_score_the_window_twice(client: Client) -> None:
    warm_baseline(client, "stripe")
    warm_baseline(client, "openai")
    write_window(client, "stripe", W0, healthy=140, failing=60)
    write_window(client, "openai", W0, healthy=200, failing=0)
    start_at(client, W0)

    with mock.patch.object(client, "set", side_effect=TimeoutError), pytest.raises(TimeoutError):
        detector(client).score_ready_windows(W0 + WINDOW + 10)
    assert cursor(client) == W0 - WINDOW
    detector(client).score_ready_windows(W0 + WINDOW + 10)

    assert cursor(client) == W0
    stripe = stored_states(client)["stripe"]
    assert (stripe.status, stripe.fast_confirm_streak) == (Status.SUSPECTED, 1)
    assert baseline(client, "openai").windows == 4
    assert baseline(client, "openai").recent_active == (200, 200, 200, 200_000)


def test_a_retry_doesnt_record_a_window_twice(client: Client) -> None:
    warm_baseline(client, "stripe")
    write_window(client, "stripe", W0, healthy=200, failing=0)
    start_at(client, W0)
    # The states save failed after the window was recorded.
    records = [WindowRecord("stripe", 200, 0, usable=True)]
    record_windows(client, WINDOW, "backend", W0, records, SETTINGS)

    detector(client).score_ready_windows(W0 + WINDOW + 10)

    assert cursor(client) == W0
    assert baseline(client, "stripe").windows == 4


def test_a_retry_can_still_open_an_outage_after_a_failed_save(client: Client) -> None:
    warm_baseline(client, "stripe")
    # A fourth usable window in the same slot as the outage start, so opening drops it.
    records = [WindowRecord("stripe", 200, 2, usable=True)]
    record_windows(client, WINDOW, "backend", W0 - WINDOW, records, SETTINGS)
    write_window(client, "stripe", W0, healthy=140, failing=60)
    start_at(client, W0)
    settings = ClassSettings(baseline_min_windows=4)
    before = baseline(client, "stripe")

    with (
        mock.patch.object(detector_module, "save_states", side_effect=TimeoutError),
        pytest.raises(TimeoutError),
    ):
        detector(client, settings=settings).score_ready_windows(W0 + WINDOW + 10)
    assert baseline(client, "stripe") == before

    detector(client, settings=settings).score_ready_windows(W0 + WINDOW + 10)

    assert cursor(client) == W0
    assert states(client) == {"stripe": Status.SUSPECTED}
    assert baseline(client, "stripe").windows == 3


def test_a_second_leaf_blip_doesnt_confirm_its_parent(client: Client) -> None:
    for dependency in ("aws/s3/us-east-1", "aws/s3", "aws/*/us-east-1", "aws/*/us-west-2"):
        warm_baseline(client, dependency)
    # A small leaf that usually has 20 active orgs.
    for active, failing in ((20_000, 200), (20, 0), (20, 0)):
        records = [WindowRecord("aws/s3/us-west-2", active, failing, usable=True)]
        record_windows(client, WINDOW, "backend", W0 - 25 * 3600, records, SETTINGS)
    for i in range(4):
        write_window(client, "aws/s3/us-east-1", W0 + i * WINDOW, healthy=140, failing=60)
        blip = 4 if i == 1 else 0
        write_window(client, "aws/s3/us-west-2", W0 + i * WINDOW, healthy=20 - blip, failing=blip)
    start_at(client, W0)

    seen = []
    for i in range(4):
        detector(client).score_ready_windows(W0 + (i + 1) * WINDOW + 10)
        seen.append(states(client).get("aws/s3", Status.HEALTHY))

    # The blip opens it, but it waits for a second leaf to confirm.
    assert seen == [Status.ABNORMAL] + [Status.SUSPECTED] * 3
    assert states(client)["aws/s3/us-east-1"] is Status.CONFIRMED


def test_timed_out_leaves_failing_on_errors_dont_open_their_parents(client: Client) -> None:
    leaves = ("aws/s3/us-east-1", "aws/s3/us-west-2")
    for dependency in (*leaves, "aws/s3", "aws/*/us-east-1", "aws/*/us-west-2"):
        warm_baseline(client, dependency)
    for i in range(3):
        for dependency in leaves:
            write_window(
                client,
                dependency,
                W0 + i * WINDOW,
                healthy=140,
                failing=60,
                failure=Outcome.ERROR_EVENT,
            )
        set_recent_volume(client, W0 + i * WINDOW, 100_000)
    start_at(client, W0)

    detector(client).score_ready_windows(W0 + 3 * WINDOW + 180)

    assert cursor(client) == W0 + 2 * WINDOW
    assert states(client) == {}


def test_outage_that_cuts_class_volume_confirms_on_failed_spans(
    client: Client, caplog: pytest.LogCaptureFixture
) -> None:
    warm_baseline(client, "stripe")
    warm_baseline(client, "openai")
    # Most of stripe's orgs hang and send nothing, so the class has far less volume than usual.
    for i in range(4):
        write_window(client, "stripe", W0 + i * WINDOW, healthy=20, failing=60)
        write_window(client, "openai", W0 + i * WINDOW, healthy=200, failing=0)
        set_recent_volume(client, W0 + i * WINDOW, 10 * 400)
    start_at(client, W0)

    with caplog.at_level(logging.INFO, logger="sentry.outage_detector.detector"):
        # The third window times out 4.5 minutes after the outage starts.
        detector(client).score_ready_windows(W0 + 3 * WINDOW + 180)

    assert cursor(client) == W0 + 2 * WINDOW
    stored = stored_states(client)["stripe"]
    assert (stored.status, stored.started_at) == (Status.CONFIRMED, W0)
    transitions = [r.__dict__ for r in caplog.records if r.message == "outage_detector.transition"]
    assert [t["to"] for t in transitions] == ["suspected", "confirmed"]
    assert transitions[0]["checks"]["volume_ready"].startswith("open_only")
    # Timed-out windows don't go into the baseline.
    assert baseline(client, "openai").windows == 3


def test_a_leaf_outage_doesnt_raise_its_parents_baselines(client: Client) -> None:
    leaf, other = "aws/s3/us-east-1", "aws/s3/us-west-2"
    service, region = "aws/s3", "aws/*/us-east-1"
    # Two hours of history at a 1% failing share, usually with 200 active orgs.
    for dependency in (leaf, other, service, region, "aws/*/us-west-2"):
        for active, failing in ((200 * 240, 2 * 240), (200, 2), (200, 2)):
            records = [WindowRecord(dependency, active, failing, usable=True)]
            record_windows(client, WINDOW, "backend", W0 - 25 * 3600, records, SETTINGS)
    windows = 40
    for i in range(windows):
        write_window(client, leaf, W0 + i * WINDOW, healthy=140, failing=60)
        write_window(client, other, W0 + i * WINDOW, healthy=198, failing=2)
    start_at(client, W0)

    for i in range(windows):
        detector(client).score_ready_windows(W0 + (i + 1) * WINDOW + 10)

    assert states(client)[leaf] is Status.CONFIRMED
    assert {states(client)[service], states(client)[region]} == {Status.ABNORMAL}
    # Recorded, but with the leaf's orgs as healthy. Only the other leaf's 2 orgs fail.
    service_baseline = baseline(client, service)
    assert service_baseline.windows == 3 + windows
    assert service_baseline.failing == 2 * 242 + 2 * windows
    region_baseline = baseline(client, region)
    assert (region_baseline.windows, region_baseline.failing) == (3 + windows, 2 * 242)
    # So a later outage across the region still scores against about 1%.
    assert region_baseline.failing_share < 0.01
    assert score_window(16, 200, region_baseline.failing_share, 200.0, SETTINGS).suspect


def test_transitions_are_logged_when_a_write_after_the_save_fails(
    client: Client, caplog: pytest.LogCaptureFixture
) -> None:
    warm_baseline(client, "stripe")
    write_window(client, "stripe", W0, healthy=140, failing=60)
    start_at(client, W0)

    with caplog.at_level(logging.INFO, logger="sentry.outage_detector.detector"):
        with (
            mock.patch.object(detector_module, "record_windows", side_effect=TimeoutError),
            mock.patch("sentry.outage_detector.detector.metrics.incr") as incr,
            pytest.raises(TimeoutError),
        ):
            detector(client).score_ready_windows(W0 + WINDOW + 10)
        detector(client).score_ready_windows(W0 + WINDOW + 10)

    assert cursor(client) == W0
    transitions = [r for r in caplog.records if r.message == "outage_detector.transition"]
    assert [r.__dict__["to"] for r in transitions] == ["suspected"]
    incr.assert_any_call(
        "outage_detector.detector.transition",
        tags={"class": "backend", "from": "healthy", "to": "suspected"},
    )


def test_a_failed_lead_up_read_still_saves_the_outage(
    client: Client, caplog: pytest.LogCaptureFixture
) -> None:
    warm_baseline(client, "stripe")
    write_window(client, "stripe", W0, healthy=140, failing=60)
    start_at(client, W0)

    with (
        caplog.at_level(logging.INFO, logger="sentry.outage_detector.detector"),
        mock.patch.object(ClassDetector, "log_lead_up", side_effect=TimeoutError),
        mock.patch("sentry.outage_detector.detector.metrics.incr") as incr,
    ):
        detector(client).score_ready_windows(W0 + WINDOW + 10)

    assert states(client) == {"stripe": Status.SUSPECTED}
    assert cursor(client) == W0
    messages = [r.message for r in caplog.records]
    assert "outage_detector.transition" in messages
    assert "outage_detector.detector.lead_up_failed" in messages
    incr.assert_any_call("outage_detector.detector.lead_up_failed", tags={"class": "backend"})


def test_counts_a_run_that_finds_no_saved_states(client: Client) -> None:
    write_window(client, "openai", W0, healthy=200, failing=0)
    write_window(client, "openai", W0 + WINDOW, healthy=200, failing=0)
    start_at(client, W0)

    with mock.patch("sentry.outage_detector.detector.metrics.incr") as incr:
        detector(client).score_ready_windows(W0 + 2 * WINDOW + 10)

    missing = [
        c for c in incr.call_args_list if c.args[0] == "outage_detector.detector.states_missing"
    ]
    assert len(missing) == 1


def test_counts_how_each_org_votes(client: Client) -> None:
    write_window(client, "stripe", W0, healthy=10, failing=0)
    key = bucket_key(WINDOW, "backend", "stripe", W0)
    rates = org_rates_key(WINDOW, "backend", "stripe", W0)
    # One sampled span, with and without a recent call rate.
    client.hincrby(key, count_field(11, 1, Outcome.OK, 100), 1)
    client.hincrby(key, count_field(12, 1, Outcome.OK, 100), 1)
    # Errors and no spans: failing, not failing, and no recent call rate.
    client.hincrby(key, count_field(13, 1, Outcome.ERROR_EVENT, 1), 3)
    client.hincrby(key, count_field(14, 1, Outcome.ERROR_EVENT, 1), 4)
    client.hincrby(key, count_field(15, 1, Outcome.ERROR_EVENT, 1), 5)
    client.hincrby(key, count_field(16, 1, Outcome.OK, 1), 2)
    for org_id, rate in ((11, 10), (13, 4), (14, 100)):
        client.hset(rates, str(org_id), f"{W0 - WINDOW}:{rate}")
    # A leaf's orgs aren't counted again in its parents.
    write_window(client, "aws/s3/us-east-1", W0, healthy=2, failing=0)
    start_at(client, W0)

    with mock.patch("sentry.outage_detector.detector.metrics.incr") as incr:
        detector(client).score_ready_windows(W0 + WINDOW + 10)

    def amounts(metric: str) -> dict[str, int]:
        calls = [
            c for c in incr.call_args_list if c.args[0] == f"outage_detector.detector.{metric}"
        ]
        return {c.kwargs["tags"]["kind"]: c.kwargs["amount"] for c in calls}

    assert amounts("org_votes") == {
        "spans": 12,
        "one_span": 1,
        "errors_failing": 1,
        "errors_quiet": 1,
        "no_rate": 2,
        "too_few_calls": 1,
    }
    assert amounts("error_events") == {"errors_failing": 3, "errors_quiet": 4, "no_rate": 5}


def test_samples_the_call_rates_of_orgs_with_one_span_or_none(client: Client) -> None:
    write_window(client, "stripe", W0, healthy=10, failing=0)
    key = bucket_key(WINDOW, "backend", "stripe", W0)
    client.hincrby(key, count_field(11, 1, Outcome.OK, 100), 1)
    client.hincrby(key, count_field(12, 1, Outcome.ERROR_EVENT, 1), 3)
    client.hincrby(key, count_field(13, 1, Outcome.ERROR_EVENT, 1), 3)
    rates = org_rates_key(WINDOW, "backend", "stripe", W0)
    # Org 1 has 10 spans, and org 13 has no rate.
    for org_id, rate in ((1, 50), (11, 10), (12, 0.5)):
        client.hset(rates, str(org_id), f"{W0 - WINDOW}:{rate}")
    start_at(client, W0)

    with mock.patch("sentry.outage_detector.detector.metrics.distribution") as distribution:
        detector(client, sample=lambda: 0.0).score_ready_windows(W0 + WINDOW + 10)

    sampled = [
        (c.kwargs["tags"]["kind"], c.args[1])
        for c in distribution.call_args_list
        if c.args[0] == "outage_detector.detector.sparse_org_call_rate"
    ]
    assert sorted(sampled) == [("no_rate", 0.5), ("one_span", 10.0)]


def test_an_unlisted_dependency_with_an_open_outage_is_logged_as_expired(
    client: Client, caplog: pytest.LogCaptureFixture
) -> None:
    confirmed = OutageState(status=Status.CONFIRMED, started_at=W0 - 600, scored_at=W0 - WINDOW)
    abnormal = OutageState(status=Status.ABNORMAL, started_at=W0 - 600, scored_at=W0 - WINDOW)
    save_states(
        client,
        state_key(WINDOW, "backend"),
        W0 - WINDOW,
        {"retired-api": confirmed, "retired-db": abnormal},
    )
    write_window(client, "openai", W0, healthy=200, failing=0)
    start_at(client, W0)

    with caplog.at_level(logging.INFO, logger="sentry.outage_detector.detector"):
        detector(client).score_ready_windows(W0 + WINDOW + 10)

    assert states(client) == {}
    transitions = [r.__dict__ for r in caplog.records if r.message == "outage_detector.transition"]
    assert [(t["dependency"], t["to"], t["reason"]) for t in transitions] == [
        ("retired-api", "expired", "unlisted")
    ]
    assert (transitions[0]["started_at"], transitions[0]["ended_at"]) == (W0 - 600, W0)


def test_restart_without_a_cursor_expires_old_states(
    client: Client, caplog: pytest.LogCaptureFixture
) -> None:
    confirmed = OutageState(status=Status.CONFIRMED, started_at=W0 - 4000, scored_at=W0 - 3600)
    save_states(client, state_key(WINDOW, "backend"), W0 - 3600, {"stripe": confirmed})
    write_window(client, "openai", W0 + 3 * WINDOW, healthy=200, failing=0)

    with caplog.at_level(logging.INFO, logger="sentry.outage_detector.detector"):
        detector(client).score_ready_windows(NOW)

    assert cursor(client) == W0 + 3 * WINDOW
    assert states(client) == {}
    transitions = [r for r in caplog.records if r.message == "outage_detector.transition"]
    assert [r.__dict__["to"] for r in transitions] == ["expired"]


def test_two_open_only_leaves_fire_their_service(client: Client) -> None:
    leaves = ("aws/s3/us-east-1", "aws/s3/us-west-2")
    for dependency in (*leaves, "aws/s3", "aws/*/us-east-1", "aws/*/us-west-2"):
        warm_baseline(client, dependency)
    # Most orgs dropped out of each leaf, so each is open-only. Together they're 180 of 200.
    for i in range(4):
        for dependency in leaves:
            write_window(client, dependency, W0 + i * WINDOW, healthy=40, failing=50)
    start_at(client, W0)

    detector(client).score_ready_windows(NOW)

    assert states(client)["aws/s3/us-east-1"] is Status.CONFIRMED
    assert states(client)["aws/s3"] is Status.CONFIRMED
    # One leaf can't open its region.
    assert states(client)["aws/*/us-east-1"] is Status.ABNORMAL


def test_cold_dependencies_cant_open_but_open_states_still_close(client: Client) -> None:
    # With the default warm-up, 3 recorded windows are far too few.
    for dependency in ("stripe", "openai"):
        warm_baseline(client, dependency)
    confirmed = OutageState(status=Status.CONFIRMED, started_at=W0 - 600, scored_at=W0 - WINDOW)
    save_states(client, state_key(WINDOW, "backend"), W0 - WINDOW, {"stripe": confirmed})
    for i in range(11):
        write_window(client, "stripe", W0 + i * WINDOW, healthy=200, failing=0)
        write_window(client, "openai", W0 + i * WINDOW, healthy=140, failing=60)
    start_at(client, W0)

    for tick in (W0 + 10 * WINDOW + 10, W0 + 11 * WINDOW + 10):
        detector(client, settings=ClassSettings()).score_ready_windows(tick)

    assert states(client) == {"stripe": Status.RESOLVED}


def test_logs_abnormal_windows_with_both_baselines(
    client: Client, caplog: pytest.LogCaptureFixture
) -> None:
    warm_baseline(client, "stripe")
    warm_baseline(client, "openai")
    # The last day failed more than the week did.
    records = [WindowRecord("stripe", 200, 10, usable=True)]
    record_windows(client, WINDOW, "backend", W0 - 3600, records, SETTINGS)
    write_window(client, "stripe", W0, healthy=191, failing=9)
    write_window(client, "openai", W0, healthy=200, failing=0)
    start_at(client, W0)

    with caplog.at_level(logging.INFO, logger="sentry.outage_detector.detector"):
        detector(client).score_ready_windows(W0 + WINDOW + 10)

    logs = [r.__dict__ for r in caplog.records if r.message == "outage_detector.window"]
    assert [(log["dependency"], log["sampled"]) for log in logs] == [("stripe", False)]
    log = logs[0]
    assert (log["state"], log["failing"], log["active"]) == ("abnormal", 9, 200)
    assert (log["readiness"], log["volume_share"]) == ("ready", None)
    assert log["vote_kinds"] == {"spans": 200}
    assert (log["progress"]["fast_confirm_streak"], log["progress"]["scored_at"]) == (0, W0)
    assert log["score"] >= 3
    assert log["baseline"] == pytest.approx(2_014 / 200_600)
    # It's normal against the last day, and that doesn't change the state.
    assert (log["baseline_24h"], log["score_24h"]) == (0.05, 0.0)
    assert states(client) == {"stripe": Status.ABNORMAL}
    transitions = [r.__dict__ for r in caplog.records if r.message == "outage_detector.transition"]
    assert [(t["to"], t["baseline_24h"]) for t in transitions] == [("abnormal", 0.05)]


def test_logs_scores_against_the_same_hours_and_the_dispersion(
    client: Client, caplog: pytest.LogCaptureFixture
) -> None:
    # W0 is at 22:13 UTC. The 21:13 and 23:13 windows count, and the 19:13 one doesn't.
    for hours_ago, failing in ((25, 2), (25, 2), (23, 2), (27, 100)):
        records = [WindowRecord("stripe", 200, failing, usable=True)]
        record_windows(client, WINDOW, "backend", W0 - hours_ago * 3600, records, SETTINGS)
    compact_baselines(client, [baseline_key(WINDOW, "backend", "stripe")], W0, max_days=7)
    write_window(client, "stripe", W0, healthy=191, failing=9)
    start_at(client, W0)

    with caplog.at_level(logging.INFO, logger="sentry.outage_detector.detector"):
        detector(client, sample=lambda: 0.0).score_ready_windows(W0 + WINDOW + 10)

    [log] = [r.__dict__ for r in caplog.records if r.message == "outage_detector.window"]
    assert log["baseline"] == 106 / 800
    assert log["score"] == 0
    assert log["baseline_hour"] == 0.01
    assert log["score_hour"] == round(binomial_tail_score(9, 200, 0.01), 2)
    assert log["active_vs_hour"] == 1.0
    p = 106 / 800
    shares_sq = (3 * 0.01**2 + 0.5**2) / 4
    assert log["dispersion"] == pytest.approx((shares_sq - p * p) / (p * (1 - p) / 200))


def test_logs_a_sample_of_the_other_windows(
    client: Client, caplog: pytest.LogCaptureFixture
) -> None:
    warm_baseline(client, "stripe")
    warm_baseline(client, "openai")
    write_window(client, "stripe", W0, healthy=200, failing=0)
    write_window(client, "openai", W0, healthy=200, failing=0)
    start_at(client, W0)
    # Dependencies get scored in name order. openai falls in the 1% sample and stripe doesn't.
    draws = iter([0.005, 0.5])

    with caplog.at_level(logging.INFO, logger="sentry.outage_detector.detector"):
        detector(client, sample=lambda: next(draws)).score_ready_windows(W0 + WINDOW + 10)

    logs = [r.__dict__ for r in caplog.records if r.message == "outage_detector.window"]
    assert [(log["dependency"], log["sampled"]) for log in logs] == [("openai", True)]
    assert (logs[0]["state"], logs[0]["failing"], logs[0]["active"]) == ("healthy", 0, 200)


@pytest.mark.parametrize("failing,logged", [(2, False), (SETTINGS.abnormal_min_failing_orgs, True)])
def test_logs_healthy_windows_with_enough_failing_orgs_to_be_abnormal(
    client: Client, caplog: pytest.LogCaptureFixture, failing: int, logged: bool
) -> None:
    # With no baseline the state stays healthy, and any failing org scores over log_score.
    write_window(client, "stripe", W0, healthy=0, failing=failing)
    start_at(client, W0)

    with caplog.at_level(logging.INFO, logger="sentry.outage_detector.detector"):
        detector(client).score_ready_windows(W0 + WINDOW + 10)

    logs = [r.__dict__ for r in caplog.records if r.message == "outage_detector.window"]
    assert [(log["state"], log["failing"]) for log in logs] == (
        [("healthy", failing)] if logged else []
    )
    assert bool(org_logs(caplog)) is logged


@pytest.mark.parametrize("status", [s for s in Status if s is not Status.HEALTHY])
def test_logs_windows_that_arent_healthy(client: Client, status: Status) -> None:
    score = score_window(0, 200, 0.01, None, SETTINGS)
    assert score.score < SETTINGS.log_score
    assert detector(client).logs_window(OutageState(status=status), score)


def org_logs(caplog: pytest.LogCaptureFixture) -> list[dict[str, Any]]:
    return [r.__dict__ for r in caplog.records if r.message == "outage_detector.window_orgs"]


def test_logs_each_org_of_a_logged_window(client: Client, caplog: pytest.LogCaptureFixture) -> None:
    write_window(client, "stripe", W0, healthy=1, failing=1, failure=Outcome.ERROR_EVENT)
    # Errors and no spans. A timed-out window is scored without this org, and still logs it.
    key = bucket_key(WINDOW, "backend", "stripe", W0)
    client.hincrby(key, count_field(3, 1, Outcome.ERROR_EVENT, 1), 3)
    client.hset(org_rates_key(WINDOW, "backend", "stripe", W0), "3", f"{W0 - WINDOW}:4.0004")
    set_recent_volume(client, W0, 100_000)
    start_at(client, W0)

    with caplog.at_level(logging.INFO, logger="sentry.outage_detector.detector"):
        detector(client, sample=lambda: 0.0).score_ready_windows(W0 + WINDOW + 180)

    [log] = org_logs(caplog)
    assert (log["dependency"], log["client_class"], log["window_seconds"]) == (
        "stripe",
        "backend",
        WINDOW,
    )
    assert (log["bucket"], log["readiness"], log["lead_up"]) == (W0, "timed_out", False)
    assert (log["part"], log["parts"]) == (0, 1)
    assert sorted(log["orgs"]) == [
        [1, 10, 0, 10, 0, 0, 0, None, False],
        [2, 5, 5, 5, 5, 0, 0, None, False],
        [3, 0, 3, 0, 3, 0, 0, 4.0, False],
    ]


def test_splits_a_windows_orgs_across_log_lines(
    client: Client, caplog: pytest.LogCaptureFixture
) -> None:
    write_window(client, "stripe", W0, healthy=ORGS_PER_LOG_LINE + 1, failing=0)
    start_at(client, W0)

    with caplog.at_level(logging.INFO, logger="sentry.outage_detector.detector"):
        detector(client, sample=lambda: 0.0).score_ready_windows(W0 + WINDOW + 10)

    logs = org_logs(caplog)
    assert [(log["part"], log["parts"]) for log in logs] == [(0, 2), (1, 2)]
    orgs = [row[0] for log in logs for row in log["orgs"]]
    assert sorted(orgs) == list(range(1, ORGS_PER_LOG_LINE + 2))
    assert len(logs[0]["orgs"]) == ORGS_PER_LOG_LINE


def test_logs_the_orgs_of_the_windows_before_an_outage(
    client: Client, caplog: pytest.LogCaptureFixture
) -> None:
    warm_baseline(client, "stripe")
    # A healthy window, an abnormal one, then the outage.
    for i, failing in enumerate((0, 9, 60, 60)):
        write_window(client, "stripe", W0 + i * WINDOW, healthy=200 - failing, failing=failing)
    start_at(client, W0)

    with caplog.at_level(logging.INFO, logger="sentry.outage_detector.detector"):
        detector(client).score_ready_windows(NOW)

    transitions = [r for r in caplog.records if r.message == "outage_detector.transition"]
    assert [r.__dict__["to"] for r in transitions] == ["abnormal", "suspected", "confirmed"]
    # Only the suspected window logs the ones before it.
    logs = org_logs(caplog)
    assert [(log["bucket"], log["lead_up"]) for log in logs] == [
        (W0 + WINDOW, False),
        (W0 + 2 * WINDOW, False),
        (W0, True),
        (W0 + WINDOW, True),
        (W0 + 3 * WINDOW, False),
    ]
    assert logs[1]["readiness"] == "ready"
    assert [1, 10, 0, 10, 0, 0, 0, 1.9, False] in logs[1]["orgs"]
    assert logs[2]["readiness"] is None
    assert [1, 10, 0, 10, 0, 0, 0, None, False] in logs[2]["orgs"]


def test_logs_the_lead_up_of_the_highest_scores_when_many_outages_start(
    client: Client, caplog: pytest.LogCaptureFixture
) -> None:
    vendors = ("adyen", "algolia", "anthropic", "auth0", "openai", "stripe")
    for i, vendor in enumerate(vendors):
        warm_baseline(client, vendor)
        write_window(client, vendor, W0, healthy=200, failing=0)
        failing = 60 + 10 * i
        write_window(client, vendor, W0 + WINDOW, healthy=200 - failing, failing=failing)
    start_at(client, W0)

    with (
        caplog.at_level(logging.INFO, logger="sentry.outage_detector.detector"),
        mock.patch("sentry.outage_detector.detector.metrics.incr") as incr,
    ):
        detector(client).score_ready_windows(W0 + 2 * WINDOW + 10)

    lead_ups = {log["dependency"] for log in org_logs(caplog) if log["lead_up"]}
    assert lead_ups == set(vendors[-MAX_LEAD_UPS_PER_RUN:])
    skipped = [
        c for c in incr.call_args_list if c.args[0] == "outage_detector.detector.lead_up_skipped"
    ]
    assert [c.kwargs["amount"] for c in skipped] == [len(vendors) - MAX_LEAD_UPS_PER_RUN]


def test_errors_without_spans_or_volume_history_cant_open(client: Client) -> None:
    # The span consumer is stalled. Error events still arrive, but no recent window has spans.
    warm_baseline(client, "stripe")
    for org_id in range(1, 201):
        client.hset(
            org_rates_key(WINDOW, "backend", "stripe", W0), str(org_id), f"{W0 - WINDOW}:10"
        )
    for i in range(4):
        key = bucket_key(WINDOW, "backend", "stripe", W0 + i * WINDOW)
        for org_id in range(1, 201):
            client.hincrby(key, count_field(org_id, 1, Outcome.ERROR_EVENT, 1), 3)
    start_at(client, W0)

    detector(client).score_ready_windows(W0 + WINDOW + 10)
    assert cursor(client) == W0 - WINDOW
    detector(client).score_ready_windows(W0 + 4 * WINDOW + 180)

    assert cursor(client) == W0 + 3 * WINDOW
    assert states(client) == {}


def test_a_retry_after_recording_call_rates_scores_the_window_the_same(client: Client) -> None:
    warm_baseline(client, "stripe")
    write_window(client, "stripe", W0, healthy=40, failing=60)
    # Orgs with one sampled span don't vote until they have a recent call rate.
    key = bucket_key(WINDOW, "backend", "stripe", W0)
    for org_id in range(1000, 1150):
        client.hincrby(key, count_field(org_id, 1, Outcome.OK, 100), 1)
    start_at(client, W0)

    with (
        mock.patch.object(detector_module, "save_states", side_effect=TimeoutError),
        pytest.raises(TimeoutError),
    ):
        detector(client).score_ready_windows(W0 + WINDOW + 10)
    detector(client).score_ready_windows(W0 + WINDOW + 10)

    # 60 of 100 orgs failing is strong enough to fast confirm.
    stripe = stored_states(client)["stripe"]
    assert (stripe.status, stripe.fast_confirm_streak) == (Status.SUSPECTED, 1)


@django_db_all
def test_run_detector_scores_a_window() -> None:
    client = redis.redis_clusters.get("default")
    warm_baseline(client, "stripe")
    write_window(client, "stripe", W0, healthy=140, failing=60)
    start_at(client, W0)

    with override_options(DETECTOR_OPTIONS):
        run_detector(W0 + WINDOW + 10)

    assert cursor(client) == W0
    assert states(client) == {"stripe": Status.SUSPECTED}


@django_db_all
def test_run_detector_uses_the_class_defaults() -> None:
    with mock.patch.object(detector_module, "ClassDetector", wraps=ClassDetector) as spy:
        run_detector(NOW)

    settings = {call.args[1].name: call.args[2] for call in spy.call_args_list}
    assert settings["backend"].fast_confirm_seconds == 60
    assert settings["mobile"].fast_confirm_seconds == 90
    assert settings["browser"].fast_confirm_seconds == 90


@django_db_all
def test_bad_window_size_does_nothing() -> None:
    client = redis.redis_clusters.get("default")
    with override_options({**DETECTOR_OPTIONS, "outage_detector.window_seconds": 0}):
        run_detector(NOW)
    assert cursor(client) is None


@django_db_all
def test_run_isolates_classes_and_skips_locked_ones() -> None:
    default = redis.redis_clusters.get("default")
    # A state key of the wrong type makes every backend window fail.
    default.set(state_key(WINDOW, "backend"), "x")
    write_window(default, "stripe", W0, healthy=200, failing=0)
    start_at(default, W0)
    mobile_lock = locks.get(
        f"outage-detector-detect:{WINDOW}:mobile", duration=30, name="outage_detector_detect"
    )

    with override_options(DETECTOR_OPTIONS), mobile_lock.acquire():
        run_detector(W0 + WINDOW + 10)

    # Backend retries the window next run, mobile waits for the lock, and browser starts.
    assert cursor(default) == W0 - WINDOW
    assert cursor(default, "mobile") is None
    assert cursor(default, "browser") == W0 - WINDOW


def make_chronic(client: Client, dependency: str, org_ids: range) -> None:
    """These orgs have failed in every window for two days."""
    rates = {org_id: FailureRate(W0 - WINDOW, 100.0, 100.0, W0 - 48 * 3600) for org_id in org_ids}
    record_failure_rates(client, WINDOW, "backend", W0 - WINDOW, {dependency: rates})


def stored_failure_rates(client: Client, dependency: str) -> dict[str, str]:
    return client.hgetall(failure_rates_key(WINDOW, "backend", dependency, W0))


def window_logs(caplog: pytest.LogCaptureFixture) -> list[dict[str, Any]]:
    return [r.__dict__ for r in caplog.records if r.message == "outage_detector.window"]


def test_chronic_orgs_are_logged_but_still_vote_by_default(
    client: Client, caplog: pytest.LogCaptureFixture
) -> None:
    warm_baseline(client, "stripe")
    write_window(client, "stripe", W0, healthy=190, failing=10)
    make_chronic(client, "stripe", range(191, 201))
    start_at(client, W0)

    with caplog.at_level(logging.INFO, logger="sentry.outage_detector.detector"):
        detector(client).score_ready_windows(W0 + WINDOW + 10)

    assert states(client) == {"stripe": Status.ABNORMAL}
    [log] = window_logs(caplog)
    assert (log["active"], log["failing"], log["chronic"], log["chronic_failing"]) == (
        200,
        10,
        10,
        10,
    )
    rows = [row for log in org_logs(caplog) for row in log["orgs"]]
    assert sorted(row[0] for row in rows if row[-1]) == list(range(191, 201))


def test_excluded_chronic_orgs_leave_the_score_and_baseline_but_stay_active(
    client: Client, caplog: pytest.LogCaptureFixture
) -> None:
    warm_baseline(client, "stripe")
    write_window(client, "stripe", W0, healthy=190, failing=10)
    make_chronic(client, "stripe", range(191, 201))
    start_at(client, W0)

    with caplog.at_level(logging.INFO, logger="sentry.outage_detector.detector"):
        detector(client, sample=lambda: 0.0, exclude_chronic_orgs=True).score_ready_windows(
            W0 + WINDOW + 10
        )

    assert states(client) == {}
    [log] = window_logs(caplog)
    assert (log["active"], log["failing"], log["chronic"], log["chronic_failing"]) == (
        190,
        0,
        10,
        10,
    )
    stripe = baseline(client, "stripe")
    assert (stripe.windows, stripe.active, stripe.failing) == (4, 200_400 + 190, 2_004)
    assert stripe.recent_active == (200, 200, 200, 200_000)
    # Chronic orgs keep getting votes, so they can recover.
    assert len(stored_failure_rates(client, "stripe")) == 200


@django_db_all
@pytest.mark.parametrize(
    ("exclude", "expected"), [(False, {"stripe": Status.ABNORMAL}), (True, {})]
)
def test_run_detector_reads_exclude_chronic_orgs(
    exclude: bool, expected: dict[str, Status]
) -> None:
    client = redis.redis_clusters.get("default")
    warm_baseline(client, "stripe")
    write_window(client, "stripe", W0, healthy=190, failing=10)
    make_chronic(client, "stripe", range(191, 201))
    start_at(client, W0)

    with override_options({**DETECTOR_OPTIONS, "outage_detector.exclude_chronic_orgs": exclude}):
        run_detector(W0 + WINDOW + 10)

    assert states(client) == expected


def test_chronic_orgs_count_toward_min_active_orgs(client: Client) -> None:
    # Usually 20 active orgs, at a 1% failing share.
    for active, failing in ((20_000, 200), (20, 0), (20, 0)):
        records = [WindowRecord("stripe", active, failing, usable=True)]
        record_windows(client, WINDOW, "backend", W0 - 25 * 3600, records, SETTINGS)
    # 40 active orgs, but only 28 without the chronic ones.
    write_window(client, "stripe", W0, healthy=30, failing=10)
    make_chronic(client, "stripe", range(1, 13))
    start_at(client, W0)

    detector(client, exclude_chronic_orgs=True).score_ready_windows(W0 + WINDOW + 10)

    assert states(client) == {"stripe": Status.SUSPECTED}


def test_a_confirmed_outage_with_only_chronic_orgs_left_doesnt_resolve(client: Client) -> None:
    # Usually 20 active orgs.
    for active, failing in ((20_000, 200), (20, 0), (20, 0)):
        records = [WindowRecord("stripe", active, failing, usable=True)]
        record_windows(client, WINDOW, "backend", W0 - 25 * 3600, records, SETTINGS)
    confirmed = OutageState(status=Status.CONFIRMED, started_at=W0 - 600, scored_at=W0 - WINDOW)
    save_states(client, state_key(WINDOW, "backend"), W0 - WINDOW, {"stripe": confirmed})
    # The other orgs stop calling it, and the chronic ones keep failing past resolve_seconds.
    make_chronic(client, "stripe", range(1, 13))
    windows = 12
    for i in range(windows):
        write_window(client, "stripe", W0 + i * WINDOW, healthy=0, failing=12)
    start_at(client, W0)

    for i in range(windows):
        detector(client, exclude_chronic_orgs=True).score_ready_windows(W0 + (i + 1) * WINDOW + 10)

    assert windows * WINDOW > SETTINGS.resolve_seconds
    assert states(client) == {"stripe": Status.CONFIRMED}


@pytest.mark.parametrize(
    "old_status,failing,frozen",
    [
        (Status.HEALTHY, 0, False),
        # The window turns it abnormal.
        (Status.HEALTHY, 10, True),
        (Status.ABNORMAL, 0, True),
        (Status.SUSPECTED, 0, True),
        (Status.CONFIRMED, 0, True),
    ],
)
def test_failure_rates_stay_put_while_a_dependency_is_open(
    client: Client, old_status: Status, failing: int, frozen: bool
) -> None:
    warm_baseline(client, "stripe")
    if old_status is not Status.HEALTHY:
        old = OutageState(
            status=old_status, started_at=W0 - 600, scored_at=W0 - WINDOW, suspect_at=W0 - WINDOW
        )
        save_states(client, state_key(WINDOW, "backend"), W0 - WINDOW, {"stripe": old})
    write_window(client, "stripe", W0, healthy=200 - failing, failing=failing)
    start_at(client, W0)

    detector(client).score_ready_windows(W0 + WINDOW + 10)

    assert bool(stored_failure_rates(client, "stripe")) is not frozen


def test_a_failed_save_doesnt_write_failure_rates(client: Client) -> None:
    write_window(client, "stripe", W0, healthy=1, failing=1)
    start_at(client, W0)

    with (
        mock.patch.object(detector_module, "save_states", side_effect=TimeoutError),
        pytest.raises(TimeoutError),
    ):
        detector(client).score_ready_windows(W0 + WINDOW + 10)
    assert stored_failure_rates(client, "stripe") == {}

    detector(client).score_ready_windows(W0 + WINDOW + 10)

    assert stored_failure_rates(client, "stripe") == {
        "1": f"{W0}:1.0000:0.0000:{W0}",
        "2": f"{W0}:1.0000:1.0000:{W0}",
    }
