from unittest.mock import patch

import pytest

from sentry.anomaly_detection.contracts import Metric, SeriesKey, Signal
from sentry.anomaly_detection.inputs.measurements import series_query
from sentry.investigations.services.highlight_query import anomaly_highlight


@pytest.mark.parametrize(
    ("signal", "metric", "dimension", "query", "aggregate"),
    [
        (Signal.NEW_ISSUE, Metric.COUNT_UNIQUE_USER, "42", "issue.id:42", "count_unique(user)"),
        (Signal.ERROR_RATE, Metric.ERRORS_PER_REQUEST, "", "", "count()"),
        (
            Signal.FAILED_RATE,
            Metric.FAILED_PER_REQUEST,
            "",
            "is_transaction:true",
            "equation|count_if(`is_transaction:true http.response_status_code:>=500`) / count()",
        ),
    ],
)
def test_detector_highlight(
    signal: Signal, metric: Metric, dimension: str, query: str, aggregate: str
) -> None:
    firing = series_query(SeriesKey(7, "prod", signal, metric, dimension))
    source = {
        "project_ids": [7],
        "environment": "prod",
        "query_windows": {
            "baseline": {"start": "2026-01-01T09:00:00Z"},
            "incident": {"end": "2026-01-01T10:05:00Z"},
        },
        "evidence": {"signal": signal, "metric": metric, "change_type": "spike"},
        "firing_series": {**firing, "dimension_value": dimension},
    }
    result = anomaly_highlight(source, [7])
    assert result is not None
    assert result["snubaQuery"]["query"] == query
    assert result["snubaQuery"]["aggregate"] == aggregate
    if signal == Signal.ERROR_RATE:
        assert result["requestsQuery"]["query"] == "is_transaction:true"
    else:
        assert "requestsQuery" not in result
    assert anomaly_highlight(source, [8]) is None


def test_older_checkpoint_without_a_firing_series() -> None:
    assert anomaly_highlight({"project_ids": [7]}, [7]) is None


def test_invalid_firing_series_is_observable() -> None:
    source = {
        "project_ids": [7],
        "firing_series": {"dataset": "unknown", "query": "", "aggregate": "count()"},
    }
    with patch("sentry.investigations.services.highlight_query.logger.warning") as warning:
        assert anomaly_highlight(source, [7]) is None
    warning.assert_called_once_with(
        "investigations.highlight_query.invalid", extra={"error_type": "ValidationError"}
    )


def test_detector_highlight_keeps_the_start_of_the_incident_window() -> None:
    firing = series_query(
        SeriesKey(7, "prod", Signal.ENDPOINTS, Metric.P95_DURATION, "GET /orders")
    )
    source = {
        "project_ids": [7],
        "environment": "prod",
        "query_windows": {
            "baseline": {"start": "2026-01-01T09:00:00Z", "end": "2026-01-01T10:00:00Z"},
            "incident": {"start": "2026-01-01T10:00:00Z", "end": "2026-01-01T10:05:00Z"},
        },
        "evidence": {
            "signal": Signal.ENDPOINTS,
            "metric": Metric.P95_DURATION,
            "change_type": "slowdown",
        },
        "firing_series": {**firing, "dimension_value": "GET /orders"},
    }

    highlight = anomaly_highlight(source, [7])

    assert highlight is not None
    assert highlight["incidentStart"] == "2026-01-01T10:00:00Z"
    assert highlight["end"] == "2026-01-01T10:05:00Z"
