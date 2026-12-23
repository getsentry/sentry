from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from itertools import chain, repeat
from typing import Any
from unittest.mock import patch

import meteorjson as orjson
import pytest
from rest_framework.response import Response
from urllib3.response import HTTPResponse

from sentry.anomaly_detection.contracts import ChangeType, Metric, SeriesKey, Signal
from sentry.anomaly_detection.evaluation.organization import AnomalyEvidence
from sentry.anomaly_detection.inputs.measurements import series_query
from sentry.api.client import ApiError
from sentry.auth.services.auth import AuthenticatedToken
from sentry.investigations.services.anomaly import (
    AnomalyInput,
    start_detector_investigation_workflow,
)
from sentry.models.organization import Organization
from sentry.seer.anomaly_context import get_anomaly_context
from sentry.seer.anomaly_context.types import AnomalyContext
from sentry.service_accounts.auth import SERVICE_ACCOUNT_TOKEN_KIND
from sentry.service_accounts.principal import ServiceAccountPrincipal
from sentry.testutils.cases import SnubaTestCase, TestCase
from sentry.testutils.helpers.datetime import before_now, freeze_time
from sentry.testutils.outbox import outbox_runner
from sentry.viewer_context import Actor, ActorType, ViewerContext, viewer_context_scope

START = datetime(2025, 1, 2, 12, tzinfo=UTC)
NOW = START + timedelta(minutes=10)
VIEWER = ViewerContext(organization_id=1, actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=5))


def _evidence(signal: Signal, metric: Metric, dimension: str = "") -> AnomalyEvidence:
    key = SeriesKey(2, "production", signal, metric, dimension)
    return AnomalyEvidence(
        signal=signal,
        change_type=ChangeType.SPIKE,
        started_at=START.isoformat(),
        metric=metric,
        dimension_value=dimension,
        series=series_query(key),
    )


OUTBOUND = _evidence(Signal.OUTBOUND_HTTP, Metric.FAILURE_RATE, 'api\\example.com/"*')
ERROR_RATE = _evidence(Signal.ERROR_RATE, Metric.ERRORS_PER_REQUEST)
NEW_ISSUE = _evidence(Signal.NEW_ISSUE, Metric.COUNT_UNIQUE_USER, "50")


class FakeSentry:
    def __init__(self) -> None:
        self.requests: list[tuple[str, dict[str, Any]]] = []
        self.failing: set[str] = set()
        self.interval = 60_000
        self.errors = 1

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
                    "value": 4 if params["dataset"] == "spans" else self.errors,
                    "sampleCount": 1,
                    "incomplete": False,
                }
                for i in range((end - start) // timedelta(minutes=1))
            ]
            return {
                "timeSeries": [
                    {
                        "yAxis": aggregate,
                        "values": values,
                        "meta": {
                            "valueType": "integer",
                            "valueUnit": None,
                            "interval": self.interval,
                        },
                    }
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
    token = AuthenticatedToken(kind=SERVICE_ACCOUNT_TOKEN_KIND, entity_id=5, organization_id=1)
    principal = ServiceAccountPrincipal(service_account_id=5, organization_id=1, name="detector")
    with (
        freeze_time(NOW),
        viewer_context_scope(VIEWER),
        patch("sentry.seer.anomaly_context.reader.client.get", side_effect=fake.get),
        patch(
            "sentry.seer.anomaly_context.authenticate_service_account",
            return_value=(principal, token),
        ),
    ):
        yield fake


def _context(
    evidence: AnomalyEvidence, *, environment: str = "production", request_id: str = "request"
) -> AnomalyContext:
    context = get_anomaly_context(
        organization=Organization(id=1, slug="org-slug"),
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
    context = _context(OUTBOUND)

    row = r'span.op:http.client AND span.domain:"api\example.com/\"\*"'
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
    assert [b["summary"].split(":")[0] for b in context["breakdowns"] if b["ok"]] == [
        "Top release by failed spans",
        "Top transaction by failed spans",
        "Top span.domain by failed spans",
        "Top user.id by failed spans",
    ]


def test_an_issue_is_read_by_its_unquoted_id(sentry: FakeSentry) -> None:
    _context(NEW_ISSUE)

    # Search refuses issue.id:"50".
    assert {params["query"] for params in sentry.params("events-timeseries")} == {
        "",
        "issue.id:50",
        "is_transaction:true",
    }


def test_a_rate_is_divided_by_its_denominator(sentry: FakeSentry) -> None:
    context = _context(ERROR_RATE)

    firing = context["series"][0]
    assert firing["ok"]
    assert firing["incident_values"] == [0.25] * 10
    significance = firing["significance"]
    assert (significance["events"], significance["total"]) == (10, 40)
    breakdown = context["breakdowns"][0]
    assert breakdown["ok"]
    release = breakdown["rows"]
    assert [(row["value"], row["incidentShare"]) for row in release] == [("a", 0.7), (None, 0.3)]
    [deploys, *_] = context["lookups"]
    assert deploys["ok"]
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
    _context(ERROR_RATE, environment="")

    for params in sentry.params("events-timeseries"):
        assert params["query"].startswith('(!has:environment OR environment:"")')
        assert "environment" not in params
    [issues] = sentry.params("issues")
    assert issues["environment"] == [""]


def test_a_failed_read_fails_only_its_parts(sentry: FakeSentry) -> None:
    sentry.failing = {"releases", "events"}
    context = _context(ERROR_RATE)

    lookups = {lookup["name"]: lookup for lookup in context["lookups"]}
    assert [name for name, lookup in lookups.items() if not lookup["ok"]] == ["releases"]
    assert lookups["releases"]["error"] is not None
    assert "ApiError" in lookups["releases"]["error"]
    assert all(not b["ok"] and b["error"] for b in context["breakdowns"])
    assert all(series["ok"] for series in context["series"])


def test_an_unread_series_is_kept_with_its_error(sentry: FakeSentry) -> None:
    sentry.failing = {"events-timeseries"}
    [firing, *_] = _context(ERROR_RATE)["series"]

    assert firing["series"]["query"] == ERROR_RATE["series"]["query"]
    assert not firing["ok"]
    assert firing["error"] == "ApiError (HTTP 400)"
    assert len(sentry.params("events-timeseries")) == 2


def test_workflow_retry_reuses_partial_context_and_new_occurrence_reads_again(
    sentry: FakeSentry,
) -> None:
    sentry.failing = {"releases"}
    with patch(
        "sentry.investigations.services.anomaly.start_workflow_run",
        side_effect=[Response(status=502), Response(status=200), Response(status=200)],
    ) as start:
        with pytest.raises(RuntimeError, match="502"):
            _start_workflow()
        sentry.failing.clear()
        requested = len(sentry.requests)
        with freeze_time(NOW + timedelta(minutes=1)):
            assert _start_workflow()
            assert len(sentry.requests) == requested
            assert _start_workflow(request_id="another")

    first, retry, another = start.call_args_list
    assert retry == first
    original = first.args[0]["input"]["anomalyContext"]
    assert original["series"][0]["incident_mean"] == 0.25
    assert not next(part for part in original["lookups"] if part["name"] == "releases")["ok"]
    assert all(part["ok"] for part in another.args[0]["input"]["anomalyContext"]["lookups"])


def test_failed_setup_is_also_stable_on_retry(sentry: FakeSentry) -> None:
    with patch(
        "sentry.investigations.services.anomaly.start_workflow_run",
        return_value=Response(status=200),
    ) as start:
        with patch("sentry.seer.anomaly_context.authenticate_service_account", return_value=None):
            assert _start_workflow()
        assert _start_workflow()

    first, retry = start.call_args_list
    assert "anomalyContext" not in first.args[0]["input"]
    assert retry == first
    assert not sentry.requests


def test_reads_share_a_deadline_and_keep_finished_comparisons(sentry: FakeSentry) -> None:
    with patch("sentry.seer.anomaly_context.reader.time") as clock:
        # The two timeseries queries use the entire budget.
        clock.monotonic.side_effect = chain([0, 0, 20], repeat(31))
        context = _context(ERROR_RATE)

    assert all(series["ok"] for series in context["series"])
    assert all(part["error"] == "TimeoutError" for part in context["lookups"])
    assert [endpoint for endpoint, _ in sentry.requests] == ["events-timeseries"] * 2


def test_coarser_buckets_are_never_reported_as_minutes(sentry: FakeSentry) -> None:
    sentry.interval = 3_600_000
    context = _context(ERROR_RATE)
    assert not context["series"][0]["ok"]
    assert all(lookup["ok"] for lookup in context["lookups"])


def test_late_events_cannot_produce_shares_above_one(sentry: FakeSentry) -> None:
    # The grouped read already sees events that the timeseries total didn't include.
    sentry.errors = 0
    context = _context(ERROR_RATE)

    assert all(not part["ok"] for part in context["breakdowns"])
    assert all(part["ok"] for part in context["series"])


def test_old_replay_starts_without_unavailable_minute_history(sentry: FakeSentry) -> None:
    with (
        freeze_time(START + timedelta(days=8)),
        patch(
            "sentry.investigations.services.anomaly.start_workflow_run",
            return_value=Response(status=200),
        ) as start,
    ):
        assert _start_workflow()

    assert "anomalyContext" not in start.call_args.args[0]["input"]
    assert not sentry.requests


def test_cached_context_is_scoped_to_the_authorized_project(sentry: FakeSentry) -> None:
    _context(ERROR_RATE)
    sentry.requests.clear()

    other = get_anomaly_context(
        organization=Organization(id=1, slug="org-slug"),
        project_ids=[3],
        environment="production",
        evidence=ERROR_RATE,
        request_id="request",
    )

    assert other is not None
    assert {tuple(params["project"]) for params in sentry.params("events-timeseries")} == {(3,)}


class TestServiceAccountContext(TestCase, SnubaTestCase):
    def test_only_reads_what_the_account_can_access(self) -> None:
        now = before_now().replace(second=0, microsecond=0)
        start = now - timedelta(minutes=10)
        self.create_environment(project=self.project, name="production")
        event = self.store_event(
            data={
                "message": "Something broke",
                "timestamp": start.isoformat(),
                "environment": "production",
            },
            project_id=self.project.id,
        )
        with outbox_runner():
            account = self.create_service_account(
                organization=self.organization,
                project_ids=[self.project.id],
                scope_list=["org:read", "event:read", "seer:write"],
            )
        self.organization.flags.allow_joinleave = True
        self.organization.save()
        evidence = _evidence(Signal.ERRORS, Metric.COUNT)
        evidence["started_at"] = start.isoformat()
        with (
            freeze_time(now),
            self.feature(["organizations:discover-basic", "organizations:investigations"]),
            patch(
                "sentry.investigations.services.workflow_client.make_signed_seer_api_request",
                return_value=HTTPResponse(status=200, body=b"{}"),
            ) as send,
        ):
            assert start_detector_investigation_workflow(
                organization=self.organization,
                service_account_id=account.id,
                project_ids=[self.project.id],
                workflow="anomaly_verification_then_full",
                input=_input(self.project.id, evidence, now),
                request_id="restricted",
            )

        context = orjson.loads(send.call_args.kwargs["body"])["input"]["anomalyContext"]
        firing = context["series"][0]
        assert firing["ok"] and firing["incident_peak"] == 1
        lookups = {part["name"]: part for part in context["lookups"]}
        issues = lookups["new_issues"]
        assert issues["ok"]
        assert issues["result"][0]["id"] == str(event.group_id)
        assert issues["result"][0]["firstSeen"] == start.strftime("%Y-%m-%dT%H:%M:%S")
        assert lookups["deploys"]["error"] == "ApiError (HTTP 403)"
        assert lookups["releases"]["error"] == "ApiError (HTTP 403)"


def _start_workflow(request_id: str = "request") -> bool:
    with patch(
        "sentry.investigations.services.anomaly.resolve_investigation_service_account",
        return_value=VIEWER,
    ):
        return start_detector_investigation_workflow(
            organization=Organization(id=1, slug="org-slug"),
            service_account_id=5,
            project_ids=[2],
            workflow="anomaly_verification_then_full",
            input=_input(2, ERROR_RATE, NOW),
            request_id=request_id,
        )


def _input(project_id: int, evidence: AnomalyEvidence, detected_at: datetime) -> AnomalyInput:
    return AnomalyInput(
        type="anomaly",
        detectorId=3,
        projectIds=[project_id],
        environment="production",
        groupKey="group",
        urgency="medium",
        detectedAt=detected_at.isoformat(),
        evidence=evidence,
    )
