from __future__ import annotations

import pytest

from sentry.anomaly_detection.inputs.measurements import SeriesQuery
from sentry.seer.anomaly_context.comparison import compare
from sentry.seer.anomaly_context.types import MeasuredSeries, SeriesComparison
from sentry.seer.anomaly_context.windows import MinuteReadings
from tests.sentry.seer.anomaly_context.test_helpers import WINDOWS, minute, readings

ERRORS = MeasuredSeries(dataset="errors", aggregate="count()", query="")
A_DAY = 24 * 60


def _compare(measured: MinuteReadings) -> SeriesComparison:
    return compare(ERRORS, measured, None, WINDOWS, label="errors")


def test_a_spike_is_compared_with_the_hour_and_the_day_before() -> None:
    compared = _compare(
        readings([10, 20, 30], hour_before=2, earlier={-A_DAY: 4, -A_DAY + 1: 8, -A_DAY + 30: 99})
    )

    assert compared["incident_values"] == [10, 20, 30]
    assert (compared["incident_mean"], compared["incident_peak"]) == (20, 30)
    assert (compared["last_15m_mean"], compared["last_15m_samples"]) == (20, 60)
    assert (compared["baseline_mean"], compared["baseline_max"]) == (2, 2)
    assert compared["ratio_to_baseline_mean"] == 10
    # Only the same ten minutes of the day before.
    assert (compared["day_before_mean"], compared["day_before_peak"]) == (6, 8)
    assert compared["summary"].startswith("errors per minute: incident mean 20, peak 30, ")


def test_a_minute_without_a_reading_stays_a_gap() -> None:
    measured = readings([5, None, 7, 1], hour_before=1)
    del measured.values[minute(1)]
    still_arriving = MinuteReadings(measured.values, measured.samples, frozenset({minute(3)}))

    compared = _compare(still_arriving)

    assert compared["incident_values"] == [5, None, 7]
    assert compared["incident_mean"] == 6


def test_a_rate_is_unknown_without_requests() -> None:
    requests = SeriesQuery(dataset="spans", aggregate="count()", query="")
    compared = compare(
        MeasuredSeries(dataset="errors", aggregate="count()", query="", per=requests),
        readings([5, 5]),
        readings([10, 0], hour_before=10),
        WINDOWS,
        label="errors per request",
    )

    assert compared["incident_values"] == [0.5, None]
    assert compared["last_15m_samples"] == 10


def test_earlier_bursts_join_close_minutes_and_keep_the_highest() -> None:
    compared = _compare(
        readings([100], hour_before=1, earlier={-600: 80, -596: 95, -590: 85, -300: 79})
    )

    bursts = compared["earlier_bursts"]
    assert bursts is not None
    assert (bursts["count"], bursts["typical_minute"], bursts["minutes_with_data"]) == (2, 1, 64)
    assert bursts["largest"] == {"at": "2025-01-02T02:04:00", "peak": 95, "samples": 95}
    assert [burst["peak"] for burst in bursts["latest"]] == [95, 85]


@pytest.mark.parametrize("incident", [0, 10])
def test_a_drop_or_an_ordinary_peak_has_no_bursts_to_compare(incident: float) -> None:
    assert _compare(readings([incident], hour_before=10))["earlier_bursts"] is None
