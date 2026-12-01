from __future__ import annotations

from unittest.mock import MagicMock, patch

from django.urls import reverse

from sentry.seer.agent.client_models import MemoryBlock, Message, SeerRunState
from sentry.seer.models.run import SeerRunType
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.features import with_feature
from sentry.utils import json

METADATA = json.dumps(
    {
        "title": "Checkout errors",
        "summary": "Checkout errors crossed the threshold",
        "summary_description": "One endpoint drove most errors.",
    }
)


@with_feature("organizations:investigations")
@patch("sentry.notebooks.endpoints.organization_notebook_title_generation.SeerAgentClient")
class OrganizationNotebookTitleGenerationTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)
        self.notebook = self.create_notebook(
            organization=self.organization, created_by=self.user, title="Untitled investigation"
        )
        self.create_notebook_project(notebook=self.notebook, project=self.project)
        self.notebook.update(
            title_generation_status="running",
            title_seer_run=self.create_seer_run(
                organization=self.organization,
                type=SeerRunType.EXPLORER,
                seer_run_state_id=42,
            ),
        )

    def assert_no_preview(
        self,
        mock_client: MagicMock,
        *,
        content: str,
        run_status: str,
        title_status: str,
    ) -> None:
        mock_client.return_value.get_run.return_value = SeerRunState(
            run_id=42,
            blocks=[
                MemoryBlock(
                    id="title",
                    timestamp="2026-08-03T00:00:00Z",
                    message=Message(role="assistant", content=content),
                )
            ],
            status=run_status,
            updated_at="2026-08-03T00:00:00Z",
        )
        response = self.client.get(
            reverse(
                "sentry-api-0-organization-notebook-title-generation",
                kwargs={
                    "organization_id_or_slug": self.organization.slug,
                    "notebook_id": self.notebook.id,
                },
            )
        )
        assert response.status_code == 200, response.data
        assert response.data == {"status": title_status, "preview": None}

    def test_partial_result_has_no_preview(self, mock_client: MagicMock) -> None:
        self.assert_no_preview(
            mock_client,
            content='{"title":"Checkout errors',
            run_status="processing",
            title_status="running",
        )

    def test_invalid_result_has_no_preview(self, mock_client: MagicMock) -> None:
        self.assert_no_preview(
            mock_client,
            content='{"title":"Checkout errors"}',
            run_status="completed",
            title_status="failed",
        )

    def test_completed_result_has_no_preview(self, mock_client: MagicMock) -> None:
        self.assert_no_preview(
            mock_client, content=METADATA, run_status="completed", title_status="completed"
        )
        self.notebook.refresh_from_db()
        assert self.notebook.title == "Checkout errors"

    def test_finished_title_does_not_call_seer(self, mock_client: MagicMock) -> None:
        self.notebook.update(title_generation_status="completed")
        self.assert_no_preview(
            mock_client, content=METADATA, run_status="completed", title_status="completed"
        )
        mock_client.return_value.get_run.assert_not_called()
