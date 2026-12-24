from __future__ import annotations

import pytest

from sentry.anomaly_detection.inputs.measurements import SeriesQuery
from sentry.seer.anomaly_context.seer_payload import ContextSeries, SeriesComparison
from sentry.seer.anomaly_context.series_comparison import MeasuredSeries
from sentry.seer.anomaly_context.snuba_measurements import MinuteReading, MinuteReadings
from tests.sentry.seer.anomaly_context.test_helpers import WINDOWS, minute, readings

ERRORS = ContextSeries(dataset="errors", aggregate="count()", query="")
SPANS = ContextSeries(dataset="spans", aggregate="count()", query="")
P95 = ContextSeries(dataset="spans", aggregate="p95(span.duration)", query="")
A_DAY = 24 * 60


def _compare(measured: MinuteReadings) -> SeriesComparison:
    return MeasuredSeries(ERRORS, measured).compare(WINDOWS)


def test_a_spike_is_compared_with_the_previous_hour_and_full_preceding_day() -> None:
    compared = _compare(
        readings(
            [10, 20, 30],
            hour_before=2,
            earlier={-A_DAY - 1: 999, -A_DAY: 4, -A_DAY + 1: 8, -A_DAY + 30: 99},
        )
    )

    assert compared["incident_values"] == [10, 20, 30]
    assert (compared["incident_mean"], compared["incident_peak"]) == (20, 30)
    assert (compared["last_15m_mean"], compared["last_15m_samples"]) == (20, 60)
    assert (compared["baseline_mean"], compared["baseline_max"]) == (2, 2)
    assert compared["ratio_to_baseline_mean"] == 10
    # The peak is outside yesterday's matching ten minutes but within the preceding day.
    assert compared["preceding_24h_mean"] == (60 * 2 + 4 + 8 + 99) / 63
    assert compared["preceding_24h_peak"] == 99
    assert "Preceding 24h mean 3.67, peak 99" in compared["summary"]


def test_a_minute_without_a_reading_stays_a_gap() -> None:
    measured = readings([None, 5, None, 7, 1], hour_before=1)
    del measured[minute(0)]
    del measured[minute(2)]
    measured[minute(4)] = MinuteReading(1, 1, incomplete=True)

    compared = _compare(measured)

    assert compared["incident_values"] == [None, 5, None, 7]
    assert compared["incident_mean"] == 6


def test_a_rate_is_unknown_without_requests() -> None:
    requests = SeriesQuery(dataset="spans", aggregate="count()", query="")
    traffic = readings([10, 0, 5], hour_before=10)
    traffic[minute(2)] = MinuteReading(5, 5, incomplete=True)
    compared = MeasuredSeries(
        ContextSeries(dataset="errors", aggregate="count()", query="", per=requests),
        readings([5, 5, 5], hour_before=1),
        traffic,
    ).compare(WINDOWS)

    assert compared["incident_values"] == [0.5, None, None]
    assert compared["last_15m_samples"] == 10
    assert compared["significance"]["events"] == 5
    assert compared["significance"]["expected"] == 1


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


@pytest.mark.parametrize(
    ("series", "measured", "passed", "reason"),
    [
        pytest.param(
            ERRORS, readings([50] * 10, hour_before=10), True, "more than chance", id="spike"
        ),
        pytest.param(
            ERRORS, readings([0] * 10, hour_before=10), True, "fewer than chance", id="drop"
        ),
        pytest.param(
            ERRORS,
            readings([11] * 10, hour_before=10),
            False,
            "within what the previous hour explains",
            id="within chance",
        ),
        pytest.param(ERRORS, readings([9]), False, "under 10 events", id="too few events"),
        pytest.param(
            ERRORS,
            readings([0], hour_before=9),
            False,
            "under 10 expected observations",
            id="too few expected to drop",
        ),
        pytest.param(
            ERRORS,
            readings([5], hour_before=None),
            None,
            "no complete previous-hour buckets",
            id="no hour before",
        ),
        pytest.param(
            SPANS,
            readings([1000], sampled=0.005),
            False,
            "under 10 observed events",
            id="extrapolated from too few stored spans",
        ),
        pytest.param(
            SPANS,
            readings([1000], hour_before=10, sampled=None),
            None,
            "sample count was not reported",
            id="unknown samples",
        ),
        pytest.param(P95, readings([100]), True, "100 samples", id="enough samples"),
        pytest.param(P95, readings([99]), False, "under 100", id="too few samples"),
    ],
)
def test_significance(
    series: ContextSeries, measured: MinuteReadings, passed: bool | None, reason: str
) -> None:
    significance = MeasuredSeries(series, measured).compare(WINDOWS)["significance"]

    assert significance["passed"] is passed
    assert reason in significance["reason"]


def test_a_change_in_sampling_is_not_evidence() -> None:
    # 200 against 100 expected would pass on its own, but 1 in 100 was stored before.
    incident = readings([20] * 10, hour_before=10)
    for at in range(-60, 0):
        incident[minute(at)] = MinuteReading(10, 0.1)

    significance = MeasuredSeries(SPANS, incident).compare(WINDOWS)["significance"]

    assert significance["passed"] is False


def test_a_rate_expects_events_in_proportion_to_its_denominator() -> None:
    series = ContextSeries(dataset="errors", aggregate="count()", query="", per=SPANS)
    failures = readings([20] * 10, hour_before=10)

    twice_the_requests = MeasuredSeries(
        series, failures, readings([200] * 10, hour_before=100)
    ).compare(WINDOWS)["significance"]
    same_requests = MeasuredSeries(series, failures, readings([100] * 10, hour_before=100)).compare(
        WINDOWS
    )["significance"]

    assert (twice_the_requests["expected"], twice_the_requests["passed"]) == (200, False)
    assert (same_requests["expected"], same_requests["passed"]) == (100, True)
