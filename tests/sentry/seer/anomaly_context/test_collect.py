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
from sentry.models.organization import Organization
from sentry.seer.anomaly_context.collect import collect_anomaly_context
from sentry.seer.anomaly_context.types import AnomalyContext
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
            "sentry.seer.anomaly_context.reader.authenticate_service_account",
            return_value=(object(), token),
        ),
    ):
        yield fake


def _collect(
    evidence: AnomalyEvidence, *, environment: str = "production", request_id: str = "request"
) -> AnomalyContext:
    context = collect_anomaly_context(
        organization=Organization(id=1, slug="org-slug"),
        viewer=VIEWER,
        project_ids=[2],
        environment=environment,
        evidence=evidence,
        request_id=request_id,
    )
    assert context is not None
    return context


def test_a_grouped_failure_series_is_read_on_its_row_and_split_by_its_failures(
    sentry: FakeSentry,
) -> None:
    context = _collect(OUTBOUND)

    row = r'(span.op:http.client) AND span.domain:"api\example.com/\"\*"'
    assert [(s["series"]["aggregate"], s["series"]["query"]) for s in context["series"]] == [
        ("failure_rate()", "span.op:http.client"),
        ("count()", row),
        ("p95(span.duration)", row),
    ]
    assert context["series"][0]["series"]["dimension_value"] == 'api\\example.com/"*'
    reads = {params["query"]: params["yAxis"] for params in sentry.params("events-timeseries")}
    assert reads == {
        row: ["count()", "failure_count()", "failure_rate()", "p95(span.duration)"],
        # Its own field is split over every row.
        "span.op:http.client": ["failure_count()"],
    }
    assert {params["sampling"] for params in sentry.params("events")} == {"HIGHEST_ACCURACY"}
    assert [b["summary"].split(":")[0] for b in context["breakdowns"]] == [
        "Top release by failed spans",
        "Top transaction by failed spans",
        "Top span.domain by failed spans",
        "Top user.id by failed spans",
    ]


def test_an_issue_is_read_by_its_unquoted_id(sentry: FakeSentry) -> None:
    _collect(NEW_ISSUE)

    # Search refuses issue.id:"50".
    assert {params["query"] for params in sentry.params("events-timeseries")} == {
        "",
        "issue.id:50",
        "is_transaction:true",
    }


def test_a_rate_is_divided_by_its_denominator(sentry: FakeSentry) -> None:
    context = _collect(ERROR_RATE)

    firing = context["series"][0]
    assert firing["ok"]
    assert firing["incident_values"] == [1] * 10
    significance = firing["significance"]
    assert significance is not None
    assert (significance["events"], significance["total"]) == (10, 10)
    release = context["breakdowns"][0]["rows"]
    assert [(row["value"], row["incidentShare"]) for row in release] == [("a", 0.7), (None, 0.3)]
    [deploys, *_] = context["lookups"]
    assert deploys["result"] == [
        {
            "release": "1.0",
            "environment": "production",
            "at": "2025-01-02T12:00:00",
            "minutesBeforeStart": 0.0,
            "projects": ["project-slug"],
        }
    ]


def test_no_environment_reads_only_untagged_events(sentry: FakeSentry) -> None:
    _collect(ERROR_RATE, environment="")

    for params in sentry.params("events-timeseries"):
        assert params["query"].startswith('(!has:environment OR environment:"")')
        assert "environment" not in params
    [issues] = sentry.params("issues")
    assert issues["environment"] == [""]


def test_a_failed_read_fails_only_its_parts(sentry: FakeSentry) -> None:
    sentry.failing = {"releases", "events"}
    context = _collect(ERROR_RATE)

    lookups = {lookup["name"]: lookup for lookup in context["lookups"]}
    assert [name for name, lookup in lookups.items() if not lookup["ok"]] == ["releases"]
    assert lookups["releases"]["error"] is not None
    assert "ApiError" in lookups["releases"]["error"]
    assert all(not b["ok"] and b["error"] for b in context["breakdowns"])
    assert all(series["ok"] for series in context["series"])


def test_an_unread_series_is_kept_with_its_error(sentry: FakeSentry) -> None:
    sentry.failing = {"events-timeseries"}
    [firing, *_] = _collect(ERROR_RATE)["series"]

    assert firing["series"]["query"] == ERROR_RATE["series"]["query"]
    assert not firing["ok"]
    assert firing["error"]


def test_a_retry_sends_the_same_context_without_reading_again(sentry: FakeSentry) -> None:
    first = _collect(ERROR_RATE)
    requested = len(sentry.requests)

    assert _collect(ERROR_RATE) == first
    assert len(sentry.requests) == requested
    _collect(ERROR_RATE, request_id="another")
    assert len(sentry.requests) == 2 * requested
