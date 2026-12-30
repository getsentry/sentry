from datetime import timedelta

import pytest

from sentry.anomaly_detection.inputs.measurements import FiringSeries
from sentry.seer.anomaly_context.incident_windows import IncidentWindows
from sentry.seer.anomaly_context.series_comparison import MeasuredSeries
from sentry.seer.anomaly_context.snuba_measurements import MinuteReading, UniqueUsers
from tests.sentry.seer.anomaly_context.test_helpers import START, WINDOWS, minute, readings

ERRORS = FiringSeries(dataset="errors", aggregate="count()", query="")
USERS = FiringSeries(dataset="errors", aggregate="count_unique(user)", query="")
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
    assert compared["significance"]["passed"] is None  # No previous hour.


def test_rate_uses_pooled_traffic_and_only_minutes_with_usable_requests() -> None:
    rate = FiringSeries(dataset="errors", aggregate="count()", query="", per=SPANS)
    errors = readings({-2: 10, -1: 10, 0: 40, 1: 50, 2: 50})
    requests = readings({-2: 50, -1: 150, 0: 400, 1: 0})

    compared = MeasuredSeries(rate, errors, requests).compare(WINDOWS)

    assert compared["incident_values"] == [0.1, None, None]
    # At the previous rate of 20 errors per 200 requests, 400 requests predict 40 errors.
    significance = compared["significance"]
    assert significance["events"] == significance["expected"] == 40
    assert significance["passed"] is False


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
    assert compared["baseline_max"] == compared["preceding_24h_peak"] == 1


@pytest.mark.parametrize(
    ("before", "during", "passed"),
    [
        (0, 9, False),  # Too few events even against a quiet baseline.
        (16, 28, False),  # Exactly three standard deviations above baseline.
        (16, 29, True),
        (10, 0, True),  # A measured zero can establish a drop.
    ],
)
def test_count_significance(before: int, during: int, passed: bool) -> None:
    errors = readings({-2: before, -1: before, 0: during})
    compared = MeasuredSeries(ERRORS, errors).compare(WINDOWS)
    assert compared["significance"]["passed"] is passed


@pytest.mark.parametrize(
    ("users", "passed"),
    [
        (UniqueUsers(incident=1, before=0), False),  # One user in every minute.
        (UniqueUsers(incident=40, before=2), True),
        (UniqueUsers(incident=29, before=16), False),  # Both counts vary.
        (None, None),
    ],
)
def test_unique_users_are_not_added_up_across_minutes(
    users: UniqueUsers | None, passed: bool | None
) -> None:
    every_minute = readings({offset: float(offset >= 0) for offset in range(-60, 10)})
    compared = MeasuredSeries(USERS, every_minute, users=users).compare(WINDOWS)
    assert compared["incident_mean"] == 1
    assert compared["significance"]["passed"] is passed


def test_a_rate_per_unique_user_has_no_significance() -> None:
    rate = FiringSeries(dataset="errors", aggregate="count()", query="", per=USERS)
    errors, users = readings({-1: 1, 0: 50}), readings({-1: 1, 0: 1})
    compared = MeasuredSeries(rate, errors, users).compare(WINDOWS)
    assert compared["significance"]["passed"] is None


@pytest.mark.parametrize(
    ("before", "during", "passed"),
    [
        (MinuteReading(100, 5), MinuteReading(200, 200), False),  # Only 5% stored before.
        (MinuteReading(0, 0), MinuteReading(1000, 5), False),  # Only five observed spans.
        (MinuteReading(100, None), MinuteReading(200, 200), None),
    ],
)
def test_extrapolated_spans_need_observed_evidence(
    before: MinuteReading, during: MinuteReading, passed: bool | None
) -> None:
    spans = {minute(-1): before, minute(0): during}
    compared = MeasuredSeries(SPANS, spans).compare(WINDOWS)
    assert compared["significance"]["passed"] is passed


@pytest.mark.parametrize(("samples", "passed"), [(99, False), (100, True)])
def test_latency_significance_checks_sample_size_only(samples: int, passed: bool) -> None:
    p95 = FiringSeries(dataset="spans", aggregate="p95(span.duration)", query="")
    compared = MeasuredSeries(p95, {minute(0): MinuteReading(50, samples)}).compare(WINDOWS)
    assert compared["significance"]["passed"] is passed
