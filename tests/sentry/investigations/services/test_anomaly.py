import pytest

from sentry.anomaly_detection.contracts import ChangeType, Metric, Signal
from sentry.anomaly_detection.evaluation.organization import AnomalyEvidence
from sentry.investigations.services.anomaly import AnomalyInput, anomaly_investigation_title


def _anomaly(evidence: AnomalyEvidence, environment: str = "production") -> AnomalyInput:
    return {
        "type": "anomaly",
        "detectorId": 1,
        "projectIds": [1],
        "environment": environment,
        "groupKey": "group",
        "urgency": "medium",
        "detectedAt": "2025-01-01T12:00:00+00:00",
        "evidence": evidence,
    }


@pytest.mark.parametrize(
    ("evidence", "environment", "title"),
    [
        (
            {
                "signal": Signal.OUTBOUND_DB,
                "change_type": ChangeType.SLOWDOWN,
                "started_at": "2025-01-01T11:57:00",
                "metric": Metric.P95_DURATION,
                "dimension_value": "SELECT * FROM sentry_organization WHERE id = %s",
                "actual": 2140.0,
                "expected": 38.0,
                "series": {"dataset": "spans", "aggregate": "p95(span.duration)", "query": ""},
            },
            "production",
            "Investigating p95 slowdown on SELECT * FROM sentry_organization WHERE id = %s "
            "(production)",
        ),
        (
            {
                "signal": Signal.ENDPOINTS,
                "change_type": ChangeType.SPIKE,
                "started_at": "2025-01-01T11:57:00",
                "metric": Metric.FAILURE_RATE,
                "dimension_value": "/api/" + "x" * 100,
                "actual": 0.042,
                "expected": 0.008,
                "series": {"dataset": "spans", "aggregate": "failure_rate()", "query": ""},
            },
            "",
            f"Investigating failure rate spike on /api/{'x' * 74}…",
        ),
        (
            {
                "signal": Signal.REQUESTS,
                "change_type": ChangeType.SILENCE,
                "started_at": "2025-01-01T11:57:00",
                "metric": Metric.COUNT,
                "series": {"dataset": "spans", "aggregate": "count()", "query": ""},
            },
            "production",
            "Investigating requests went silent (production)",
        ),
        (
            {
                "signal": Signal.NEW_ISSUE,
                "change_type": ChangeType.NEW_FAILURE_MODE,
                "started_at": "2025-01-01T11:57:00",
                "metric": Metric.COUNT,
                "dimension_value": "12345",
                "series": {
                    "dataset": "errors",
                    "aggregate": "count()",
                    "query": "",
                    "group_by": "issue.id",
                },
            },
            "production",
            "Investigating errors new failure on issue 12345 (production)",
        ),
    ],
)
def test_anomaly_title_names_what_moved(
    evidence: AnomalyEvidence, environment: str, title: str
) -> None:
    assert anomaly_investigation_title(_anomaly(evidence, environment)) == title
