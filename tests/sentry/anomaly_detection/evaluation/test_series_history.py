from datetime import UTC, datetime, timedelta

from sentry.anomaly_detection.contracts import Metric, SeriesKey, Signal
from sentry.anomaly_detection.evaluation.baseline import Baseline
from sentry.anomaly_detection.evaluation.series import Series, samples_key
from sentry.anomaly_detection.evaluation.series_history import SeriesHistory

START = datetime(2024, 1, 8, 12, tzinfo=UTC)
ENDPOINT_P95 = SeriesKey(1, "prod", Signal.ENDPOINTS, Metric.P95_DURATION, "/checkout")


def minute(i: int) -> datetime:
    return START + timedelta(minutes=i)


def test_episode_held_between_its_thresholds_expires_after_chronic_hours() -> None:
    # 8ms jumps to 60ms, then settles at 18ms: still beyond the z threshold, so it never
    # recovers, but under the latency excess floor, so it never flags again either.
    end = 26 * 60
    p95: Series = {minute(i): 8.0 for i in range(-120, 0)}
    p95 |= {minute(i): 60.0 if i < 30 else 18.0 for i in range(0, end)}
    samples: Series = {t: 50.0 for t in p95}
    history = SeriesHistory({ENDPOINT_P95: p95, samples_key(ENDPOINT_P95): samples}, Baseline({}))
    rule = history.state.watched_rules[ENDPOINT_P95]

    actions = [
        action
        for i in range(-120, end)
        if (action := history.step_series(ENDPOINT_P95, rule, minute(i)))
    ]

    [(opened, episode), (expired, expired_episode)] = actions
    assert (opened, expired) == ("open", "expire")
    assert expired_episode is episode
    assert episode.ended_at == episode.start + timedelta(hours=24)
