from __future__ import annotations

import pytest

from sentry.anomaly_detection.inputs.measurements import SeriesQuery
from sentry.seer.anomaly_context.significance import check_significance
from sentry.seer.anomaly_context.windows import MinuteReadings
from tests.sentry.seer.anomaly_context.test_helpers import WINDOWS, readings

ERRORS = SeriesQuery(dataset="errors", aggregate="count()", query="")
SPANS = SeriesQuery(dataset="spans", aggregate="count()", query="")
P95 = SeriesQuery(dataset="spans", aggregate="p95(span.duration)", query="")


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
    series: SeriesQuery, measured: MinuteReadings, passed: bool | None, reason: str
) -> None:
    significance = check_significance(series, measured, None, WINDOWS)

    assert significance["passed"] is passed
    assert reason in significance["reason"]


def test_a_change_in_sampling_is_not_evidence() -> None:
    # 200 against 100 expected would pass on its own, but 1 in 100 was stored before.
    incident = readings([20] * 10, hour_before=10)
    samples = {
        at: value if at in WINDOWS.incident else 0.1 for at, value in incident.values.items()
    }

    significance = check_significance(
        SPANS, MinuteReadings(incident.values, samples), None, WINDOWS
    )

    assert significance["passed"] is False


def test_a_rate_expects_events_in_proportion_to_its_denominator() -> None:
    series = SeriesQuery(dataset="errors", aggregate="count()", query="", per=SPANS)
    failures = readings([20] * 10, hour_before=10)

    twice_the_requests = check_significance(
        series, failures, readings([200] * 10, hour_before=100), WINDOWS
    )
    same_requests = check_significance(
        series, failures, readings([100] * 10, hour_before=100), WINDOWS
    )

    assert (twice_the_requests["expected"], twice_the_requests["passed"]) == (200, False)
    assert (same_requests["expected"], same_requests["passed"]) == (100, True)
