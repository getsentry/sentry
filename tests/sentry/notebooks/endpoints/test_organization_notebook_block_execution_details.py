from __future__ import annotations

from unittest.mock import MagicMock, patch

from django.urls import reverse

from sentry.notebooks.models import NotebookBlockExecution, NotebookBlockExecutionStatus
from sentry.notebooks.services import (
    mark_block_execution_cancelled,
    mark_block_execution_resumed,
    mark_block_execution_stopping,
)
from sentry.seer.models.run import SeerRunType
from sentry.silo.base import SiloMode
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.silo import assume_test_silo_mode

FEATURE = "organizations:investigations"


@with_feature(FEATURE)
class NotebookBlockExecutionDetailsEndpointTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)
        self.notebook = self.create_notebook(
            organization=self.organization,
            created_by=self.user,
            title="Query execution",
        )
        self.create_notebook_project(notebook=self.notebook, project=self.project)
        self.block = self.create_notebook_block(
            notebook=self.notebook,
            kind="query",
            prompt="Show unresolved errors over the last day",
            display={"type": "table"},
        )

    def execution_url(self, execution: NotebookBlockExecution) -> str:
        return reverse(
            "sentry-api-0-organization-notebook-block-execution-details",
            kwargs={
                "organization_id_or_slug": self.organization.slug,
                "notebook_id": self.notebook.id,
                "block_id": self.block.id,
                "execution_id": execution.id,
            },
        )

    def awaiting_input_execution(self) -> NotebookBlockExecution:
        seer_run = self.create_seer_run(
            organization=self.organization,
            type=SeerRunType.EXPLORER,
            seer_run_state_id=77,
        )
        return self.create_notebook_block_execution(
            block=self.block,
            seer_run=seer_run,
            executor="code_mode",
            status=NotebookBlockExecutionStatus.AWAITING_INPUT,
            block_version=self.block.version,
            input_snapshot={"projectIds": [self.project.id]},
        )

    @patch(
        "sentry.notebooks.endpoints.organization_notebook_block_execution_details."
        "make_agent_update_request"
    )
    def test_resume_forwards_the_user_response_and_marks_it_running(
        self, mock_update: MagicMock
    ) -> None:
        mock_update.return_value.status = 200
        execution = self.awaiting_input_execution()

        response = self.client.patch(
            self.execution_url(execution),
            data={"inputId": "clarify-1", "responseData": "the checkout project"},
            format="json",
        )

        assert response.status_code == 202
        payload = mock_update.call_args.args[0]
        assert payload["payload"] == {
            "type": "user_input_response",
            "input_id": "clarify-1",
            "response_data": "the checkout project",
        }
        execution.refresh_from_db()
        assert execution.status == NotebookBlockExecutionStatus.RUNNING

    def test_resume_rejects_a_body_without_an_input_id(self) -> None:
        execution = self.awaiting_input_execution()

        response = self.client.patch(
            self.execution_url(execution),
            data={"responseData": "the checkout project"},
            format="json",
        )

        assert response.status_code == 400
        assert "inputId" in response.data

    @patch(
        "sentry.notebooks.endpoints.organization_notebook_block_execution_details."
        "make_agent_update_request"
    )
    def test_user_token_cannot_resume_execution(self, mock_update: MagicMock) -> None:
        execution = self.awaiting_input_execution()
        member = self.create_user()
        self.create_member(organization=self.organization, user=member, role="member", teams=[])
        with assume_test_silo_mode(SiloMode.CONTROL):
            token = self.create_user_auth_token(user=member, scope_list=["org:read"])
            self.client.logout()

        response = self.client.patch(
            self.execution_url(execution),
            data={"inputId": "clarify-1", "responseData": "the checkout project"},
            format="json",
            HTTP_AUTHORIZATION=f"Bearer {token.token}",
        )

        assert response.status_code == 403, response.data
        assert response.data["detail"]["code"] == "user-required"
        mock_update.assert_not_called()

    @patch("sentry.notebooks.endpoints.organization_notebook_block_execution_details.interrupt_run")
    def test_stop_reaches_a_terminal_status_even_when_the_interrupt_fails(
        self, interrupt_run: MagicMock
    ) -> None:
        # A stopping execution counts as in flight, so it would block the block for good.
        interrupt_run.side_effect = RuntimeError("Unable to stop the agent run")
        execution = self.awaiting_input_execution()

        response = self.client.delete(self.execution_url(execution))

        # The caller still sees the upstream failure, but the row is not left in flight.
        assert response.status_code == 500
        execution.refresh_from_db()
        assert execution.status == NotebookBlockExecutionStatus.CANCELLED
        assert execution.completed_at is not None

    @patch("sentry.notebooks.services.executions.record_execution_cancelled")
    def test_stop_closes_a_pending_execution_that_never_reached_seer(
        self, record_cancelled: MagicMock
    ) -> None:
        execution = self.create_notebook_block_execution(
            block=self.block,
            executor="code_mode",
            status=NotebookBlockExecutionStatus.PENDING,
            block_version=self.block.version,
            input_snapshot={"projectIds": [self.project.id]},
        )

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.delete(self.execution_url(execution))

        assert response.status_code == 204
        execution.refresh_from_db()
        assert execution.status == NotebookBlockExecutionStatus.CANCELLED
        record_cancelled.assert_called_once_with(execution, reason="user_requested")

    @patch("sentry.notebooks.endpoints.organization_notebook_block_execution_details.interrupt_run")
    @patch(
        "sentry.notebooks.endpoints.organization_notebook_block_execution_details."
        "make_agent_update_request"
    )
    def test_integration_token_cannot_resume_or_stop_execution(
        self, mock_update: MagicMock, mock_interrupt: MagicMock
    ) -> None:
        execution = self.awaiting_input_execution()
        with assume_test_silo_mode(SiloMode.CONTROL):
            internal_integration = self.create_internal_integration(
                name="Internal App", organization=self.organization, scopes=["org:read"]
            )
            token = self.create_internal_integration_token(
                user=self.user, internal_integration=internal_integration
            )
            self.client.logout()

        response = self.client.patch(
            self.execution_url(execution),
            data={"inputId": "clarify-1", "responseData": "the checkout project"},
            format="json",
            HTTP_AUTHORIZATION=f"Bearer {token.token}",
        )
        assert response.status_code == 403

        response = self.client.delete(
            self.execution_url(execution), HTTP_AUTHORIZATION=f"Bearer {token.token}"
        )
        assert response.status_code == 403

        mock_update.assert_not_called()
        mock_interrupt.assert_not_called()
        execution.refresh_from_db()
        assert execution.status == NotebookBlockExecutionStatus.AWAITING_INPUT

    def test_resume_does_not_revive_a_finished_execution(self) -> None:
        execution = self.awaiting_input_execution()
        execution.update(status=NotebookBlockExecutionStatus.COMPLETED)

        assert not mark_block_execution_resumed(execution)

        execution.refresh_from_db()
        assert execution.status == NotebookBlockExecutionStatus.COMPLETED

    def test_stop_does_not_overwrite_a_concurrent_completion(self) -> None:
        execution = self.awaiting_input_execution()
        execution.update(status=NotebookBlockExecutionStatus.COMPLETED)

        assert not mark_block_execution_stopping(execution)
        assert not mark_block_execution_cancelled(execution)

        execution.refresh_from_db()
        assert execution.status == NotebookBlockExecutionStatus.COMPLETED

    def test_notebooks_feature_is_required_for_run_state(self) -> None:
        execution = self.create_notebook_block_execution(
            block=self.block,
            executor="code_mode",
            status=NotebookBlockExecutionStatus.PENDING,
            block_version=self.block.version,
            input_snapshot={"projectIds": [self.project.id]},
        )
        execution_url = reverse(
            "sentry-api-0-organization-notebook-block-execution-details",
            kwargs={
                "organization_id_or_slug": self.organization.slug,
                "notebook_id": self.notebook.id,
                "block_id": self.block.id,
                "execution_id": execution.id,
            },
        )

        with self.feature({FEATURE: False}):
            assert self.client.get(execution_url).status_code == 404
            assert self.client.patch(execution_url, data={}, format="json").status_code == 404
            assert self.client.delete(execution_url).status_code == 404
