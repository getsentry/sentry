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
