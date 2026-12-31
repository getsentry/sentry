from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch
from uuid import uuid4

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from sentry_protos.billing.v1.common.v1 import seer_billing_feature_pb2 as billing

from sentry.notebooks.models import NotebookBlockExecution, NotebookBlockExecutionStatus
from sentry.seer import agent_token
from sentry.seer.models.run import SeerRunType
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.features import with_feature

FEATURE = "organizations:investigations"


def query_result() -> dict[str, object]:
    return {
        "schemaVersion": 1,
        "tableMarkdown": "| Query | Errors |\n| --- | ---: |\n| is:unresolved | 12 |",
        "isEmpty": False,
        "queryLinks": [],
    }


@with_feature(FEATURE)
class NotebookQueryExecutionEndpointTest(APITestCase):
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
        self.url = reverse(
            "sentry-api-0-organization-notebook-block-executions",
            kwargs={
                "organization_id_or_slug": self.organization.slug,
                "notebook_id": self.notebook.id,
                "block_id": self.block.id,
            },
        )

    @patch("sentry.notebooks.endpoints.organization_notebook_block_execution_index.SeerAgentClient")
    def test_saved_embed_does_not_dispatch_a_run(self, mock_client: MagicMock) -> None:
        block = self.create_notebook_block(notebook=self.notebook, position=1, kind="embed")
        url = reverse(
            "sentry-api-0-organization-notebook-block-executions",
            args=[self.organization.slug, self.notebook.id, block.id],
        )
        response = self.client.post(
            url, {"notebookVersion": self.notebook.version, "version": block.version}, format="json"
        )
        assert response.status_code == 400
        assert not block.executions.exists()
        mock_client.return_value.start_run.assert_not_called()

    @patch("sentry.notebooks.endpoints.organization_notebook_block_execution_index.SeerAgentClient")
    def test_user_token_is_refused(self, mock_client: MagicMock) -> None:
        member = self.create_user()
        self.create_member(organization=self.organization, user=member, role="member", teams=[])
        token = self.create_user_auth_token(user=member, scope_list=["org:read"])
        response = self.client.post(
            self.url,
            data={"notebookVersion": self.notebook.version, "version": self.block.version},
            format="json",
            HTTP_AUTHORIZATION=f"Bearer {token.token}",
        )
        assert response.status_code == 403, response.data
        assert response.data["detail"]["code"] == "user-required"
        mock_client.return_value.start_run.assert_not_called()

    @with_feature("organizations:seer-agent-token-flow")
    @override_settings(SEER_API_SHARED_SECRET="test-seer-api-shared-secret-thirty-two")
    @patch("sentry.notebooks.endpoints.organization_notebook_block_execution_index.SeerAgentClient")
    def test_agent_token_is_refused(self, mock_client: MagicMock) -> None:
        member = self.create_user()
        self.create_member(organization=self.organization, user=member, role="member", teams=[])
        token, _ = agent_token.encode_agent_token(
            user_id=member.id,
            organization_id=self.organization.id,
            scopes=["org:read"],
            session_id="s1",
        )
        response = self.client.post(
            self.url,
            data={"notebookVersion": self.notebook.version, "version": self.block.version},
            format="json",
            HTTP_AUTHORIZATION=f"Bearer {token}",
        )
        assert response.status_code == 403, response.data
        assert response.data["detail"]["code"] == "user-required"
        mock_client.return_value.start_run.assert_not_called()

    @patch("sentry.notebooks.endpoints.organization_notebook_block_execution_index.SeerAgentClient")
    def test_starts_and_persists_an_immutable_execution(self, mock_client: MagicMock) -> None:
        member = self.create_user()
        self.create_member(organization=self.organization, user=member, role="member", teams=[])
        self.login_as(member)
        self.notebook.filters = {
            "datetime": {"period": "24h"},
            "environments": ["production"],
            "interval": "1h",
            "releases": ["backend@1.2.3"],
        }
        self.notebook.save(update_fields=["filters"])
        run = self.create_seer_run(organization=self.organization, type=SeerRunType.FEATURE_RUN)

        def start_run(*args: Any, **kwargs: Any) -> Any:
            kwargs["on_run_created"](run)
            return run

        mock_client.return_value.start_run.side_effect = start_run
        response = self.client.post(
            self.url,
            data={
                "notebookVersion": self.notebook.version,
                "version": self.block.version,
            },
            format="json",
        )

        assert response.status_code == 202, response.data
        execution = NotebookBlockExecution.objects.get(id=response.data["id"])
        assert execution.status == NotebookBlockExecutionStatus.RUNNING
        assert execution.seer_run == run
        assert execution.input_snapshot["prompt"] == self.block.prompt
        assert execution.input_snapshot["projectIds"] == [self.project.id]
        self.block.refresh_from_db()
        assert self.block.current_execution == execution
        prompt = mock_client.return_value.start_run.call_args.args[0]
        assert '"projectSlugs":["' + self.project.slug + '"]' in prompt
        assert '"environments":["production"]' in prompt
        assert '"releases":["backend@1.2.3"]' in prompt
        assert mock_client.return_value.start_run.call_args.kwargs["record_in_history"] is False
        assert (
            mock_client.return_value.start_run.call_args.kwargs["billing_feature"]
            == billing.SEER_BILLING_FEATURE_INVESTIGATIONS
        )

    @patch("sentry.notebooks.endpoints.organization_notebook_block_execution_index.SeerAgentClient")
    def test_retry_while_running_returns_the_same_execution(self, mock_client: MagicMock) -> None:
        run = self.create_seer_run(organization=self.organization, type=SeerRunType.FEATURE_RUN)

        def start_run(*args: Any, **kwargs: Any) -> Any:
            kwargs["on_run_created"](run)
            return run

        mock_client.return_value.start_run.side_effect = start_run
        body = {
            "notebookVersion": self.notebook.version,
            "requestId": str(uuid4()),
            "version": self.block.version,
        }
        first = self.client.post(self.url, data=body, format="json")
        second = self.client.post(self.url, data=body, format="json")

        assert first.status_code == second.status_code == 202
        assert first.data["id"] == second.data["id"]
        assert mock_client.return_value.start_run.call_count == 1

    @patch("sentry.notebooks.endpoints.organization_notebook_block_execution_index.SeerAgentClient")
    def test_new_run_request_supersedes_an_identical_running_execution(
        self, mock_client: MagicMock
    ) -> None:
        runs = [
            self.create_seer_run(organization=self.organization, type=SeerRunType.FEATURE_RUN),
            self.create_seer_run(organization=self.organization, type=SeerRunType.FEATURE_RUN),
        ]

        def start_run(*args: Any, **kwargs: Any) -> Any:
            run = runs.pop(0)
            kwargs["on_run_created"](run)
            return run

        mock_client.return_value.start_run.side_effect = start_run
        body = {
            "notebookVersion": self.notebook.version,
            "version": self.block.version,
        }
        first = self.client.post(self.url, data={**body, "requestId": str(uuid4())}, format="json")
        second = self.client.post(self.url, data={**body, "requestId": str(uuid4())}, format="json")

        assert first.status_code == second.status_code == 202
        assert first.data["id"] != second.data["id"]
        assert mock_client.return_value.start_run.call_count == 2
        self.block.refresh_from_db()
        assert self.block.current_execution is not None
        assert str(self.block.current_execution.id) == second.data["id"]

    @patch("sentry.notebooks.endpoints.organization_notebook_block_execution_index.SeerAgentClient")
    def test_hidden_template_hint_is_forwarded_without_a_request_dataset(
        self, mock_client: MagicMock
    ) -> None:
        self.block.config = {"datasetHint": "metrics"}
        self.block.save(update_fields=["config"])
        run = self.create_seer_run(organization=self.organization, type=SeerRunType.FEATURE_RUN)

        def start_run(*args: Any, **kwargs: Any) -> Any:
            kwargs["on_run_created"](run)
            return run

        mock_client.return_value.start_run.side_effect = start_run
        response = self.client.post(
            self.url,
            data={
                "notebookVersion": self.notebook.version,
                "version": self.block.version,
            },
            format="json",
        )

        assert response.status_code == 202
        prompt = mock_client.return_value.start_run.call_args.args[0]
        assert '"datasetHint":"metrics"' in prompt

    @patch("sentry.notebooks.endpoints.organization_notebook_block_execution_index.SeerAgentClient")
    def test_dispatch_failure_cancels_other_active_cells(self, mock_client: MagicMock) -> None:
        sibling_block = self.create_notebook_block(
            notebook=self.notebook,
            kind="text",
            prompt="Explain the spike",
            position=1,
        )
        sibling_execution = self.create_notebook_block_execution(
            block=sibling_block,
            executor="text_generation",
            status=NotebookBlockExecutionStatus.RUNNING,
            block_version=sibling_block.version,
        )
        sibling_block.current_execution = sibling_execution
        sibling_block.save(update_fields=["current_execution"])
        mock_client.return_value.start_run.side_effect = RuntimeError("Seer unavailable")

        response = self.client.post(
            self.url,
            data={
                "notebookVersion": self.notebook.version,
                "version": self.block.version,
            },
            format="json",
        )

        assert response.status_code == 500
        failed_execution = NotebookBlockExecution.objects.get(block=self.block)
        sibling_execution.refresh_from_db()
        assert failed_execution.status == NotebookBlockExecutionStatus.FAILED
        assert sibling_execution.status == NotebookBlockExecutionStatus.CANCELLED
        assert sibling_execution.error == {
            "code": "investigation_execution_failed",
            "message": "Cancelled because another cell in this investigation failed.",
        }


@with_feature(FEATURE)
class NotebookTextExecutionEndpointTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)
        self.notebook = self.create_notebook(
            organization=self.organization,
            created_by=self.user,
            title="Text generation",
        )
        self.create_notebook_project(notebook=self.notebook, project=self.project)
        self.context_block = self.create_notebook_block(
            notebook=self.notebook,
            kind="query",
            title="Error trend",
            prompt="Show errors over time",
        )
        context_execution = self.create_notebook_block_execution(
            block=self.context_block,
            executor="code_mode",
            status=NotebookBlockExecutionStatus.COMPLETED,
            block_version=self.context_block.version,
            input_snapshot={"projectIds": [self.project.id]},
            input_fingerprint="c" * 64,
            result=query_result(),
        )
        context_execution.data_projects.add(self.project)
        self.context_block.current_execution = context_execution
        self.context_block.result_execution = context_execution
        self.context_block.save(update_fields=["current_execution", "result_execution"])
        self.block = self.create_notebook_block(
            notebook=self.notebook,
            kind="text",
            title="Summary",
            prompt="Explain the most important change.",
        )
        self.url = reverse(
            "sentry-api-0-organization-notebook-block-executions",
            kwargs={
                "organization_id_or_slug": self.organization.slug,
                "notebook_id": self.notebook.id,
                "block_id": self.block.id,
            },
        )

    @patch("sentry.notebooks.endpoints.organization_notebook_block_execution_index.SeerAgentClient")
    def test_starts_text_generation_with_typed_context(self, mock_client: MagicMock) -> None:
        rich = self.create_notebook_block(
            notebook=self.notebook,
            kind="embed",
            embed_summary="Errors increased.\nsource-query",
            embed_source="source-query",
        )
        sibling_text = self.create_notebook_block(
            notebook=self.notebook,
            kind="text",
            title="Release notes",
            content="Checkout was deployed yesterday.",
        )
        failed_query = self.create_notebook_block(
            notebook=self.notebook,
            kind="query",
            title="Failed query",
            prompt="Find transactions",
        )
        failed_execution = self.create_notebook_block_execution(
            block=failed_query,
            executor="code_mode",
            status=NotebookBlockExecutionStatus.FAILED,
            block_version=failed_query.version,
            input_snapshot={"projectIds": [self.project.id]},
            input_fingerprint="f" * 64,
            error={"detail": "Query failed"},
        )
        failed_query.current_execution = failed_execution
        failed_query.save(update_fields=["current_execution"])
        self.context_block.stale_at = timezone.now()
        self.context_block.save(update_fields=["stale_at"])
        run = self.create_seer_run(organization=self.organization, type=SeerRunType.FEATURE_RUN)

        def start_run(*args: Any, **kwargs: Any) -> Any:
            kwargs["on_run_created"](run)
            return run

        mock_client.return_value.start_run.side_effect = start_run
        response = self.client.post(
            self.url,
            data={
                "notebookVersion": self.notebook.version,
                "version": self.block.version,
            },
            format="json",
        )

        assert response.status_code == 202, response.data
        execution = NotebookBlockExecution.objects.get(id=response.data["id"])
        assert execution.executor == "text_generation"
        context = {item["block_id"]: item for item in execution.input_snapshot["context"]}
        assert set(context) == {
            str(rich.id),
            str(self.context_block.id),
            str(sibling_text.id),
            str(failed_query.id),
        }
        assert context[str(self.context_block.id)]["stale"] is True
        assert context[str(self.context_block.id)]["result"]["tableMarkdown"]
        assert context[str(sibling_text.id)]["status"] == "not_run"
        assert context[str(sibling_text.id)]["content"] == "Checkout was deployed yesterday."
        assert context[str(failed_query.id)]["status"] == "failed"
        assert "result" not in context[str(failed_query.id)]
        call = mock_client.return_value.start_run.call_args
        assert call.kwargs["record_in_history"] is False
        assert "Errors increased." in call.args[0]
        assert "source-query" in call.args[0]
        assert "is:unresolved" in call.args[0]
        assert "two or three short paragraphs" in call.args[0]
