from collections.abc import Callable
from datetime import timedelta

import pytest

from sentry.anomaly_detection.contracts import (
    HOUR,
    Hour,
    Metric,
    Minute,
    SeriesKey,
    Signal,
    first_minute,
    hour_of,
    level_of,
    utc_minute,
)
from sentry.anomaly_detection.evaluation.baseline import Baseline, BaselineConfig
from sentry.anomaly_detection.evaluation.series import HourSeries, MinuteSeries
from sentry.anomaly_detection.inputs.shapes import DAY, compute, day_of

START = utc_minute(2024, 1, 8, 12)
REQUESTS = SeriesKey(1, "prod", Signal.REQUESTS, Metric.COUNT)
LATENCY = SeriesKey(1, "prod", Signal.OUTBOUND_DB, Metric.P95_DURATION, "catalog-db")
FAILURES = SeriesKey(1, "prod", Signal.ENDPOINTS, Metric.FAILURE_RATE, "/api/task")


def minute(i: int) -> Minute:
    return START + timedelta(minutes=i)


def points(start: int, end: int, value: float | None) -> MinuteSeries:
    return dict.fromkeys((minute(i) for i in range(start, end)), value)


def history(value_at: Callable[[Hour], float | None]) -> HourSeries:
    """Hourly values over the 15 days before START's day."""
    first = day_of(START) - 15 * DAY
    return {first + index * HOUR: value_at(first + index * HOUR) for index in range(15 * 24)}


def shaped(key: SeriesKey, hourly: HourSeries, at: Minute = START) -> Baseline:
    return Baseline(compute({key: hourly}, day_of(at), [key.project_id]).series)


def test_history_scales_level_by_hour_and_prefers_same_day_type() -> None:
    hourly: HourSeries = {hour_of(START) - timedelta(days=i, hours=1): 100.0 for i in range(1, 15)}
    # Three weekdays and four weekend days, so ignoring day type would pick the weekend value.
    hourly |= {hour_of(START) - timedelta(days=i): 20_000.0 for i in (1, 2, 8, 9)}
    hourly |= {hour_of(START) - timedelta(days=i): 200.0 for i in (3, 4, 5)}
    baseline = shaped(REQUESTS, hourly)
    ev = baseline.expected(REQUESTS, points(-60, 0, 10.0), START, set())
    assert ev is not None
    assert ev.expected == 20.0
    assert ev.sigma == pytest.approx(0.1)
    assert ev.lower < ev.expected < ev.upper


def test_hour_without_history_carries_the_previous_hours_shape() -> None:
    # The target hour has no history, and the hour before it is far quieter than the scale.
    baseline = shaped(REQUESTS, history(lambda hour: {11: 50.0, 12: None}.get(hour.hour, 1000.0)))
    ev = baseline.expected(REQUESTS, points(-60, 0, 1.0), START, set())
    assert ev is not None
    assert ev.expected == pytest.approx(1.0)


def test_quiet_count_hour_does_not_expect_the_previous_hours_volume() -> None:
    baseline = shaped(REQUESTS, history(lambda hour: {11: 50.0, 12: 0.0}.get(hour.hour, 1000.0)))
    ev = baseline.expected(REQUESTS, points(-60, 0, 1.0), START, set())
    assert ev is not None
    assert ev.expected < 0.1
    assert ev.lower == 0.0  # An empty minute in the usually empty hour is not a drop.


def test_weekend_shape_uses_two_weekends_when_available() -> None:
    saturday = hour_of(START) + timedelta(days=5)
    hourly: HourSeries = {}
    for i in range(1, 15):
        day = saturday - timedelta(days=i)
        hourly[day] = 20.0 if day.weekday() >= 5 else 100.0
    # Shapes are relative to the scale (the weekday median, 100), and stored to within half a
    # 4.4% step.
    assert shaped(REQUESTS, hourly, first_minute(saturday)).shape(
        REQUESTS, saturday
    ) == pytest.approx(0.2, rel=0.022)


def test_level_frozen_before_shapes_exist_keeps_its_units() -> None:
    unshaped = Baseline({})
    frozen = unshaped.expected(REQUESTS, points(-60, 0, 10.0), START, set())
    assert frozen is not None
    level = level_of(frozen.expected, unshaped.shape(REQUESTS, hour_of(START)))
    # A later daily build stores a flat shape at 600 per hour.
    projected = shaped(REQUESTS, history(lambda _: 600.0)).anchored(
        REQUESTS, START, level, frozen.sigma, frozen.point_count
    )
    assert projected.expected == 10.0


def test_excluded_minutes_are_replaced_from_before_the_window() -> None:
    series = points(-120, 0, 10.0) | points(-5, 0, 1000.0)
    ev = Baseline({}).expected(REQUESTS, series, START, set(points(-5, 0, None)))
    assert ev is not None
    assert ev.point_count == 60
    assert ev.expected == 10.0


def test_replacements_stop_where_stored_shapes_start() -> None:
    t = first_minute(day_of(START)) + timedelta(minutes=30)
    window: MinuteSeries = {t - timedelta(minutes=i): 10.0 for i in range(1, 61)}
    # The only replacements precede the first hour the shapes cover.
    first_hour = day_of(t) - DAY
    earlier: MinuteSeries = {
        first_minute(first_hour) - timedelta(minutes=i): 10.0 for i in range(1, 61)
    }
    series = window | earlier
    assert Baseline({}).expected(REQUESTS, series, t, set(window)) is not None
    baseline = shaped(REQUESTS, history(lambda _: 600.0), t)
    assert baseline.expected(REQUESTS, series, t, set(window)) is None


def test_band_edges_are_k_sigmas_from_expected() -> None:
    ev = Baseline({}).expected(REQUESTS, points(-60, 0, 10.0), START, set())
    assert ev is not None
    k = BaselineConfig().k
    assert ev.zscore(ev.expected) == 0.0
    assert ev.zscore(ev.upper) == pytest.approx(k)
    assert ev.zscore(ev.lower) == pytest.approx(-k)


def test_warmup_requires_observations_and_widens_band() -> None:
    baseline = Baseline({})
    assert baseline.expected(LATENCY, points(-9, 0, 20.0), START, set()) is None
    few = baseline.expected(LATENCY, points(-10, 0, 20.0), START, set())
    full = baseline.expected(LATENCY, points(-60, 0, 20.0) | {minute(-5): 1000.0}, START, set())
    assert few is not None and full is not None
    assert few.expected == full.expected == 20.0
    assert few.upper > full.upper
    assert full.sigma == pytest.approx(0.1)


def test_mostly_zero_share_uses_sample_weighted_level() -> None:
    values = points(-10, 0, 0.0) | {minute(-1): 0.5, minute(-2): 1.0}
    samples = points(-10, 0, 10.0) | {minute(-1): 20.0, minute(-2): 40.0}
    ev = Baseline({}).expected(
        FAILURES, values, START, set(), weights=samples, pending={minute(-2)}
    )
    assert ev is not None
    assert ev.expected == pytest.approx(0.1)  # 10 failures in 100 spans; pending minute omitted.


def test_mostly_zero_share_without_samples_averages_minutes() -> None:
    values = points(-10, 0, 0.0) | {minute(-1): 0.5, minute(-2): 1.0}
    ev = Baseline({}).expected(FAILURES, values, START, set())
    assert ev is not None
    assert ev.expected == pytest.approx(0.15)
