from __future__ import annotations

from typing import Any
from unittest import mock
from uuid import UUID, uuid5

import meteorjson as orjson
from django.urls import reverse
from drf_spectacular.settings import patched_settings
from openapi_schema_validator import OAS30Validator
from rest_framework.response import Response

import sentry.apidocs.extensions  # noqa: F401
from sentry.apidocs.hooks import CustomGenerator
from sentry.investigations.apidocs import PRIVATE_SCHEMA_SETTINGS
from sentry.investigations.contracts import OrchestrationProjectionSerializer
from sentry.investigations.models import InvestigationOrchestrationRun
from sentry.investigations.services.workflow_runtime import create_run
from sentry.models.orgauthtoken import OrgAuthToken
from sentry.notebooks.models import Notebook, NotebookWorkflowRun
from sentry.silo.base import SiloMode
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.silo import assume_test_silo_mode
from sentry.utils.security.orgauthtoken_token import generate_token, hash_token

FEATURE = "organizations:investigations"
START_WORKFLOW_RUN = (
    "sentry.investigations.endpoints.organization_investigation_start.start_workflow_run"
)


@with_feature(FEATURE)
class OrganizationInvestigationStartTest(APITestCase):
    start_route = "sentry-api-0-organization-investigations"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)
        self.start_url = reverse(
            self.start_route,
            kwargs={"organization_id_or_slug": self.organization.slug},
        )

    def orchestration_url(self, investigation_id: str) -> str:
        return reverse(
            "sentry-api-0-organization-investigation-orchestration",
            kwargs={
                "organization_id_or_slug": self.organization.slug,
                "notebook_id": investigation_id,
            },
        )

    def test_manual_question_without_a_version_starts_the_shared_workflow(self) -> None:
        source = {
            "type": "manual",
            "prompt": "Why did checkout requests slow down?",
            "timeRange": {"start": "2026-01-01T10:00:00Z", "end": "2026-01-01T11:00:00Z"},
            "seed": {"route": "/checkout"},
        }
        projects = [self.project.id]

        def accept(method: str, path: str, *, operation: str, data: dict[str, Any]) -> Response:
            assert (method, path, operation) == ("POST", "/runs", "runs")
            assert data["workflow"] == "breached_metrics"
            notebook_id = data["input"]["notebookId"]
            assert data["input"] == {**source, "projectIds": projects, "notebookId": notebook_id}
            run_id = str(uuid5(UUID(data["requestId"]), str(self.organization.id)))
            create_run(
                self.organization,
                {
                    "id": run_id,
                    "request_id": data["requestId"],
                    "workflow_id": run_id,
                    "organization_id": self.organization.id,
                    "execution_identity": {
                        "actor_type": "user",
                        "actor_id": self.user.id,
                        "organization_id": self.organization.id,
                    },
                    "input": data["input"],
                    "max_attempts": 1,
                    "status": "running",
                },
                {"name": data["workflow"], "notebook": True},
                [],
                {"notebookId": notebook_id, "projectIds": projects},
            )
            return Response({"id": run_id, "notebook": True})

        with mock.patch(
            "sentry.investigations.services.workflow_client.forward_workflow_request",
            side_effect=accept,
        ):
            response = self.client.post(
                self.start_url,
                {"source": source, "projectIds": projects},
                format="json",
            )
        assert response.status_code == 201, response.data
        binding = NotebookWorkflowRun.objects.get(notebook_id=response.data["id"])
        assert binding.notebook.source == source
        assert not binding.preserve_title
        assert "workflowLaunch" not in response.data
        assert not InvestigationOrchestrationRun.objects.filter(
            investigation=binding.notebook
        ).exists()

    def test_manual_workflow_requires_a_question_before_creating_notebook(self) -> None:
        response = self.client.post(
            self.start_url,
            {"source": {"type": "manual", "prompt": "   "}},
            format="json",
        )
        assert response.status_code == 400
        assert "prompt" in response.data["source"]
        assert not Notebook.objects.filter(organization=self.organization).exists()

    def test_requires_a_source(self) -> None:
        response = self.client.post(self.start_url, data={"title": "No source"}, format="json")

        assert response.status_code == 400
        assert "source" in response.data
        assert not Notebook.objects.filter(title="No source").exists()

    @mock.patch(START_WORKFLOW_RUN, return_value=Response({}, status=202))
    @mock.patch("sentry.notebooks.telemetry.sentry_sdk.metrics.count")
    def test_records_a_started_investigation(
        self, metrics_count: mock.MagicMock, start: mock.MagicMock
    ) -> None:
        response = self.client.post(
            self.start_url,
            data={"source": {"type": "manual", "prompt": "Investigate latency"}},
            format="json",
        )

        assert response.status_code == 201, response.data
        metrics_count.assert_any_call(
            "investigations.started",
            1,
            attributes={"source_type": "manual", "template": "manual"},
        )

    def test_org_auth_token_cannot_start(self) -> None:
        token = generate_token(self.organization.slug, "")
        with assume_test_silo_mode(SiloMode.CONTROL):
            OrgAuthToken.objects.create(
                organization_id=self.organization.id,
                name="token",
                token_hashed=hash_token(token),
                token_last_characters=token[-4:],
                scope_list=["org:read"],
                date_last_used=None,
            )
            self.client.logout()

        response = self.client.post(
            self.start_url,
            data={"source": {"type": "manual", "prompt": "Investigate latency"}},
            format="json",
            HTTP_AUTHORIZATION=f"Bearer {token}",
        )

        assert response.status_code == 403
        assert not Notebook.objects.exists()

    @mock.patch(START_WORKFLOW_RUN, return_value=Response({}, status=202))
    def test_private_schema_matches_the_response(self, start: mock.MagicMock) -> None:
        with patched_settings(PRIVATE_SCHEMA_SETTINGS):
            schema = CustomGenerator().get_schema(public=True)

        response = self.client.post(
            self.start_url,
            data={"source": {"type": "manual", "prompt": "Investigate latency"}},
            format="json",
        )

        assert response.status_code == 201, response.data
        response_schema = schema["paths"][
            "/api/0/organizations/{organization_id_or_slug}/investigations/"
        ]["post"]["responses"]["201"]["content"]["application/json"]["schema"]
        OAS30Validator({**response_schema, "components": schema["components"]}).validate(
            orjson.loads(response.content)
        )

    def test_agentic_creation_rejects_an_inaccessible_project_atomically(self) -> None:
        foreign_project = self.create_project(organization=self.create_organization())

        response = self.client.post(
            self.start_url,
            data={
                "source": {"type": "manual", "prompt": "Investigate latency"},
                "projectIds": [foreign_project.id],
            },
            format="json",
        )

        assert response.status_code == 400
        assert response.data == {"detail": "One or more projects are inaccessible."}
        assert not Notebook.objects.exists()

    def test_template_creation_is_rejected(self) -> None:
        before = Notebook.objects.count()
        response = self.client.post(
            self.start_url,
            data={
                "templateKey": "breached_metric",
                "templateVersion": 1,
                "source": {
                    "type": "metric_open_period",
                    "ref": {"groupId": "1", "openPeriodId": "1"},
                },
            },
            format="json",
        )
        assert response.status_code == 400
        assert Notebook.objects.count() == before

    def test_metric_source_rejects_wrong_issue_category(self) -> None:
        group = self.create_group(project=self.project)
        response = self.client.post(
            self.start_url,
            data={
                "source": {
                    "type": "metric_open_period",
                    "ref": {"groupId": str(group.id), "openPeriodId": "1"},
                },
            },
            format="json",
        )
        assert response.status_code == 404

    def test_private_schema_matches_a_populated_orchestration_projection(self) -> None:
        with patched_settings(PRIVATE_SCHEMA_SETTINGS):
            schema = CustomGenerator().get_schema(public=True)
        path = (
            "/api/0/organizations/{organization_id_or_slug}/investigations/"
            "{notebook_id}/orchestration/"
        )
        investigation, _ = self.create_legacy_investigation(self.organization, self.user)
        investigation_id = investigation.id
        error = {
            "code": "tool_failed",
            "message": "The query timed out.",
            "retryable": True,
            "source": "investigator",
            "occurredAt": "2026-01-01T00:02:00+00:00",
        }
        tool = {"id": "tool-1", "title": "Query spans", "kind": "api", "status": "completed"}
        thought = {
            "id": "thought-1",
            "text": "Check the spans first.",
            "beforeActivityId": "tool-1",
        }
        evidence = {
            "id": "evidence-1",
            "title": "Slow checkout spans",
            "kind": "query",
            "reference": "spans:checkout",
            "url": "https://example.com/explore/",
            "summary": "p95 doubled after the deploy.",
            "data": {"p95": 1.8},
            "projectIds": [self.project.id],
        }
        # Every optional nested object filled in, validated the way a Seer event is
        # before it is stored.
        validator = OrchestrationProjectionSerializer(
            data={
                "runId": 4815,
                "investigationId": str(investigation_id),
                "sourceType": "manual",
                "workflowVersion": 3,
                "generation": 1,
                "phase": "reporting",
                "status": "processing",
                "broadScan": {
                    "status": "completed",
                    "summary": "Checkout latency rose after a deploy.",
                    "heartbeatAt": "2026-01-01T00:01:00+00:00",
                    "error": None,
                    "toolActivity": [tool],
                    "thoughts": [thought],
                    "generation": 1,
                    "attempt": 0,
                    "automaticRetryCount": 0,
                    "runId": 99,
                },
                "hypotheses": [
                    {
                        "id": "hypothesis-1",
                        "order": 0,
                        "statement": "The deploy slowed checkout",
                        "rationale": "Latency rose with the release.",
                        "status": "completed",
                        "effectiveStatus": "accepted",
                        "decisionSource": "user",
                        "confidence": 0.8,
                        "generation": 1,
                        "attempt": 0,
                        "automaticRetryCount": 0,
                        "investigatorRunId": 100,
                        "planningStatus": "completed",
                        "heartbeatAt": "2026-01-01T00:03:00+00:00",
                        "toolActivity": [tool],
                        "thoughts": [thought],
                        "evidence": [evidence],
                        "verificationSteps": [
                            {
                                "id": "step-1",
                                "order": 0,
                                "title": "Compare releases",
                                "objective": "Find the affected release",
                                "method": "Break latency down by release",
                                "status": "completed",
                                "result": "Only the latest release is slow.",
                                "evidence": [evidence],
                                "error": None,
                            }
                        ],
                        "agentVerdict": {
                            "verdict": "supported",
                            "confidence": 0.8,
                            "rationale": "Every check points at the release.",
                            "supportingEvidenceIds": ["evidence-1"],
                            "refutingEvidenceIds": [],
                            "remainingGaps": ["Regional breakdown"],
                            "decidedAt": "2026-01-01T00:04:00+00:00",
                        },
                        "userDisposition": {
                            "disposition": "accepted",
                            "userId": self.user.id,
                            "decidedAt": "2026-01-01T00:05:00+00:00",
                        },
                        "error": error,
                    }
                ],
                "report": {
                    "status": "composing",
                    "revision": 1,
                    "notebookRevision": 2,
                    "includedHypothesisIds": ["hypothesis-1"],
                    "primaryHypothesisId": "hypothesis-1",
                    "currentBlockKey": "summary",
                    "currentBlockStatus": "running",
                    "currentBlockToolActivity": [tool],
                    "currentBlockThoughts": [thought],
                    "heartbeatAt": "2026-01-01T00:06:00+00:00",
                    "automaticRetryCount": 0,
                    "clearIntent": {
                        "id": "clear-1",
                        "revision": 1,
                        "reason": "Hypotheses changed",
                        "requestedAt": "2026-01-01T00:06:00+00:00",
                        "completed": False,
                    },
                    "metadata": {
                        "status": "completed",
                        "title": "Why checkout slowed",
                        "summary": "A deploy slowed checkout",
                        "summaryDescription": "Latency rose with the release.",
                        "titleStatus": "completed",
                        "automaticRetryCount": 0,
                        "error": None,
                    },
                    "suggestedHypotheses": [
                        {"statement": "A cache regressed", "rationale": "Misses rose too."}
                    ],
                    "error": None,
                },
                "pendingInput": {"prompt": "Which region?", "missingFields": ["prompt"]},
                "investigatorScheduling": {
                    "maxConcurrency": 2,
                    "availableSlots": 1,
                    "activeHypothesisIds": ["hypothesis-1"],
                    "queuedHypothesisIds": [],
                    "nextHypothesisIds": [],
                },
                "cancellationIntents": [
                    {
                        "id": "cancel-1",
                        "scope": "hypothesis",
                        "targetId": "hypothesis-2",
                        "childRunId": 101,
                        "generation": 1,
                        "reason": "Rejected by the user",
                        "requestedAt": "2026-01-01T00:07:00+00:00",
                        "completed": True,
                    }
                ],
                "steeringIntents": [
                    {
                        "id": "steer-1",
                        "requestId": "request-1",
                        "instruction": "Check the cache first",
                        "target": "workflow",
                        "targetId": None,
                        "createdAt": "2026-01-01T00:08:00+00:00",
                        "completed": False,
                    }
                ],
                "errors": [error],
                "heartbeatAt": "2026-01-01T00:09:00+00:00",
                "updatedAt": "2026-01-01T00:09:00+00:00",
                "startedAt": "2026-01-01T00:00:00+00:00",
                "finishedAt": None,
                "activeSince": "2026-01-01T00:00:00+00:00",
                "activeTimeElapsedSeconds": 540.0,
            }
        )
        validator.is_valid(raise_exception=True)
        run = InvestigationOrchestrationRun.objects.get(investigation_id=investigation_id)
        run.projection = validator.validated_data
        run.save()

        response = self.client.get(self.orchestration_url(investigation_id))

        assert response.status_code == 200, response.data
        response_schema = schema["paths"][path]["get"]["responses"]["200"]["content"][
            "application/json"
        ]["schema"]
        OAS30Validator({**response_schema, "components": schema["components"]}).validate(
            orjson.loads(response.content)
        )
