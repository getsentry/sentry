from datetime import UTC, datetime, timedelta

import pytest

from sentry.anomaly_detection.contracts import ChangeType, Episode, Metric, SeriesKey, Signal
from sentry.anomaly_detection.evaluation.baseline import Baseline
from sentry.anomaly_detection.evaluation.rate_shifts import ChangePointConfig, RateShiftTracker
from sentry.anomaly_detection.evaluation.series import Series
from sentry.anomaly_detection.inputs.shapes import compute, day_of

START = datetime(2024, 1, 8, 12, tzinfo=UTC)
REQUESTS = SeriesKey(1, "prod", Signal.REQUESTS, Metric.COUNT)
ERRORS = SeriesKey(1, "prod", Signal.ERRORS, Metric.COUNT)
ERROR_RATE = SeriesKey(1, "prod", Signal.ERROR_RATE, Metric.ERRORS_PER_REQUEST)


def minute(i: int) -> datetime:
    return START + timedelta(minutes=i)


def points(start: int, end: int, value: float | None) -> Series:
    return dict.fromkeys((minute(i) for i in range(start, end)), value)


def shaped(key: SeriesKey, hourly: Series, at: datetime = START) -> Baseline:
    return Baseline(compute({key: hourly}, day_of(at), [key.project_id]).series)


def test_change_point_ignores_known_spikes_in_the_pooled_gate() -> None:
    series = {
        REQUESTS: points(0, 230, 10_000.0),
        ERRORS: points(0, 170, 20.0) | points(130, 135, 1000.0) | points(170, 230, 30.0),
        ERROR_RATE: points(0, 230, None),
    }
    detector = RateShiftTracker(series, Baseline({}))
    spike = Episode(ERROR_RATE, ChangeType.SPIKE, minute(130), 0.1, 0.002, 0.9)
    detector.note_spike(spike, minute(134))
    [(action, episode)] = [action for i in range(230) for action in detector.step(minute(i))]
    assert action == "open"
    assert episode.expected == pytest.approx(0.002, rel=0.01)
    assert episode.actual == 0.003


def test_uncovered_change_point_tick_resets_persistence() -> None:
    series = {
        REQUESTS: points(0, 220, 1000.0),
        ERRORS: points(0, 170, 20.0) | points(170, 220, 40.0),
        ERROR_RATE: points(0, 220, None),
    }
    detector = RateShiftTracker(series, Baseline({}), ChangePointConfig(persist=2))
    assert detector.step(minute(185)) == []
    assert detector.state[ERROR_RATE].hits == 1
    counts = series[ERRORS]
    series[ERRORS] = points(0, 220, None)
    assert detector.step(minute(190)) == []
    series[ERRORS] = counts
    assert detector.step(minute(195)) == []
    assert detector.state[ERROR_RATE].hits == 1


def test_change_point_hold_closes_while_traffic_is_too_low_to_measure() -> None:
    series = {
        REQUESTS: points(0, 200, 1000.0) | points(200, 400, 100.0),
        ERRORS: points(0, 170, 20.0) | points(170, 200, 40.0) | points(200, 400, 4.0),
        ERROR_RATE: points(0, 400, None),
    }
    detector = RateShiftTracker(series, Baseline({}))
    [(opened, episode)] = [action for i in range(200) for action in detector.step(minute(i))]
    assert opened == "open"
    hold_until = detector.state[ERROR_RATE].hold_until
    assert hold_until is not None
    # The whole window at hold expiry is below min_requests, so recovery cannot be measured.
    assert [action for i in range(200, 400) for action in detector.step(minute(i))] == [
        ("close", episode)
    ]
    assert episode.ended_at == hold_until


def test_change_point_recovery_uses_the_same_seasonal_scale_as_open() -> None:
    # A high-rate hour falls out of the window while the 50% regression is still present.
    hourly: Series = {
        START + timedelta(hours=hour, days=-day): 0.008 if hour == 0 else 0.002
        for day in range(1, 15)
        for hour in range(-3, 6)
    }
    errors = (
        points(-180, 0, 20.0)
        | points(0, 60, 80.0)
        | points(60, 65, 20.0)
        | points(65, 200, 30.0)
        | points(200, 240, 20.0)
    )
    detector = RateShiftTracker(
        {REQUESTS: points(-180, 240, 10_000.0), ERRORS: errors, ERROR_RATE: dict.fromkeys(errors)},
        shaped(ERROR_RATE, hourly),
    )
    [(opened, episode)] = [action for i in range(-180, 200) for action in detector.step(minute(i))]
    assert opened == "open"
    hold_until = detector.state[ERROR_RATE].hold_until
    assert [action for i in range(200, 240) for action in detector.step(minute(i))] == [
        ("close", episode)
    ]
    assert hold_until is not None and episode.ended_at is not None
    assert episode.ended_at < hold_until  # Recovered, not held at the new level.
