from collections.abc import Callable
from datetime import timedelta

import pytest

from sentry.anomaly_detection.contracts import (
    ChangeType,
    Episode,
    Metric,
    Minute,
    SeriesKey,
    Signal,
    episode_key,
    hour_of,
    utc_minute,
)
from sentry.anomaly_detection.evaluation.baseline import Baseline
from sentry.anomaly_detection.evaluation.rate_shifts import RateShiftTracker, RateShiftTrackerConfig
from sentry.anomaly_detection.evaluation.series import HourSeries, MinuteSeries
from sentry.anomaly_detection.inputs.shapes import compute, day_of

START = utc_minute(2024, 1, 8, 12)
REQUESTS = SeriesKey(1, "prod", Signal.REQUESTS, Metric.COUNT)
ERRORS = SeriesKey(1, "prod", Signal.ERRORS, Metric.COUNT)
ERROR_RATE = SeriesKey(1, "prod", Signal.ERROR_RATE, Metric.ERRORS_PER_REQUEST)
FAILED_RATE = SeriesKey(1, "prod", Signal.FAILED_RATE, Metric.FAILED_PER_REQUEST)
# Origin of the step tests below; their series are built per minute from it.
T0 = utc_minute(2024, 11, 4, 8)
MINUTE = timedelta(minutes=1)


def minute(i: int) -> Minute:
    return START + timedelta(minutes=i)


def points(start: int, end: int, value: float | None) -> MinuteSeries:
    return dict.fromkeys((minute(i) for i in range(start, end)), value)


def shaped(key: SeriesKey, hourly: HourSeries, at: Minute = START) -> Baseline:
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
    detector = RateShiftTracker(series, Baseline({}), RateShiftTrackerConfig(persist=2))
    assert detector.step(minute(185)) == []
    assert detector.state[ERROR_RATE].hits == 1
    counts = series[ERRORS]
    series[ERRORS] = points(0, 220, None)
    assert detector.step(minute(190)) == []
    series[ERRORS] = counts
    assert detector.step(minute(195)) == []
    assert detector.state[ERROR_RATE].hits == 1


def test_change_point_expires_at_hold_while_traffic_is_too_low_to_measure() -> None:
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
    # The shift grows to a new peak, then the whole window at hold expiry is below
    # min_requests, so recovery cannot be measured.
    [(updated, peaked), (expire, expired)] = [
        action for i in range(200, 400) for action in detector.step(minute(i))
    ]
    assert (updated, expire) == ("update", "expire")
    assert peaked.peak_ratio > episode.peak_ratio
    assert expired == peaked.replace(ended_at=hold_until)


def test_change_point_recovery_uses_the_same_seasonal_scale_as_open() -> None:
    # A high-rate hour falls out of the window while the 50% regression is still present.
    hourly: HourSeries = {
        hour_of(START) + timedelta(hours=hour, days=-day): 0.008 if hour == 0 else 0.002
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
    [(close, closed)] = [action for i in range(200, 240) for action in detector.step(minute(i))]
    assert close == "close"
    assert episode_key(closed) == episode_key(episode)
    assert hold_until is not None and closed.ended_at is not None
    assert closed.ended_at < hold_until  # Recovered, not held at the new level.


def rates(
    error_count: Callable[[int], float], *, minutes: int = 300
) -> dict[SeriesKey, MinuteSeries]:
    errors: MinuteSeries = {T0 + i * MINUTE: error_count(i) for i in range(minutes)}
    return {
        REQUESTS: dict.fromkeys(errors, 10_000.0),
        ERRORS: errors,
        ERROR_RATE: {
            ts: value / 10_000 if value is not None else None for ts, value in errors.items()
        },
    }


@pytest.mark.parametrize("spike_height", [0, 200])
def test_quiet_data_and_short_spikes_do_not_open_change_points(spike_height: int) -> None:
    series = rates(lambda i: 20 + i % 5 + (spike_height if 170 <= i < 180 else 0))
    detector = RateShiftTracker(series, Baseline({}))

    assert not [action for t in series[ERROR_RATE] for action in detector.step(t)]


def test_sustained_step_opens_then_closes_on_recovery() -> None:
    series = rates(lambda i: 20 + i % 5 + (12 if 170 <= i < 240 else 0))
    detector = RateShiftTracker(series, Baseline({}))

    [(opened_action, opened), (closed_action, closed)] = [
        action for t in series[ERROR_RATE] for action in detector.step(t)
    ]

    assert opened_action == "open"
    assert closed_action == "close"
    assert episode_key(closed) == episode_key(opened)
    assert opened.change_type == ChangeType.CHANGE_POINT
    assert opened.start == T0 + 170 * MINUTE
    # Raised minutes after the onset are left out of the pre-change rate.
    assert opened.expected == pytest.approx(0.0022, rel=0.01)
    assert 1.4 < opened.open_ratio < 1.7
    assert closed.ended_at == T0 + 255 * MINUTE


def test_regression_after_recovery_opens_a_new_change_point() -> None:
    series = rates(
        lambda i: 20 + i % 5 + (12 if 170 <= i < 240 else 0) + (30 if i >= 260 else 0),
        minutes=400,
    )
    detector = RateShiftTracker(series, Baseline({}))

    actions = [action for t in series[ERROR_RATE] for action in detector.step(t)]

    assert [kind for kind, _ in actions] == ["open", "close", "open"]
    (_, first), _, (_, second) = actions
    assert second is not first
    assert second.start == T0 + 260 * MINUTE


def test_expire_resets_detection_but_keeps_spike_exclusions() -> None:
    series = rates(lambda i: 20 + i % 5 + (12 if i >= 170 else 0), minutes=220)
    detector = RateShiftTracker(series, Baseline({}))
    [(_, episode)] = [action for t in series[ERROR_RATE] for action in detector.step(t)]
    at = T0 + 219 * MINUTE
    spike = Episode(ERROR_RATE, ChangeType.SPIKE, T0 + 210 * MINUTE, 0.004, 0.002, 0.9)
    detector.note_spike(spike, at)

    assert detector.expire(ERROR_RATE, at) == episode.replace(ended_at=at)
    state = detector.state[ERROR_RATE]
    assert (state.open, state.hold_until, state.hits) == (None, None, 0)
    assert len(state.spike_minutes) == 10
    assert state.spike_seen == at
    assert detector.expire(ERROR_RATE, at) is None


def test_tracking_is_scoped_by_project() -> None:
    series = rates(lambda i: 20 + i % 5 + (12 if i >= 170 else 0), minutes=220)
    detector = RateShiftTracker(series, Baseline({}))
    other_project = ERROR_RATE._replace(project_id=2)
    series.update({key._replace(project_id=2): values for key, values in list(series.items())})

    assert detector.refresh(project_id=1) == 0
    assert detector.refresh(project_id=2) == 1
    opened = [
        episode.key
        for t in series[ERROR_RATE]
        for action, episode in detector.step(t, project_id=2)
        if action == "open"
    ]
    assert opened == [other_project]
    assert detector.open_keys() == {other_project}

    detector.drop_projects({1})
    assert list(detector.state) == [ERROR_RATE]


def test_error_rate_step_from_zero_uses_an_event_count_floor() -> None:
    series = rates(lambda i: 3.0 if i >= 170 else 0.0, minutes=240)
    detector = RateShiftTracker(series, Baseline({}))

    [episode] = [
        episode
        for t in series[ERROR_RATE]
        for action, episode in detector.step(t)
        if action == "open"
    ]

    assert 2.5 < episode.open_ratio <= 4.0  # Three extra errors against the one-event floor.


def test_long_spike_does_not_open_a_duplicate_change_point() -> None:
    series = rates(lambda i: 20 + i % 5 + (40 if i >= 170 else 0), minutes=400)
    detector = RateShiftTracker(series, Baseline({}))
    spike = Episode(ERROR_RATE, ChangeType.SPIKE, T0 + 170 * MINUTE, 60.0, 20.0, 0.9)

    for i in range(170):
        assert detector.step(T0 + i * MINUTE) == []
    for i in range(170, 400):
        t = T0 + i * MINUTE
        detector.note_spike(spike, t)
        assert detector.step(t) == []

    assert len(detector.state[ERROR_RATE].spike_minutes) == 150


@pytest.mark.parametrize(("sampled_requests", "opens"), [(300.0, False), (1_000.0, True)])
def test_failed_request_steps_require_sampled_excess(sampled_requests: float, opens: bool) -> None:
    # Failures triple from 0.2% to 0.6% of requests: 1.2 extra sampled failures a minute out
    # of 300 sampled requests, or 4 out of 1,000. Only the latter is enough evidence.
    counts: MinuteSeries = {T0 + i * MINUTE: 20.0 if i < 170 else 60.0 for i in range(240)}
    series: dict[SeriesKey, MinuteSeries] = {
        SeriesKey(1, "prod", Signal.REQUESTS, Metric.COUNT): dict.fromkeys(counts, 10_000.0),
        SeriesKey(1, "prod", Signal.REQUESTS, Metric.COUNT_SAMPLE): dict.fromkeys(
            counts, sampled_requests
        ),
        SeriesKey(1, "prod", Signal.FAILED_REQUESTS, Metric.COUNT): counts,
        FAILED_RATE: dict.fromkeys(counts, None),
    }
    detector = RateShiftTracker(series, Baseline({}))

    actions = [action for t in counts for action, _ in detector.step(t)]

    assert ("open" in actions) == opens
