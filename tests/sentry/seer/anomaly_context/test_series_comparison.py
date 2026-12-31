from datetime import timedelta

from sentry.anomaly_detection.inputs.measurements import FiringSeries
from sentry.seer.anomaly_context.incident_windows import IncidentWindows
from sentry.seer.anomaly_context.series_comparison import MeasuredSeries
from tests.sentry.seer.anomaly_context.test_helpers import START, WINDOWS, readings

ERRORS = FiringSeries(dataset="errors", aggregate="count()", query="")
SPANS = FiringSeries(dataset="spans", aggregate="count()", query="")


def test_bursts_cover_the_full_day_and_group_high_minutes_within_five_minutes() -> None:
    history = readings({-1441: 999, -1440: 80, -605: 95, -600: 98, -300: 79, -60: 3, -1: 1, 0: 100})
    compared = MeasuredSeries(ERRORS, history).compare(WINDOWS)

    assert compared["baseline_mean"] == 2
    assert compared["preceding_24h_mean"] == (80 + 95 + 98 + 79 + 3 + 1) / 6
    assert compared["preceding_24h_peak"] == 98
    bursts = compared["earlier_bursts"]
    assert bursts is not None
    assert bursts["count"] == 2
    assert [burst["peak"] for burst in bursts["latest"]] == [80, 98]


def test_ordinary_traffic_does_not_count_as_a_recurring_spike() -> None:
    compared = MeasuredSeries(ERRORS, readings({-1: 10, 0: 10})).compare(WINDOWS)
    assert compared["earlier_bursts"] is None


def test_missing_minutes_stay_unknown() -> None:
    compared = MeasuredSeries(ERRORS, readings({1: 5, 3: 7})).compare(WINDOWS)

    assert compared["incident_values"] == [None, 5, None, 7]
    assert compared["incident_mean"] == 6


def test_rate_needs_requests_in_the_same_minute() -> None:
    rate = FiringSeries(dataset="errors", aggregate="count()", query="", per=SPANS)
    errors = readings({-1: 10, 0: 40, 1: 50, 2: 50})
    requests = readings({-1: 50, 0: 400, 1: 0})

    compared = MeasuredSeries(rate, errors, requests).compare(WINDOWS)

    assert compared["incident_values"] == [0.1, None, None]
    assert compared["baseline_mean"] == 0.2


def test_a_start_inside_a_minute_keeps_that_minute_in_the_incident() -> None:
    windows = IncidentWindows.from_start(
        START + timedelta(seconds=40), now=START + timedelta(minutes=10)
    )
    compared = MeasuredSeries(ERRORS, readings({-1: 1, 0: 5})).compare(windows)

    assert compared["incident_peak"] == 5
    assert compared["baseline_max"] == 1


def test_an_incident_longer_than_a_day_is_not_compared_with_itself() -> None:
    windows = IncidentWindows.from_start(START, now=START + timedelta(hours=30))
    last_minute = 30 * 60 - 1
    compared = MeasuredSeries(ERRORS, readings({-1: 1, 0: 50, last_minute: 20})).compare(windows)

    assert compared["incident_peak"] == 50
    assert compared["last_15m_mean"] == 20
    assert compared["incident_samples"] == 70
    assert compared["baseline_max"] == compared["preceding_24h_peak"] == 1
