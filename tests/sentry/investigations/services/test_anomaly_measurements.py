from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import patch

import pytest
from rest_framework.response import Response

from sentry.anomaly_detection.contracts import ChangeType, Metric, Signal
from sentry.anomaly_detection.evaluation.organization import AnomalyEvidence
from sentry.api.client import ApiClient, ApiError
from sentry.investigations.services.anomaly_measurements import anomaly_measurements
from sentry.models.organization import Organization
from sentry.service_accounts.auth import SERVICE_ACCOUNT_TOKEN_KIND
from sentry.testutils.helpers.datetime import freeze_time
from sentry.viewer_context import Actor, ActorType, ViewerContext

START = datetime(2025, 1, 2, 12, tzinfo=UTC)
NOW = START + timedelta(minutes=10)
VIEWER = ViewerContext(organization_id=1, actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=5))
OUTBOUND: AnomalyEvidence = {
    "signal": Signal.OUTBOUND_HTTP,
    "change_type": ChangeType.SPIKE,
    "started_at": START.isoformat(),
    "metric": Metric.FAILURE_RATE,
    "dimension_value": 'api\\example.com/"*',
    "series": {
        "dataset": "spans",
        "aggregate": "failure_rate()",
        "query": "span.op:http.client",
        "group_by": "span.domain",
    },
}
ERROR_RATE: AnomalyEvidence = {
    "signal": Signal.ERROR_RATE,
    "change_type": ChangeType.SPIKE,
    "started_at": START.isoformat(),
    "metric": Metric.ERRORS_PER_REQUEST,
    "series": {
        "dataset": "errors",
        "aggregate": "count()",
        "query": "",
        "per": {"dataset": "spans", "aggregate": "count()", "query": "is_transaction:true"},
    },
}
NEW_ISSUE: AnomalyEvidence = {
    "signal": Signal.NEW_ISSUE,
    "change_type": ChangeType.NEW_FAILURE_MODE,
    "started_at": START.isoformat(),
    "metric": Metric.COUNT_UNIQUE_USER,
    "dimension_value": "50",
    "series": {
        "dataset": "errors",
        "aggregate": "count_unique(user)",
        "query": "",
        "group_by": "issue.id",
    },
}


class FakeSentry:
    """Sentry's own endpoints, with one event a minute."""

    def __init__(self) -> None:
        self.requests: list[tuple[str, dict[str, Any]]] = []
        self.failing: set[str] = set()

    def get(self, path: str, *, user: object, auth: Any, params: dict[str, Any]) -> Response:
        assert auth.kind == SERVICE_ACCOUNT_TOKEN_KIND
        endpoint = path.removeprefix("/organizations/org-slug/").rstrip("/")
        self.requests.append((endpoint, params))
        if endpoint in self.failing:
            raise ApiError(400, "failed")
        return Response(self.answer(endpoint, params))

    def answer(self, endpoint: str, params: dict[str, Any]) -> object:
        if endpoint == "events-timeseries":
            start = datetime.fromisoformat(params["start"]).replace(tzinfo=UTC)
            end = datetime.fromisoformat(params["end"]).replace(tzinfo=UTC)
            values = [
                {
                    "timestamp": (start + timedelta(minutes=i)).timestamp() * 1000,
                    "value": 1,
                    "sampleCount": 1,
                    "incomplete": False,
                }
                for i in range((end - start) // timedelta(minutes=1))
            ]
            return {
                "timeSeries": [
                    {"yAxis": aggregate, "values": values, "meta": {"valueType": "integer"}}
                    for aggregate in params["yAxis"]
                ]
            }
        if endpoint == "events":
            field, aggregate = params["field"]
            return {"data": [{field: "a", aggregate: 7}, {field: None, aggregate: 3}]}
        if endpoint == "flags/logs":
            return {"data": []}
        if endpoint == "deploys":
            return [
                {
                    "id": 1,
                    "release": "1.0",
                    "environment": "production",
                    "dateFinished": START,
                    "projects": [{"id": 1, "slug": "project-slug", "platform": None}],
                }
            ]
        return []

    def params(self, endpoint: str) -> list[dict[str, Any]]:
        return [params for requested, params in self.requests if requested == endpoint]


@pytest.fixture
def sentry() -> Iterator[FakeSentry]:
    fake = FakeSentry()
    token = type("Token", (), {"kind": SERVICE_ACCOUNT_TOKEN_KIND})()
    with (
        freeze_time(NOW),
        patch.object(ApiClient, "get", side_effect=fake.get),
        patch(
            "sentry.investigations.services.anomaly_measurements.authenticate_service_account",
            return_value=(object(), token),
        ),
    ):
        yield fake


def _measure(
    evidence: AnomalyEvidence, *, environment: str = "production", request_id: str = "request"
) -> dict[str, Any]:
    measured = anomaly_measurements(
        organization=Organization(id=1, slug="org-slug"),
        viewer=VIEWER,
        project_ids=[2],
        environment=environment,
        evidence=evidence,
        request_id=request_id,
    )
    assert measured is not None
    return measured


def test_a_grouped_failure_series_is_read_on_its_row_and_split_by_its_failures(
    sentry: FakeSentry,
) -> None:
    measured = _measure(OUTBOUND)

    row = r'(span.op:http.client) AND span.domain:"api\example.com/\"\*"'
    assert [(s["series"]["aggregate"], s["series"]["query"]) for s in measured["series"]] == [
        ("failure_rate()", "span.op:http.client"),
        ("count()", row),
        ("p95(span.duration)", row),
    ]
    reads = {params["query"]: params["yAxis"] for params in sentry.params("events-timeseries")}
    assert reads == {
        row: ["count()", "failure_count()", "failure_rate()", "p95(span.duration)"],
        # Its own field is split over every row.
        "span.op:http.client": ["failure_count()"],
    }
    assert {params["sampling"] for params in sentry.params("events")} == {"HIGHEST_ACCURACY"}
    assert {b["field"]: b["aggregate"] for b in measured["breakdowns"]} == dict.fromkeys(
        ["release", "transaction", "user.id", "span.domain"], "failure_count()"
    )


def test_an_issue_is_read_by_its_unquoted_id(sentry: FakeSentry) -> None:
    measured = _measure(NEW_ISSUE)

    # Search refuses issue.id:"50".
    assert {params["query"] for params in sentry.params("events-timeseries")} == {
        "",
        "issue.id:50",
        "is_transaction:true",
    }
    # The order get_anomaly_context returns them in.
    assert [b["field"] for b in measured["breakdowns"]] == [
        "release",
        "transaction",
        "issue.id",
        "user.id",
    ]


def test_a_rate_is_sent_with_its_denominator_and_the_totals_of_each_window(
    sentry: FakeSentry,
) -> None:
    measured = _measure(ERROR_RATE)

    firing = measured["series"][0]
    assert len(firing["minutes"]["values"]) == len(firing["perMinutes"]["values"]) == 1450
    assert firing["minutes"]["startedAt"] == (START - timedelta(days=1)).isoformat()
    release = measured["breakdowns"][0]
    assert (release["incidentTotal"], release["baselineTotal"]) == (10, 60)
    # Events without the field are a row with no value.
    assert release["incident"] == [{"value": "a", "count": 7}, {"count": 3}]
    # Only the fields Seer compares are sent.
    [deploy] = measured["deploys"]
    assert deploy["projects"] == [{"slug": "project-slug"}]
    assert deploy["dateFinished"] == "2025-01-02T12:00:00Z"


def test_no_environment_reads_only_untagged_events(sentry: FakeSentry) -> None:
    _measure(ERROR_RATE, environment="")

    for params in sentry.params("events-timeseries"):
        assert params["query"].startswith('(!has:environment OR environment:"")')
        assert "environment" not in params
    [issues] = sentry.params("issues")
    assert issues["environment"] == [""]


def test_a_failed_read_leaves_out_only_its_part(sentry: FakeSentry) -> None:
    sentry.failing = {"releases", "events"}
    measured = _measure(ERROR_RATE)

    assert "releases" not in measured
    assert all("incident" not in breakdown for breakdown in measured["breakdowns"])
    assert "minutes" in measured["series"][0]
    assert measured["newIssues"] == []


def test_a_retry_sends_the_same_numbers_without_reading_again(sentry: FakeSentry) -> None:
    first = _measure(ERROR_RATE)
    requested = len(sentry.requests)

    assert _measure(ERROR_RATE) == first
    assert len(sentry.requests) == requested
    _measure(ERROR_RATE, request_id="another")
    assert len(sentry.requests) == 2 * requested
