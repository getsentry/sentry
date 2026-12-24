"""Exercise the anomaly context sent to Seer through the detector workflow."""

from __future__ import annotations

from datetime import timedelta
from itertools import chain, repeat
from typing import Any
from unittest.mock import MagicMock, patch

import meteorjson as orjson
import pytest
from urllib3.response import HTTPResponse

from sentry.anomaly_detection.contracts import ChangeType, Metric, SeriesKey, Signal, as_minute
from sentry.anomaly_detection.evaluation.organization import AnomalyEvidence
from sentry.anomaly_detection.evaluation.series import build
from sentry.anomaly_detection.inputs.measurements import collect, series_query
from sentry.investigations.services.anomaly import (
    AnomalyInput,
    start_detector_investigation_workflow,
)
from sentry.models.deploy import Deploy
from sentry.silo.base import SiloMode
from sentry.testutils.cases import SnubaTestCase, SpanTestCase, TestCase
from sentry.testutils.helpers.datetime import before_now, freeze_time
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import assume_test_silo_mode


class TestDetectorContext(TestCase, SnubaTestCase, SpanTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.now = before_now().replace(second=0, microsecond=0)
        self.start = self.now - timedelta(minutes=10)
        self.enterContext(freeze_time(self.now))
        self.enterContext(self.feature("organizations:investigations"))
        self.organization.flags.allow_joinleave = True
        self.organization.save()
        self.production = self.create_environment(project=self.project, name="production")
        self.other = self.create_project(organization=self.organization)
        with outbox_runner():
            self.account = self.create_service_account(
                organization=self.organization,
                project_ids=[self.project.id, self.other.id],
                scope_list=["org:read", "event:read", "project:read", "seer:write"],
            )
        self.send: MagicMock = self.enterContext(
            patch(
                "sentry.investigations.services.workflow_client.make_signed_seer_api_request",
                return_value=HTTPResponse(status=200, body=b"{}"),
            )
        )

    def test_rate_uses_only_the_triggering_project_and_environment(self) -> None:
        for project, env, offset in (
            (self.project, "production", 0),
            (self.project, "production", -400),
            (self.project, "staging", 0),
            (self.other, "production", 0),
        ):
            self.store_event(
                data={
                    "message": "Something broke",
                    "timestamp": (self.start + timedelta(minutes=offset)).isoformat(),
                    "environment": env,
                    "release": "v1",
                },
                project_id=project.id,
            )
        self._requests()

        # Compare the same two minutes with ADv2, including one with no requests.
        detector = build(
            collect(
                self.organization,
                [self.project],
                self.start,
                self.start + timedelta(minutes=2),
                "1m",
            )
        )
        key = SeriesKey(self.project.id, "production", Signal.ERROR_RATE, Metric.ERRORS_PER_REQUEST)
        start = as_minute(self.start)
        next_minute = as_minute(start + timedelta(minutes=1))
        context = self._start(Signal.ERROR_RATE, Metric.ERRORS_PER_REQUEST)["anomalyContext"]

        firing, errors, requests, _ = context["series"]
        assert firing["incident_values"][:2] == [detector[key][start], detector[key][next_minute]]
        assert firing["incident_values"][:2] == [0.5, None]
        assert firing["significance"]["total"] == 2
        assert errors["incident_peak"] == 1
        assert errors["preceding_24h_peak"] == 1
        assert errors["earlier_bursts"]["count"] == 1
        assert errors["baseline_max"] == 0
        assert requests["incident_peak"] == 2
        assert all(part["ok"] for part in context["breakdowns"]), context["breakdowns"]
        [release] = context["breakdowns"][0]["rows"]
        assert (release["value"], release["incident"], release["incidentShare"]) == ("v1", 1, 1)

    def test_grouped_failures_use_the_literal_row_and_break_down_across_rows(self) -> None:
        endpoint = 'GET /check*"out'
        self._requests(endpoint)
        self.store_spans(
            [
                self.create_span(
                    {
                        "is_segment": True,
                        "sentry_tags": {
                            "environment": "production",
                            "transaction": "other",
                            "status": "internal_error",
                        },
                    },
                    start_ts=self.start,
                    duration=100,
                )
            ]
        )

        context = self._start(Signal.ENDPOINTS, Metric.FAILURE_RATE, endpoint)["anomalyContext"]

        failures, requests, latency = context["series"]
        assert failures["incident_values"][:2] == [0.5, None]
        assert requests["incident_peak"] == 2
        assert latency["incident_mean"] == 50
        assert latency["last_15m_samples"] == 2
        assert all(part["ok"] for part in context["breakdowns"]), context["breakdowns"]
        by_field = {part["field"]: part["rows"] for part in context["breakdowns"]}
        assert {row["value"]: row["incidentShare"] for row in by_field["transaction"]} == {
            endpoint: 0.5,
            "other": 0.5,
        }
        assert sum(row["incident"] for row in by_field["release"]) == 1

    def test_failed_requests_are_divided_by_all_requests(self) -> None:
        self._requests()
        context = self._start(Signal.FAILED_RATE, Metric.FAILED_PER_REQUEST)["anomalyContext"]
        firing = context["series"][0]
        assert firing["incident_peak"] == 0.5
        assert firing["significance"]["events"] == 1
        assert firing["significance"]["total"] == 2

    def test_untagged_errors_and_requests_do_not_include_named_environments(self) -> None:
        self.store_event(
            data={"message": "Something broke", "timestamp": self.start.isoformat()},
            project_id=self.project.id,
        )
        self.store_event(
            data={
                "message": "Something broke",
                "timestamp": self.start.isoformat(),
                "environment": "production",
            },
            project_id=self.project.id,
        )
        self._requests()
        self.store_spans([self.create_span({"is_segment": True}, start_ts=self.start, duration=50)])

        context = self._start(Signal.ERROR_RATE, Metric.ERRORS_PER_REQUEST, environment="")[
            "anomalyContext"
        ]

        firing, errors, requests, _ = context["series"]
        assert (errors["incident_peak"], requests["incident_peak"], firing["incident_peak"]) == (
            1,
            1,
            1,
        )

    def test_distinct_users_in_the_firing_release_or_issue(self) -> None:
        event = self.store_event(
            data={
                "message": "First",
                "timestamp": self.start.isoformat(),
                "environment": "production",
                "release": "v1",
                "user": {"id": "one"},
            },
            project_id=self.project.id,
        )
        self.store_event(
            data={
                "message": "Second",
                "timestamp": self.start.isoformat(),
                "environment": "production",
                "release": "v2",
                "user": {"id": "two"},
            },
            project_id=self.project.id,
        )

        release = self._start(Signal.ERRORS_BY_RELEASE, Metric.COUNT_UNIQUE_USER, "v1")[
            "anomalyContext"
        ]
        issue = self._start(
            Signal.NEW_ISSUE, Metric.COUNT_UNIQUE_USER, str(event.group_id), request_id="issue"
        )["anomalyContext"]

        assert release["series"][0]["incident_peak"] == 1
        assert issue["series"][0]["incident_peak"] == 1
        assert all(part["ok"] for part in issue["breakdowns"]), issue["breakdowns"]

    def test_retry_after_scope_removal_cannot_reuse_issue_or_deploy_details(self) -> None:
        event = self.store_event(
            data={
                "message": "Failure",
                "timestamp": self.start.isoformat(),
                "environment": "production",
            },
            project_id=self.project.id,
        )
        release = self.create_release(
            project=self.project, environments=[self.production], version="v1"
        )
        Deploy.objects.create(
            organization_id=self.organization.id,
            release=release,
            environment_id=self.production.id,
            date_finished=self.start,
        )
        first = self._start()["anomalyContext"]
        lookups = {part["name"]: part for part in first["lookups"]}
        [issue] = lookups["new_issues"]["result"]
        assert issue["id"] == str(event.group_id)
        assert issue["firstSeen"] == self.start.strftime("%Y-%m-%dT%H:%M:%S")
        assert issue["count"] == "1"
        assert lookups["deploys"]["result"][0]["release"] == "v1"
        assert lookups["releases"]["result"]["latest"] == "v1"

        with assume_test_silo_mode(SiloMode.CONTROL), outbox_runner():
            self.account.update(scope_list=["org:read", "seer:write"])
        retry = self._start()["anomalyContext"]

        assert retry["series"][0]["incident_peak"] == 1
        assert {part["name"]: part["error"] for part in retry["lookups"]} == {
            "deploys": "PermissionDenied",
            "releases": "PermissionDenied",
            "new_issues": "PermissionDenied",
            "feature_flags": None,
        }

    def test_workflow_retry_reuses_partial_results_only_for_the_same_occurrence(self) -> None:
        self.send.side_effect = [
            HTTPResponse(status=502),
            HTTPResponse(status=200, body=b"{}"),
            HTTPResponse(status=200, body=b"{}"),
        ]
        with patch(
            "sentry.seer.anomaly_context.snuba_measurements.run_errors", side_effect=TimeoutError
        ) as errors:
            with pytest.raises(RuntimeError, match="502"):
                self._start()
            # The comparison, its rate and every breakdown share the failed read.
            errors.assert_called_once()

        with freeze_time(self.now + timedelta(minutes=1)):
            retry = self._start()["anomalyContext"]
            another = self._start(request_id="another")["anomalyContext"]

        first = orjson.loads(self.send.call_args_list[0].kwargs["body"])["input"]["anomalyContext"]
        assert retry == first
        assert retry["series"][0]["error"] == "TimeoutError"
        assert all(not part["ok"] for part in retry["breakdowns"])
        assert all(part["ok"] for part in retry["lookups"]), retry["lookups"]
        assert another["series"][0]["ok"]

    def test_reads_share_a_deadline_and_keep_finished_comparisons(self) -> None:
        with patch("sentry.seer.anomaly_context.investigation_scope.time") as clock:
            clock.monotonic.side_effect = chain([0, 0, 20], repeat(31))
            context = self._start()["anomalyContext"]

        assert all(series["ok"] for series in context["series"]), context["series"]
        assert all(part["error"] == "TimeoutError" for part in context["lookups"])

    def test_history_outside_retention_is_not_reported_as_a_day_of_zero_traffic(self) -> None:
        with patch("sentry.quotas.backend.get_event_retention", return_value=1):
            assert "anomalyContext" not in self._start()
        # Even an omitted context must stay stable for the same occurrence.
        assert "anomalyContext" not in self._start()

    def test_old_replay_starts_without_unavailable_history(self) -> None:
        self.start -= timedelta(days=8)
        assert "anomalyContext" not in self._start()

    def _start(
        self,
        signal: Signal = Signal.ERRORS,
        metric: Metric = Metric.COUNT,
        dimension: str = "",
        *,
        environment: str = "production",
        request_id: str = "request",
    ) -> dict[str, Any]:
        key = SeriesKey(self.project.id, environment, signal, metric, dimension)
        evidence = AnomalyEvidence(
            signal=signal,
            change_type=ChangeType.SPIKE,
            started_at=self.start.isoformat(),
            metric=metric,
            dimension_value=dimension,
            series=series_query(key),
        )
        assert start_detector_investigation_workflow(
            organization=self.organization,
            service_account_id=self.account.id,
            project_ids=[self.project.id],
            workflow="anomaly_verification_then_full",
            request_id=request_id,
            input=AnomalyInput(
                type="anomaly",
                detectorId=3,
                projectIds=[self.project.id],
                environment=environment,
                groupKey="group",
                urgency="medium",
                detectedAt=self.now.isoformat(),
                evidence=evidence,
            ),
        )
        return orjson.loads(self.send.call_args.kwargs["body"])["input"]

    def _requests(self, endpoint: str = "GET /checkout") -> None:
        self.store_spans(
            [
                self.create_span(
                    {
                        "is_segment": True,
                        "sentry_tags": {
                            "environment": env,
                            "transaction": endpoint,
                            "status": status,
                            "release": "v1",
                        },
                        "measurements": {"http.response.status_code": {"value": code}},
                    },
                    start_ts=self.start + timedelta(minutes=offset, seconds=10),
                    duration=50,
                )
                for env, status, code, offset in (
                    ("production", "internal_error", 503, 0),
                    ("production", "ok", 200, 0),
                    ("staging", "internal_error", 503, 0),
                    ("production", "ok", 200, -5),
                )
            ]
        )
