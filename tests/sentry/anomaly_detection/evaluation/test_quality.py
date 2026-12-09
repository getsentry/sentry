from datetime import timedelta

import pytest

from sentry.anomaly_detection.contracts import Metric, SeriesKey, Signal, utc_minute
from sentry.anomaly_detection.evaluation import quality
from sentry.anomaly_detection.evaluation.series import MinuteSeries, samples_key

T0 = utc_minute(2024, 11, 4, 8)
MINUTE = timedelta(minutes=1)
FLAPPY = SeriesKey(1, "prod", Signal.ENDPOINTS, Metric.P95_DURATION, "/flappy")


def test_quality_flags_zero_p95_at_the_inclusive_thresholds() -> None:
    series: dict[SeriesKey, MinuteSeries] = {
        FLAPPY: {T0 + i * MINUTE: 0.0 if i < 15 else 120.0 for i in range(30)},
        samples_key(FLAPPY): {T0 + i * MINUTE: 20.0 for i in range(30)},
    }

    assessment = quality.assess_p95_quality(series)

    assert assessment.healthy == set()
    assert set(assessment.broken) == {FLAPPY}
    assert "0ms in 50% of minutes despite ~20 sampled spans/min" in assessment.broken[FLAPPY]


@pytest.mark.parametrize(
    ("minute_count", "sample_count", "zero_minutes", "healthy"),
    [(29, 20.0, 29, set()), (30, 19.0, 30, set()), (30, None, 30, set()), (30, 20.0, 14, {FLAPPY})],
)
def test_quality_leaves_healthy_or_insufficiently_sampled_series_alone(
    minute_count: int,
    sample_count: float | None,
    zero_minutes: int,
    healthy: set[SeriesKey],
) -> None:
    series: dict[SeriesKey, MinuteSeries] = {
        FLAPPY: {T0 + i * MINUTE: 0.0 if i < zero_minutes else 120.0 for i in range(minute_count)},
        samples_key(FLAPPY): {T0 + i * MINUTE: sample_count for i in range(minute_count)},
    }

    assert quality.assess_p95_quality(series) == quality.P95Assessment(broken={}, healthy=healthy)
