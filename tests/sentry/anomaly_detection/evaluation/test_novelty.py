import math
from datetime import timedelta

import pytest

from sentry.anomaly_detection.contracts import (
    ChangeType,
    Episode,
    Metric,
    Minute,
    SeriesKey,
    Signal,
    Size,
    utc_minute,
)
from sentry.anomaly_detection.evaluation.novelty import Novelty, mask_dim

T0 = utc_minute(2024, 11, 4, 8)
MINUTE = timedelta(minutes=1)
FLAPPY = SeriesKey(1, "prod", Signal.ENDPOINTS, Metric.P95_DURATION, "/flappy")
QUIET = SeriesKey(1, "prod", Signal.OUTBOUND_DB, Metric.P95_DURATION, "db")


def _episode(key: SeriesKey, start: Minute, ratio: float) -> Episode:
    return Episode(
        key,
        ChangeType.SLOWDOWN,
        start,
        ratio * 10,
        10,
        0.9,
        detected_at=start,
        peak_ratio=ratio,
        open_ratio=ratio,
    )


def observe_window(novelty: Novelty, key: SeriesKey, start: Minute, end: Minute) -> None:
    for offset in range((end - start) // MINUTE):
        novelty.observe(key, start + offset * MINUTE)


def test_quiet_series_stays_sensitive_after_days_of_history() -> None:
    novelty = Novelty()
    t = T0 + timedelta(days=4)
    observe_window(novelty, QUIET, T0, t)
    episode = _episode(QUIET, t, 1.5)

    verdict = novelty.judge(episode, Size(1.5), t)

    assert verdict.unusual
    assert verdict.similar == 0
    assert verdict.observed_days == 4.0
    assert verdict.days_between_similar == pytest.approx(12.0)
    # 0.25 default episodes per day, weighted as 2 days of data, gives a Gamma shape of 1/2.
    assert verdict.routine_probability == pytest.approx(math.erfc(math.sqrt(6 / 3)))


def test_limited_history_does_not_judge_an_episode_routine_on_the_mean_alone() -> None:
    novelty = Novelty()
    observe_window(novelty, QUIET, T0, T0 + timedelta(hours=14))
    novelty.record(_episode(QUIET, T0 + timedelta(hours=10), 21.0))
    t = T0 + timedelta(hours=14)
    episode = _episode(QUIET, t, 14.5)

    verdict = novelty.judge(episode, Size(14.5), t)

    assert verdict.similar == 1
    assert verdict.days_between_similar < 3.0
    assert verdict.routine_probability < 0.8
    assert verdict.unusual


def test_repeated_episodes_become_routine_but_a_larger_one_is_rare() -> None:
    novelty = Novelty()
    observe_window(novelty, FLAPPY, T0, T0 + timedelta(days=4))
    verdicts = []
    for i in range(30):
        start = T0 + timedelta(minutes=144 * i)
        episode = _episode(FLAPPY, start, 9.0)
        verdicts.append(novelty.judge(episode, Size(9.0), start))
        novelty.record(episode.replace(ended_at=start + 5 * MINUTE))

    assert verdicts[0].unusual
    assert all(not verdict.unusual for verdict in verdicts[3:])

    t = T0 + timedelta(days=3)
    latest = _episode(FLAPPY, t, 9.0)
    novelty.record(latest)
    routine = novelty.judge(latest, Size(9.0), t)
    assert not routine.unusual
    assert routine.similar == 30  # The episode cannot count itself as history.

    latest = latest.replace(peak_ratio=60.0)
    novelty.refresh(latest)
    rare = novelty.judge(latest, Size(60.0), t + 5 * MINUTE)
    assert rare.unusual
    assert rare.similar == 0

    next_episode = _episode(FLAPPY, t + 60 * MINUTE, 60.0)
    assert novelty.judge(next_episode, Size(60.0), next_episode.start).similar == 1


def test_peers_contribute_to_the_pooled_rate_but_flapping_peers_are_capped() -> None:
    novelty = Novelty()
    observe_window(novelty, FLAPPY, T0, T0 + timedelta(days=3))
    observe_window(novelty, QUIET, T0, T0 + timedelta(days=3))
    for i in range(30):
        start = T0 + timedelta(minutes=144 * i)
        novelty.record(_episode(FLAPPY, start, 9.0))
        novelty.record(_episode(QUIET, start, 9.0))
    t = T0 + timedelta(days=3)
    newcomer = SeriesKey(2, "prod", Signal.ENDPOINTS, Metric.P95_DURATION, "/new")
    episode = _episode(newcomer, t, 9.0)

    pooled = novelty.judge(episode, Size(9.0), t)
    cold = Novelty().judge(episode, Size(9.0), t)

    assert pooled.observed_days == cold.observed_days == 0.0
    assert pooled.pooled_rate == pytest.approx((6 + cold.pooled_rate) / 4)
    assert pooled.days_between_similar < cold.days_between_similar


def test_routine_size_can_become_unusual_by_duration() -> None:
    novelty = Novelty()
    observe_window(novelty, FLAPPY, T0, T0 + timedelta(days=4))
    for i in range(30):
        start = T0 + timedelta(minutes=144 * i)
        episode = _episode(FLAPPY, start, 9.0)
        novelty.record(episode)
        novelty.refresh(episode.replace(ended_at=start + 5 * MINUTE))

    t = T0 + timedelta(days=3)
    latest = _episode(FLAPPY, t, 9.0)
    novelty.record(latest)

    assert not novelty.judge(latest, Size(9.0), t).unusual
    short = novelty.judge_duration(latest, 5, t + 5 * MINUTE)
    assert not short.unusual
    assert short.similar == 30

    long = novelty.judge_duration(latest, 60, t + 60 * MINUTE)
    assert long.unusual
    assert long.similar == 0
    assert long.lasting_minutes == 60
    assert "lasting 60m+" in long.text()


def test_prune_preserves_lookback_boundary_and_observed_days() -> None:
    novelty = Novelty()
    boundary = T0 + timedelta(days=1)
    end = boundary + timedelta(days=14)
    observe_window(novelty, FLAPPY, T0, end)
    observe_window(novelty, QUIET, T0, end)
    novelty.record(_episode(FLAPPY, boundary - MINUTE, 20.0))
    retained = _episode(FLAPPY, boundary, 9.0)
    novelty.record(retained)
    novelty.record(_episode(QUIET, T0, 9.0))
    t = boundary + timedelta(days=14)
    episode = _episode(FLAPPY, t, 9.0)
    before = novelty.judge(episode, Size(9.0), t)
    assert before.similar == 1
    assert before.observed_days == 14.0

    novelty.prune(t)

    assert set(novelty.state.history) == {FLAPPY}
    assert novelty.state.history[FLAPPY] == [retained]
    assert novelty.judge(episode, Size(9.0), t) == before
    quiet = _episode(QUIET, t, 9.0)
    assert novelty.judge(quiet, Size(9.0), t).observed_days == 14.0


def test_capped_history_counts_only_coverage_since_the_earliest_kept_episode() -> None:
    # Hourly 2x slowdowns, plus a 9x slowdown twice a day.
    novelty = Novelty()
    end = T0 + timedelta(days=14)
    observe_window(novelty, FLAPPY, T0, end)
    for hour in range(14 * 24):
        start = T0 + timedelta(hours=hour)
        novelty.record(_episode(FLAPPY, start + 5 * MINUTE, 2.0))
        if hour % 12 == 0:
            novelty.record(_episode(FLAPPY, start + 30 * MINUTE, 9.0))

    novelty.cap_history(64)
    own = novelty.judge(_episode(FLAPPY, end, 9.0), Size(9.0), end)

    # The kept episodes cover only the last ~2.5 days. Dividing their 9x slowdowns by all
    # 14 observed days would make a twice-daily slowdown look unusual.
    complete_since = novelty.state.complete_since[FLAPPY]
    assert own.observed_days == pytest.approx((end - complete_since) / timedelta(days=1))
    assert own.similar == 5
    assert not own.unusual

    # Peers' exposure is limited the same way; their hits are capped at 2 per observed day.
    newcomer = SeriesKey(2, "prod", Signal.ENDPOINTS, Metric.P95_DURATION, "/new")
    episode = _episode(newcomer, end, 9.0)
    pooled = novelty.judge(episode, Size(9.0), end)
    cold = Novelty().judge(episode, Size(9.0), end)
    peer_hits = min(own.similar, 2 * own.observed_days)
    assert pooled.pooled_rate == pytest.approx(
        (peer_hits + cold.pooled_rate) / (own.observed_days + 1)
    )


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("worker-755cd44b5d-l78k5", "worker-*"),
        ("/runs/3f2a9c1e-1b2c-4d5e-8f90-123456789abc/", "/runs/*/"),
        ("blob/deadbeefcafe1234", "blob/*"),
        ("api.example.com", "api.example.com"),
    ],
)
def test_mask_dim_for_correlation_labels(value: str, expected: str) -> None:
    assert mask_dim(value) == expected


def test_gaps_do_not_count_as_quiet_history_or_episode_duration() -> None:
    novelty = Novelty()
    later = T0 + timedelta(hours=2)
    observe_window(novelty, FLAPPY, T0, T0 + 5 * MINUTE)
    novelty.record(_episode(FLAPPY, T0, 4.0).replace(ended_at=T0 + timedelta(hours=1)))
    episode = _episode(FLAPPY, later, 4.0)

    verdict = novelty.judge_duration(episode, 60, later)

    assert verdict.observed_days == pytest.approx(5 / 1440)
    assert verdict.similar == 0


def test_episodes_in_the_other_direction_are_not_similar() -> None:
    novelty = Novelty()
    observe_window(novelty, FLAPPY, T0, T0 + timedelta(days=4))
    for i in range(30):
        start = T0 + timedelta(minutes=144 * i)
        novelty.record(_episode(FLAPPY, start, 1 / 9).replace(ended_at=start + 60 * MINUTE))
    t = T0 + timedelta(days=3)

    routine_drop = novelty.judge(_episode(FLAPPY, t, 1 / 9), Size(9.0), t)
    assert not routine_drop.unusual
    assert routine_drop.similar == 30

    # Daily 9x drops say nothing about how often the series spikes 9x.
    spike = _episode(FLAPPY, t, 9.0)
    by_size = novelty.judge(spike, Size(9.0), t)
    assert by_size.unusual
    assert by_size.similar == 0

    by_duration = novelty.judge_duration(spike, 60, t + 60 * MINUTE)
    assert by_duration.unusual
    assert by_duration.similar == 0


def test_refresh_replaces_the_recorded_snapshot_of_an_episode() -> None:
    novelty = Novelty()
    earlier, current = _episode(FLAPPY, T0, 3.0), _episode(FLAPPY, T0 + timedelta(hours=1), 3.0)
    novelty.record(earlier)
    novelty.record(current)

    grown = current.replace(peak_ratio=9.0)
    novelty.refresh(grown)

    assert novelty.state.history[FLAPPY] == [earlier, grown]
    assert novelty.state.history[FLAPPY][1] is grown
