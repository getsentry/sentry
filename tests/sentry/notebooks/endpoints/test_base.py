from __future__ import annotations

from collections.abc import Sequence
from typing import Any
from uuid import uuid4

from django.test import override_settings
from django.urls import reverse
from rest_framework.response import Response
from rest_framework.test import APIClient

from sentry.investigations.models import InvestigationOrchestrationCommand
from sentry.notebooks.models import Notebook, NotebookBlock, NotebookProject, NotebookStatus
from sentry.seer import agent_token
from sentry.seer.endpoints.utils import ResolvedSeerRun, resolve_seer_run
from sentry.seer.models.run import SeerRun, SeerRunType
from sentry.seer.runs_search import queryset_for_query
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.helpers.notebook_producer_sources import register_example_source_type
from sentry.utils.security.orgauthtoken_token import generate_token, hash_token
from sentry.viewer_context import Actor, ActorType, ViewerContext, encode_viewer_context

SECRET = "notebook-writer-test-secret-thirty-two-bytes"
WRITE_SCOPES = ("org:read", "seer:write")


@override_settings(SEER_API_SHARED_SECRET=SECRET)
@with_feature(
    {
        "organizations:investigations": True,
        agent_token.FEATURE_FLAG: True,
    }
)
class NotebookWriterTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.notebook = self.create_notebook(
            organization=self.organization, created_by=self.user, title="Writers"
        )

    def url(self, name: str, **kwargs: Any) -> str:
        return reverse(name, kwargs={"organization_id_or_slug": self.organization.slug, **kwargs})

    def agent_client(self) -> APIClient:
        token, _ = agent_token.encode_agent_token(
            user_id=self.user.id,
            organization_id=self.organization.id,
            scopes=WRITE_SCOPES,
            session_id="notebook-writer",
        )
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        return client

    def viewer_client(self, actor: Actor, organization_id: int) -> APIClient:
        client = APIClient()
        client.credentials(
            HTTP_X_VIEWER_CONTEXT=encode_viewer_context(
                ViewerContext(actor=actor, organization_id=organization_id), key=SECRET
            )
        )
        return client

    def service_account_client(
        self, project_ids: list[int] | None = None, scope_list: Sequence[str] = WRITE_SCOPES
    ) -> tuple[APIClient, int]:
        """An account linked to `project_ids`, or to every project when it's None."""
        service_account = self.create_service_account(
            organization=self.organization,
            name="all-projects" if project_ids is None else "limited-projects",
            scope_list=scope_list,
            project_ids=project_ids or (),
            all_projects=project_ids is None,
        )
        actor = Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=service_account.id)
        return self.viewer_client(actor, self.organization.id), service_account.id

    def org_token_client(self) -> APIClient:
        token = generate_token(self.organization.slug, "")
        self.create_org_auth_token(
            organization_id=self.organization.id,
            name="notebook token",
            token_hashed=hash_token(token),
            token_last_characters=token[-4:],
            scope_list=["org:read"],
        )
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        return client

    def test_workflow_open_and_read_follow_the_service_accounts_projects(self) -> None:
        other = self.create_project(organization=self.organization)
        restricted, _ = self.service_account_client([self.project.id])
        url = self.url("sentry-api-0-organization-notebook-workflow", workflow_run_id=uuid4())
        project_ids = [self.project.id, other.id]
        data = {"title": "Restricted report", "projectIds": project_ids}
        assert (
            restricted.get(url, {"preflight": "1", "projectId": [str(self.project.id)]}).status_code
            == 200
        )
        assert (
            restricted.get(
                url, {"preflight": "1", "projectId": [str(i) for i in project_ids]}
            ).status_code
            == 403
        )
        assert restricted.get(url, {"preflight": 1}).status_code == 403
        assert restricted.post(url, data).status_code == 403
        opened = self.agent_client().post(url, data)
        details = self.url(
            "sentry-api-0-organization-notebook-details", notebook_id=opened.data["notebookId"]
        )
        assert restricted.get(url).status_code == 403
        assert restricted.get(details).status_code == 403
        assert restricted.post(url, {"title": "Retry"}).status_code == 403
        self.create_notebook_project(self.notebook, self.project)
        listing = restricted.get(self.url("sentry-api-0-organization-notebooks"))
        assert [item["id"] for item in listing.data] == [str(self.notebook.id)]
        all_projects, _ = self.service_account_client()
        assert all_projects.get(details).status_code == 200
        other.delete()
        published = Notebook.objects.get(pk=opened.data["notebookId"])
        assert list(published.projects.values_list("id", flat=True)) == [self.project.id]
        assert set(published.evidence_project_links.values_list("project_id", flat=True)) == {
            self.project.id,
            None,
        }
        assert all_projects.get(details).status_code == 200
        assert restricted.get(details).status_code == 403
        listing = restricted.get(self.url("sentry-api-0-organization-notebooks"))
        assert [item["id"] for item in listing.data] == [str(self.notebook.id)]
        self.login_as(self.user)
        assert self.client.get(url).status_code == 403

    def test_project_limited_reads_exclude_unscoped_notebooks(self) -> None:
        restricted, _ = self.service_account_client([self.project.id])
        unrestricted, _ = self.service_account_client()
        index = self.url("sentry-api-0-organization-notebooks")
        detail = self.url(
            "sentry-api-0-organization-notebook-details", notebook_id=self.notebook.id
        )
        assert restricted.get(index).data == []
        assert restricted.get(detail).status_code == 403
        assert [item["id"] for item in unrestricted.get(index).data] == [str(self.notebook.id)]
        assert unrestricted.get(detail).status_code == 200

    def test_disabled_investigations_blocks_workflow_notebook_producer(self) -> None:
        url = self.url("sentry-api-0-organization-notebook-workflow", workflow_run_id=uuid4())
        agent = self.agent_client()
        service_account, _ = self.service_account_client()
        assert agent.post(url, {"title": "Workflow report"}).status_code == 200

        with self.feature({"organizations:investigations": False}):
            for client in (agent, service_account):
                assert client.get(url).status_code == 404
                assert client.post(url, {"title": "Another report"}).status_code == 404
                assert client.patch(url, {}, format="json").status_code == 404
                assert client.put(url, {}, format="json").status_code == 404

    def test_only_seer_can_register_the_notebook_writer(self) -> None:
        run_id = uuid4()
        url = self.url("sentry-api-0-organization-notebook-workflow", workflow_run_id=run_id)
        writer_url = self.url(
            "sentry-api-0-organization-notebook-workflow-writer", workflow_run_id=run_id
        )
        agent = self.agent_client()
        assert agent.post(url, {"title": "Draft"}).status_code == 200
        body = {"seerRunStateId": 9234, "userId": self.user.id}
        service_account, _ = self.service_account_client()
        for client in (agent, service_account):
            assert client.put(writer_url, body).status_code in (401, 403)
        actor = Actor(type=ActorType.SYSTEM)
        other_org = self.viewer_client(actor, self.create_organization().id)
        assert other_org.put(writer_url, body).status_code == 403
        system = self.viewer_client(actor, self.organization.id)
        with self.feature({"organizations:investigations": False}):
            assert system.put(writer_url, body).status_code == 404
        assert agent.get(url).data["writerRunUuid"] is None
        receipt = system.put(writer_url, body)
        assert receipt.status_code == 200, receipt.data
        assert system.put(writer_url, body).data == receipt.data
        newer = system.put(writer_url, {**body, "seerRunStateId": 9235})
        assert newer.data["writerRunUuid"] != receipt.data["writerRunUuid"]
        assert agent.get(url).data["writerRunUuid"] == newer.data["writerRunUuid"]
        assert system.put(writer_url, body).status_code == 409

    def test_harness_registration_requires_the_current_checkpoint(self) -> None:
        run = self.create_workflow_run(self.organization, self.user)
        node = self.create_workflow_node_run(run, "notebook/write", {}, status="running")
        self.create_notebook_workflow_run(self.notebook, run)
        writer_url = self.url(
            "sentry-api-0-organization-notebook-workflow-writer", workflow_run_id=run.uuid
        )
        body = {
            "conversationId": "conv_writer",
            "nodeRunId": str(node.uuid),
            "attempt": 1,
            "userId": self.user.id,
        }
        actor = Actor(type=ActorType.SYSTEM)
        system = self.viewer_client(actor, self.organization.id)
        assert system.put(writer_url, body).status_code == 409
        node.update(checkpoint={**node.checkpoint, "conversation_id": "conv_writer"})
        assert self.agent_client().put(writer_url, body).status_code in (401, 403)

        other = self.create_organization()
        other_client = self.viewer_client(actor, other.id)
        assert other_client.put(writer_url, body).status_code == 403
        assert system.put(writer_url, {**body, "seerRunStateId": 321}).status_code == 400
        assert system.put(writer_url, {**body, "attempt": 0}).status_code == 400
        assert system.put(writer_url, {**body, "conversationId": 321}).status_code == 400
        for invalid in (
            {**body, "attempt": 2},
            {**body, "nodeRunId": str(uuid4())},
            {**body, "conversationId": "conv_unbound"},
        ):
            assert system.put(writer_url, invalid).status_code == 409
        assert not SeerRun.objects.filter(type=SeerRunType.HARNESS_NOTEBOOK_WRITER).exists()

        receipt = system.put(writer_url, body)
        assert receipt.status_code == 200, receipt.data
        assert system.put(writer_url, body).data == receipt.data
        writer = SeerRun.objects.get(
            organization=self.organization, harness_conversation_id="conv_writer"
        )
        assert str(writer.uuid) == receipt.data["writerRunUuid"]
        assert writer.seer_run_state_id is None
        assert (
            not queryset_for_query("", self.organization, self.user.id)
            .filter(pk=writer.pk)
            .exists()
        )
        resolved = resolve_seer_run(str(writer.uuid), self.organization)
        assert isinstance(resolved, Response) and resolved.status_code == 404
        explorer = self.create_seer_run(self.organization, seer_run_state_id=321)
        legacy = resolve_seer_run(321, self.organization)
        assert isinstance(legacy, ResolvedSeerRun) and legacy.uuid == str(explorer.uuid)

        next_run = self.create_workflow_run(self.organization, self.user)
        next_node = self.create_workflow_node_run(next_run, "notebook/write", {}, status="running")
        next_node.update(checkpoint={**next_node.checkpoint, "conversation_id": "conv_writer"})
        self.create_notebook_workflow_run(self.notebook, next_run)
        next_url = self.url(
            "sentry-api-0-organization-notebook-workflow-writer", workflow_run_id=next_run.uuid
        )
        assert system.put(next_url, {**body, "nodeRunId": str(next_node.uuid)}).status_code == 409

        other_notebook = self.create_notebook(organization=other, created_by=self.user)
        other_run = self.create_workflow_run(other, self.user)
        other_node = self.create_workflow_node_run(
            other_run, "notebook/write", {}, status="running"
        )
        other_node.update(checkpoint={**other_node.checkpoint, "conversation_id": "conv_writer"})
        self.create_notebook_workflow_run(other_notebook, other_run)
        other_url = reverse(
            "sentry-api-0-organization-notebook-workflow-writer", args=[other.slug, other_run.uuid]
        )
        other_receipt = other_client.put(other_url, {**body, "nodeRunId": str(other_node.uuid)})
        assert other_receipt.status_code == 200, other_receipt.data
        assert other_receipt.data["writerRunUuid"] != receipt.data["writerRunUuid"]

    def test_destination_must_cover_evidence_even_after_binding(self) -> None:
        other = self.create_project(organization=self.organization)
        self.create_notebook_project(self.notebook, self.project)
        agent = self.agent_client()
        url = self.url("sentry-api-0-organization-notebook-workflow", workflow_run_id=uuid4())
        destination = {"title": "Report", "notebookId": self.notebook.id}
        assert agent.post(url, {**destination, "projectIds": [other.id]}).status_code == 400
        assert agent.post(url, {**destination, "projectIds": []}).status_code == 400
        assert agent.get(url).data["notebookId"] is None
        assert agent.post(url, {**destination, "projectIds": [self.project.id]}).status_code == 200
        assert agent.post(url, {"title": "Reopen", "projectIds": [other.id]}).status_code == 400
        detail = self.url(
            "sentry-api-0-organization-notebook-details", notebook_id=self.notebook.id
        )
        assert (
            agent.put(
                detail,
                {"notebookVersion": self.notebook.version, "projectIds": [other.id]},
                format="json",
            ).status_code
            == 400
        )

    def sentry_app_client(self) -> APIClient:
        integration = self.create_internal_integration(
            organization=self.organization, scopes=["org:read"]
        )
        token = self.create_internal_integration_token(
            user=self.user, internal_integration=integration
        )
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token.token}")
        return client

    def write_everything(self, client: APIClient) -> list[int]:
        """Run each notebook and block mutation and return the status codes."""
        created = client.post(
            self.url("sentry-api-0-organization-notebooks"), {"title": "New"}, format="json"
        )
        block = client.post(
            self.url("sentry-api-0-organization-notebook-blocks", notebook_id=self.notebook.id),
            {"notebookVersion": self.notebook.version, "kind": "text", "content": "a"},
            format="json",
        )
        if block.status_code != 201:
            return [created.status_code, block.status_code]
        block_url = self.url(
            "sentry-api-0-organization-notebook-block-details",
            notebook_id=self.notebook.id,
            block_id=block.data["id"],
        )
        updated = client.put(
            block_url,
            {"notebookVersion": 2, "version": 1, "content": "b"},
            format="json",
        )
        ordered = client.put(
            self.url(
                "sentry-api-0-organization-notebook-block-order", notebook_id=self.notebook.id
            ),
            {"notebookVersion": 3, "blockIds": [int(block.data["id"])]},
            format="json",
        )
        deleted = client.delete(block_url, {"notebookVersion": 4, "version": 2}, format="json")
        return [
            created.status_code,
            block.status_code,
            updated.status_code,
            ordered.status_code,
            deleted.status_code,
        ]

    def test_closed_membership_hides_notebooks_from_every_principal(self) -> None:
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        self.login_as(self.user)
        service_account_client, _ = self.service_account_client()
        for client in (self.client, self.agent_client(), service_account_client):
            reads = [
                client.get(self.url("sentry-api-0-organization-notebooks")).status_code,
                client.get(
                    self.url(
                        "sentry-api-0-organization-notebook-details", notebook_id=self.notebook.id
                    )
                ).status_code,
            ]
            assert reads == [404, 404]
            assert self.write_everything(client) == [404, 404]
        assert not Notebook.objects.filter(title="New").exists()
        assert not NotebookBlock.objects.filter(notebook=self.notebook).exists()

    def test_agent_token_writes_as_its_user(self) -> None:
        assert self.write_everything(self.agent_client()) == [201, 201, 200, 200, 204]
        assert Notebook.objects.get(title="New").created_by_id == self.user.id
        block = NotebookBlock.objects.get(notebook=self.notebook)
        assert block.created_by_id == self.user.id
        assert block.last_edited_by_id == self.user.id

    def test_service_account_writes_without_a_user(self) -> None:
        client, service_account_id = self.service_account_client()
        assert self.write_everything(client) == [201, 201, 200, 200, 204]
        notebook = Notebook.objects.get(title="New")
        assert notebook.created_by_id is None
        assert notebook.created_by_service_account_id == service_account_id
        block = NotebookBlock.objects.get(notebook=self.notebook)
        assert block.created_by_id is None
        assert block.last_edited_by_id is None
        assert block.content == "b"

    def test_org_auth_token_cannot_write(self) -> None:
        assert self.write_everything(self.org_token_client()) == [403, 403]
        assert not Notebook.objects.filter(title="New").exists()
        assert not NotebookBlock.objects.filter(notebook=self.notebook).exists()

    def test_sentry_app_cannot_write(self) -> None:
        assert self.write_everything(self.sentry_app_client()) == [403, 403]
        assert not Notebook.objects.filter(title="New").exists()
        assert not NotebookBlock.objects.filter(notebook=self.notebook).exists()

    def test_rejected_principals_cannot_change_existing_blocks(self) -> None:
        block = self.create_notebook_block(notebook=self.notebook, position=0, kind="text")
        block_url = self.url(
            "sentry-api-0-organization-notebook-block-details",
            notebook_id=self.notebook.id,
            block_id=block.id,
        )
        order_url = self.url(
            "sentry-api-0-organization-notebook-block-order", notebook_id=self.notebook.id
        )
        for client in (self.org_token_client(), self.sentry_app_client()):
            assert (
                client.put(
                    block_url,
                    {"notebookVersion": 1, "version": 1, "content": "no"},
                    format="json",
                ).status_code
                == 403
            )
            assert (
                client.put(
                    order_url, {"notebookVersion": 1, "blockIds": [block.id]}, format="json"
                ).status_code
                == 403
            )
            assert (
                client.delete(
                    block_url, {"notebookVersion": 1, "version": 1}, format="json"
                ).status_code
                == 403
            )
        block.refresh_from_db()
        assert block.content == ""
        assert block.deleted_at is None

    def change_notebook(self, client: APIClient) -> list[int]:
        """Rename then archive the notebook and return the status codes."""
        url = self.url("sentry-api-0-organization-notebook-details", notebook_id=self.notebook.id)
        renamed = client.put(url, {"notebookVersion": 1, "title": "Renamed"}, format="json")
        archived = client.delete(url, {"notebookVersion": 2}, format="json")
        return [renamed.status_code, archived.status_code]

    def test_users_agents_and_service_accounts_change_notebooks(self) -> None:
        self.login_as(self.user)
        clients = [self.client, self.agent_client(), self.service_account_client()[0]]
        for client in clients:
            self.notebook = self.create_notebook(
                organization=self.organization, created_by=self.user, title="Writers"
            )
            assert self.change_notebook(client) == [200, 204]
            self.notebook.refresh_from_db()
            assert self.notebook.title == "Renamed"
            assert self.notebook.status == NotebookStatus.ARCHIVED

    def test_rejected_principals_cannot_change_notebooks(self) -> None:
        for client in (self.org_token_client(), self.sentry_app_client()):
            assert self.change_notebook(client) == [403, 403]
        self.notebook.refresh_from_db()
        assert self.notebook.title == "Writers"
        assert self.notebook.status == NotebookStatus.ACTIVE

    def test_service_account_archives_a_running_investigation(self) -> None:
        run = self.create_investigation_orchestration_run(
            investigation=self.notebook,
            projection={"workflowVersion": 1, "report": {"revision": 0, "status": "running"}},
        )
        client, _ = self.service_account_client()
        url = self.url("sentry-api-0-organization-notebook-details", notebook_id=self.notebook.id)

        with self.captureOnCommitCallbacks(execute=False):
            response = client.delete(url, {"notebookVersion": 1}, format="json")

        assert response.status_code == 204, response.data
        self.notebook.refresh_from_db()
        assert self.notebook.status == NotebookStatus.ARCHIVED
        assert not InvestigationOrchestrationCommand.objects.filter(orchestration_run=run).exists()

    def test_project_limited_service_account_cannot_change_other_notebooks(self) -> None:
        other = self.create_project(organization=self.organization)
        self.create_notebook_project(self.notebook, other)
        block = self.create_notebook_block(notebook=self.notebook, position=0, kind="text")
        client, _ = self.service_account_client(project_ids=[self.project.id])
        details_url = self.url(
            "sentry-api-0-organization-notebook-details", notebook_id=self.notebook.id
        )
        block_url = self.url(
            "sentry-api-0-organization-notebook-block-details",
            notebook_id=self.notebook.id,
            block_id=block.id,
        )

        responses = [
            client.put(details_url, {"notebookVersion": 1, "title": "No"}, format="json"),
            client.put(
                details_url,
                {"notebookVersion": 1, "projectIds": [self.project.id]},
                format="json",
            ),
            client.delete(details_url, {"notebookVersion": 1}, format="json"),
            client.post(
                self.url("sentry-api-0-organization-notebook-blocks", notebook_id=self.notebook.id),
                {"notebookVersion": 1, "kind": "text", "content": "no"},
                format="json",
            ),
            client.put(
                block_url, {"notebookVersion": 1, "version": 1, "content": "no"}, format="json"
            ),
            client.put(
                self.url(
                    "sentry-api-0-organization-notebook-block-order", notebook_id=self.notebook.id
                ),
                {"notebookVersion": 1, "blockIds": [block.id]},
                format="json",
            ),
            client.delete(block_url, {"notebookVersion": 1, "version": 1}, format="json"),
        ]

        assert [response.status_code for response in responses] == [403] * 7
        self.notebook.refresh_from_db()
        assert self.notebook.title == "Writers"
        assert self.notebook.status == NotebookStatus.ACTIVE
        assert list(self.notebook.projects.values_list("id", flat=True)) == [other.id]
        block.refresh_from_db()
        assert block.content == ""
        assert block.deleted_at is None

    def test_project_limited_service_account_creates_a_source_notebook(self) -> None:
        register_example_source_type(self)
        client, _ = self.service_account_client(project_ids=[self.project.id])

        response = client.post(
            self.url("sentry-api-0-organization-notebooks"),
            {
                "title": "Issue notebook",
                "source": {"type": "example_issue", "issueId": 7, "projectId": self.project.id},
            },
            format="json",
        )

        assert response.status_code == 201, response.data
        assert response.data["projectIds"] == [self.project.id]

    def test_service_account_needs_every_project_for_an_unscoped_notebook(self) -> None:
        self.create_notebook_project(self.notebook, self.project)
        client, _ = self.service_account_client(project_ids=[self.project.id])

        created = client.post(
            self.url("sentry-api-0-organization-notebooks"), {"title": "Unscoped"}, format="json"
        )
        cleared = client.put(
            self.url("sentry-api-0-organization-notebook-details", notebook_id=self.notebook.id),
            {"notebookVersion": 1, "projectIds": []},
            format="json",
        )

        assert [created.status_code, cleared.status_code] == [403, 403]
        assert not Notebook.objects.filter(title="Unscoped").exists()
        assert list(self.notebook.projects.values_list("id", flat=True)) == [self.project.id]

    def test_service_account_only_attaches_its_own_projects(self) -> None:
        other = self.create_project(organization=self.organization)
        self.create_notebook_project(self.notebook, self.project)
        client, _ = self.service_account_client(project_ids=[self.project.id])
        index_url = self.url("sentry-api-0-organization-notebooks")
        details_url = self.url(
            "sentry-api-0-organization-notebook-details", notebook_id=self.notebook.id
        )

        assert (
            client.post(
                index_url, {"title": "Other", "projectIds": [other.id]}, format="json"
            ).status_code
            == 403
        )
        assert (
            client.put(
                details_url, {"notebookVersion": 1, "projectIds": [other.id]}, format="json"
            ).status_code
            == 403
        )
        assert not Notebook.objects.filter(title="Other").exists()
        assert list(self.notebook.projects.values_list("id", flat=True)) == [self.project.id]

        created = client.post(
            index_url, {"title": "Mine", "projectIds": [self.project.id]}, format="json"
        )
        assert created.status_code == 201, created.data
        updated = client.put(
            details_url, {"notebookVersion": 1, "projectIds": [self.project.id]}, format="json"
        )
        assert updated.status_code == 200, updated.data
        assert list(
            NotebookProject.objects.filter(notebook=self.notebook).values_list(
                "project_id", flat=True
            )
        ) == [self.project.id]
