from __future__ import annotations

from collections.abc import Callable
from threading import Event
from typing import Any
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from django.db import close_old_connections, connections, router, transaction
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.response import Response

from sentry.db.models.fields.bounded import BoundedPositiveIntegerField
from sentry.investigations.models import WorkflowRun
from sentry.investigations.services.workflow_runtime import update_checkpoint
from sentry.notebooks.contracts import MAX_MARKDOWN_CHARS
from sentry.notebooks.models import (
    Notebook,
    NotebookBlock,
    NotebookBlockExecution,
    NotebookBlockExecutionStatus,
    NotebookProject,
    NotebookStatus,
)
from sentry.notebooks.services.notebooks import NotebookWriterConflict
from sentry.notebooks.services.producer_writes import MAX_REVISION_STEP
from sentry.notebooks.services.workflow import link_writer_run, write_workflow_block
from sentry.seer import agent_token
from sentry.testutils.cases import APITestCase, TransactionTestCase
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.helpers.notebook_producer_sources import register_example_source_type
from sentry.utils.concurrent import ContextPropagatingThreadPoolExecutor
from sentry.viewer_context import Actor, ActorType, ViewerContext, encode_viewer_context

FEATURE = "organizations:investigations"
SECRET = "notebook-producer-test-secret-thirty-two-bytes"


@with_feature(FEATURE)
class NotebookBlockIndexEndpointTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)
        self.notebook = self.create_notebook(
            organization=self.organization,
            created_by=self.user,
            title="Block tests",
        )

    def blocks_url(self) -> str:
        return reverse(
            "sentry-api-0-organization-notebook-blocks",
            kwargs={
                "organization_id_or_slug": self.organization.slug,
                "notebook_id": self.notebook.id,
            },
        )

    def test_create_block(self) -> None:
        response = self.client.post(
            self.blocks_url(),
            data={
                "notebookVersion": 1,
                "kind": "query",
                "content": "find slow transactions",
                "generationPrompt": "Generate the query",
                "display": {"type": "bar", "xAxis": "release", "yAxes": ["count"]},
            },
            format="json",
        )
        assert response.status_code == 201, response.data
        assert response.data["content"] == "find slow transactions"
        assert response.data["generationPrompt"] == "Generate the query"
        assert response.data["generatedContent"] == ""

        block = NotebookBlock.objects.get(id=response.data["id"])
        assert block.notebook_id == self.notebook.id

        self.notebook.refresh_from_db()
        assert self.notebook.version == 2

    def test_display_validation(self) -> None:
        response = self.client.post(
            self.blocks_url(),
            data={
                "notebookVersion": self.notebook.version,
                "kind": "query",
                "display": {"type": "line", "xAxis": "time", "yAxes": []},
            },
            format="json",
        )
        assert response.status_code == 400

        response = self.client.post(
            self.blocks_url(),
            data={
                "notebookVersion": self.notebook.version,
                "kind": "text",
                "display": {"type": "table"},
            },
            format="json",
        )
        assert response.status_code == 400

        response = self.client.post(
            self.blocks_url(),
            data={
                "notebookVersion": self.notebook.version,
                "kind": "query",
                "content": "Show error volume",
                "display": {
                    "version": 1,
                    "type": "table",
                    "defaultView": "chart",
                    "queryCollapsed": True,
                },
            },
            format="json",
        )
        assert response.status_code == 201, response.data

    def test_versioned_display_rejects_invalid_field_types(self) -> None:
        response = self.client.post(
            self.blocks_url(),
            data={
                "notebookVersion": self.notebook.version,
                "kind": "query",
                "display": {"version": 1.0, "type": "table"},
            },
            format="json",
        )
        assert response.status_code == 400

        response = self.client.post(
            self.blocks_url(),
            data={
                "notebookVersion": self.notebook.version,
                "kind": "text",
                "display": {"version": True, "type": "markdown"},
            },
            format="json",
        )
        assert response.status_code == 400

        response = self.client.post(
            self.blocks_url(),
            data={
                "notebookVersion": self.notebook.version,
                "kind": "query",
                "display": {"version": 1, "type": []},
            },
            format="json",
        )
        assert response.status_code == 400

        response = self.client.post(
            self.blocks_url(),
            data={
                "notebookVersion": self.notebook.version,
                "kind": "query",
                "display": {
                    "version": 1,
                    "type": "table",
                    "stacked": "yes",
                },
            },
            format="json",
        )
        assert response.status_code == 400

        response = self.client.post(
            self.blocks_url(),
            data={
                "notebookVersion": self.notebook.version,
                "kind": "query",
                "display": {
                    "version": 1,
                    "type": "table",
                    "topN": True,
                },
            },
            format="json",
        )
        assert response.status_code == 400

    def test_text_display_accepts_persisted_prompt_collapse(self) -> None:
        response = self.client.post(
            self.blocks_url(),
            data={
                "notebookVersion": self.notebook.version,
                "kind": "text",
                "generationPrompt": "Summarize the context",
                "display": {
                    "version": 1,
                    "type": "markdown",
                    "promptCollapsed": True,
                },
            },
            format="json",
        )
        assert response.status_code == 201, response.data
        assert response.data["display"]["promptCollapsed"] is True


@override_settings(SEER_API_SHARED_SECRET=SECRET)
@with_feature({FEATURE: True, agent_token.FEATURE_FLAG: True})
class NotebookProducerBlockTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        service_account = self.create_service_account(
            organization=self.organization, scope_list=["org:read"], all_projects=True
        )
        self.client.credentials(
            HTTP_X_VIEWER_CONTEXT=encode_viewer_context(
                ViewerContext(
                    actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=service_account.id),
                    organization_id=self.organization.id,
                ),
                key=SECRET,
            )
        )
        register_example_source_type(self)
        self.notebook = self.create_notebook(
            organization=self.organization,
            created_by=self.user,
            title="Producer blocks",
            source_type="example_issue",
            source_key="example_issue:7",
            source={"type": "example_issue", "ref": {"issueId": 7}},
            source_revision=1,
        )
        self.create_notebook_project(self.notebook, self.project)
        self.url = self.blocks_url(self.notebook)

    def blocks_url(self, notebook: Notebook) -> str:
        return reverse(
            "sentry-api-0-organization-notebook-blocks",
            kwargs={
                "organization_id_or_slug": self.organization.slug,
                "notebook_id": notebook.id,
            },
        )

    def write(self, **data: Any) -> Response:
        return self.client.post(
            self.url,
            data={"key": "summary", "revision": 1, "kind": "text", "content": "Text", **data},
            format="json",
        )

    def workflow_url(self, run_id: UUID | None = None) -> str:
        return reverse(
            "sentry-api-0-organization-notebook-workflow",
            args=[self.organization.slug, run_id or uuid4()],
        )

    def bind_workflow(self, run_id: UUID, previous: UUID | None = None) -> str:
        url = self.workflow_url(run_id)
        opened = self.client.post(
            url,
            {
                "title": "Draft",
                "notebookId": self.notebook.id,
                "projectIds": [self.project.id],
                **({"previousRunId": str(previous)} if previous else {}),
            },
        )
        assert opened.data["notebookId"] == str(self.notebook.id)
        return url

    def test_workflow_destinations(self) -> None:
        url = self.workflow_url()
        body = {"title": "Investigation", "projectIds": [self.project.id]}
        first = self.client.post(url, body)
        assert first.status_code == 200, first.data
        assert self.client.post(url, body).data == first.data
        second_id = uuid4()
        second = self.client.post(self.workflow_url(second_id), body)
        assert second.data["notebookId"] != first.data["notebookId"]
        destination = {**body, "notebookId": second.data["notebookId"]}
        assert self.client.post(self.workflow_url(), destination).status_code == 409
        assert (
            self.client.post(
                self.workflow_url(), {**destination, "previousRunId": str(second_id)}
            ).data
            == second.data
        )
        assert self.client.post(url, destination).status_code == 409

    def test_two_workflows_can_upsert_the_same_key_in_one_notebook(self) -> None:
        first, second = uuid4(), uuid4()
        first_url = self.bind_workflow(first)
        link_writer_run(self.organization, first, 91, None)
        a = {"workflowRunId": str(first), "writerRunId": 91, "key": "summary:latency"}
        b = {**a, "workflowRunId": str(second), "writerRunId": 92}

        first_block = self.write(**a)
        assert first_block.status_code == 201
        assert self.write(**a, revision=2, blockVersion=1, content="Updated").status_code == 200
        self.bind_workflow(second, first)
        link_writer_run(self.organization, second, 92, None)
        second_block = self.write(**b)
        assert first_block.status_code == second_block.status_code == 201
        assert first_block.data["id"] != second_block.data["id"]
        assert self.write(**b).data == second_block.data
        assert self.write(**a, revision=3, blockVersion=2, content="Late").status_code == 409

        detail = reverse(
            "sentry-api-0-organization-notebook-details",
            args=[self.organization.slug, self.notebook.id],
        )
        blocks = self.client.get(detail).data["blocks"]
        assert [
            (block["workflowRunId"], block["producerKey"], block["content"]) for block in blocks
        ] == [(str(first), "summary:latency", "Updated"), (str(second), "summary:latency", "Text")]
        suggestion = {
            "key": "inspect",
            "title": "Inspect latency",
            "rationale": "Verify.",
            "anchor": {"type": "block", "id": "summary:latency"},
        }
        revision = self.client.get(first_url).data["revision"]
        assert (
            self.client.put(
                self.workflow_url(second),
                {
                    "section": "nextSteps",
                    "writerRunId": 92,
                    "revision": revision,
                    "result": {"suggestions": [suggestion]},
                },
                format="json",
            ).status_code
            == 204
        )
        assert self.client.get(detail).data["actionRequests"][0]["anchor"] == {
            "type": "block",
            "id": "summary:latency",
            "blockId": second_block.data["id"],
        }

        key_limit = 128 - len(f":workflow:{first}:")
        assert self.write(**{**b, "key": "a" * key_limit}).status_code == 201
        oversized = self.write(**{**b, "key": "a" * (key_limit + 1)})
        assert oversized.status_code == 400
        assert "key" in oversized.data

    def test_preflight_checks_destination_without_opening_notebook(self) -> None:
        url = self.workflow_url()
        before = Notebook.objects.filter(organization=self.organization).count()
        query = {"preflight": 1, "notebookId": self.notebook.id, "projectId": [self.project.id]}
        assert self.client.get(url, query).data["notebookId"] is None
        other = self.create_project(organization=self.organization)
        assert (
            self.client.get(url, {**query, "projectId": [self.project.id, other.id]}).status_code
            == 400
        )
        assert self.client.get(url, {**query, "notebookId": 999999999}).status_code == 404
        assert self.client.get(url).data["notebookId"] is None
        assert Notebook.objects.filter(organization=self.organization).count() == before

    def test_workflow_embed_replays_and_rejects_stale_writes(self) -> None:
        run_id = uuid4()
        url = self.bind_workflow(run_id)
        link_writer_run(self.organization, run_id, 91, None)
        block_body = {
            "workflowRunId": str(run_id),
            "writerRunId": 91,
            "key": "evidence",
            "revision": 1,
            "kind": "embed",
            "embed": {"name": "issue", "body": {"id": "123", "shortId": "TEST-123"}},
            "embedSource": "issue TEST-123",
        }
        invalid = self.client.post(
            self.url,
            {**block_body, "embed": {"name": "issue", "body": {"id": "123", "shortId": 17}}},
            format="json",
        )
        assert invalid.status_code == 400
        assert invalid.data["embed"] == {
            "field": "embed.body.shortId",
            "reason": "Expected string.",
        }
        block = self.client.post(self.url, block_body)
        assert block.status_code == 201, block.data
        retry = self.client.post(self.url, block_body)
        assert retry.status_code == 200
        assert retry.data == block.data
        summary = {
            "writerRunId": 91,
            "blockId": block.data["id"],
            "version": block.data["version"],
            "finding": "The issue recurred.",
        }
        caption = self.client.patch(url, summary)
        assert caption.data == {"version": 2, "summary": "The issue recurred.\nissue TEST-123"}
        assert self.client.patch(url, summary).data == caption.data
        details = reverse(
            "sentry-api-0-organization-notebook-details",
            args=[self.organization.slug, self.notebook.id],
        )
        saved = self.client.get(details).data["blocks"][0]
        assert saved["embed"] == block_body["embed"]
        assert saved["embedSource"] == block_body["embedSource"]
        assert saved["embedSummary"] == caption.data["summary"]
        changed = {**block_body, "revision": 2, "embedSource": "updated issue reference"}
        stale = self.client.post(self.url, {**changed, "blockVersion": 1})
        assert stale.status_code == 409
        assert stale.data["detail"] == "Read the block before changing its contents."
        edited = self.client.post(self.url, {**changed, "blockVersion": saved["version"]})
        assert edited.status_code == 200
        assert edited.data["embedSummary"] is None
        first, second = NotebookBlockExecution.objects.filter(block_id=saved["id"]).order_by("id")
        assert first.input_snapshot["embedSource"] == block_body["embedSource"]
        assert second.input_snapshot["embedSource"] == changed["embedSource"]
        assert first.result == {"embed": block_body["embed"], "summary": caption.data["summary"]}
        assert second.result == {"embed": block_body["embed"]}
        assert first.seer_run and first.seer_run.seer_run_state_id == 91
        assert list(first.data_projects.values_list("id", flat=True)) == [self.project.id]
        assert self.client.patch(url, summary).status_code == 409
        self.notebook.blocks.filter(pk=saved["id"]).update(deleted_at=timezone.now())
        latest = edited.data["version"]
        assert self.client.patch(url, {**summary, "version": latest}).status_code == 409
        next_write = {**changed, "revision": 3, "blockVersion": latest}
        assert self.client.post(self.url, next_write).status_code == 409

    def test_workflow_delete_only_removes_blocks_created_by_that_run(self) -> None:
        first, current = uuid4(), uuid4()
        human = self.create_notebook_block(notebook=self.notebook, position=0, kind="text")
        self.bind_workflow(first)
        link_writer_run(self.organization, first, 91, None)
        earlier = self.write(workflowRunId=str(first), writerRunId=91, key="earlier").data
        self.bind_workflow(current, first)
        link_writer_run(self.organization, current, 92, None)
        author = {"workflowRunId": str(current), "writerRunId": 92}
        own = self.write(**author, key="current").data
        self.notebook.refresh_from_db()
        for block_id, version, expected in (
            (human.id, human.version, 409),
            (earlier["id"], earlier["version"], 409),
            (own["id"], own["version"], 204),
        ):
            url = reverse(
                "sentry-api-0-organization-notebook-block-details",
                args=[self.organization.slug, self.notebook.id, block_id],
            )
            response = self.client.delete(
                url,
                {**author, "version": version, "notebookVersion": self.notebook.version},
                format="json",
            )
            assert response.status_code == expected
            if expected == 409:
                assert response.data["code"] == "foreign_block"
        assert set(
            self.notebook.blocks.filter(deleted_at__isnull=True).values_list("id", flat=True)
        ) == {human.id, int(earlier["id"])}

    def test_replacing_writer_fences_all_block_mutations(self) -> None:
        run_id = uuid4()
        url = self.bind_workflow(run_id)
        author = {"workflowRunId": str(run_id), "writerRunId": 91}
        assert self.write(**author).status_code == 409
        link_writer_run(self.organization, run_id, 91, None)
        saved = self.client.post(
            self.url,
            {
                **author,
                "key": "original",
                "kind": "embed",
                "revision": 1,
                "embed": {"name": "issue", "body": {"id": "123", "shortId": "TEST-123"}},
                "embedSource": "TEST-123",
            },
        )
        assert saved.status_code == 201
        link_writer_run(self.organization, run_id, 92, None)
        assert (
            self.client.put(
                url,
                {
                    "section": "nextSteps",
                    "revision": self.client.get(url).data["revision"],
                    "writerRunId": 91,
                    "result": {"suggestions": []},
                },
                format="json",
            ).status_code
            == 409
        )
        assert self.write(**author, key="late").status_code == 409
        assert (
            self.client.patch(
                url,
                {"writerRunId": 91, "blockId": saved.data["id"], "version": 1, "finding": "Late."},
            ).status_code
            == 409
        )
        assert self.notebook.blocks.get(pk=saved.data["id"]).embed_summary is None
        self.notebook.refresh_from_db()
        detail = reverse(
            "sentry-api-0-organization-notebook-block-details",
            args=[self.organization.slug, self.notebook.id, saved.data["id"]],
        )
        removal = {
            **author,
            "version": saved.data["version"],
            "notebookVersion": self.notebook.version,
        }
        assert self.client.delete(detail, removal, format="json").status_code == 409
        assert (
            self.client.delete(detail, {**removal, "writerRunId": 92}, format="json").status_code
            == 204
        )
        posted = self.write(**{**author, "writerRunId": 92}, key="new")
        assert posted.status_code == 201
        assert self.notebook.blocks.get(pk=posted.data["id"]).producing_seer_run_id == 92

    def test_harness_writer_mutations_and_execution_attribution(self) -> None:
        run = self.create_workflow_run(self.organization, self.user)
        node = self.create_workflow_node_run(run, "notebook/write", {}, status="running")
        node.update(checkpoint={**node.checkpoint, "conversation_id": "conv_one"})
        url = self.bind_workflow(run.uuid)
        author = {"workflowRunId": str(run.uuid), "writerConversationId": "conv_one"}
        writer_uuid = link_writer_run(
            self.organization,
            run.uuid,
            conversation_id="conv_one",
            node_run_id=node.uuid,
            attempt=1,
        )

        body = {
            **author,
            "key": "evidence",
            "revision": 1,
            "kind": "embed",
            "embed": {"name": "issue", "body": {"id": "123", "shortId": "TEST-123"}},
            "embedSource": "issue TEST-123",
        }
        saved = self.client.post(self.url, body)
        assert saved.status_code == 201, saved.data
        block = self.notebook.blocks.get(pk=saved.data["id"])
        original_execution = block.executions.get()
        assert block.producing_seer_run_id is None
        assert block.producing_writer_run is not None
        assert block.producing_writer_run.uuid == writer_uuid
        assert original_execution.seer_run_id == block.producing_writer_run_id
        assert original_execution.status == NotebookBlockExecutionStatus.COMPLETED
        assert original_execution.result == {"embed": body["embed"]}

        summary = {
            "writerConversationId": "conv_one",
            "blockId": saved.data["id"],
            "version": saved.data["version"],
            "finding": "The issue recurred.",
        }
        assert self.client.patch(url, summary).status_code == 200
        node.update(checkpoint={**node.checkpoint, "status": "succeeded"})
        finalizer = {
            "writerConversationId": "conv_one",
            "revision": self.client.get(url).data["revision"],
            "section": "nextSteps",
            "result": {"suggestions": []},
        }
        for _ in range(2):
            assert self.client.put(url, finalizer, format="json").status_code == 204

        node.update(
            checkpoint={
                **node.checkpoint,
                "conversation_id": "conv_two",
                "attempt": 2,
                "status": "running",
            }
        )
        self.notebook.refresh_from_db()
        block.refresh_from_db()
        detail = reverse(
            "sentry-api-0-organization-notebook-block-details",
            args=[self.organization.slug, self.notebook.id, saved.data["id"]],
        )
        removal = {**author, "version": block.version, "notebookVersion": self.notebook.version}
        assert self.write(**author, key="late").status_code == 409
        assert self.client.patch(url, summary).status_code == 409
        assert self.client.put(url, finalizer, format="json").status_code == 409
        assert self.client.delete(detail, removal, format="json").status_code == 409

        retry_uuid = link_writer_run(
            self.organization,
            run.uuid,
            conversation_id="conv_two",
            node_run_id=node.uuid,
            attempt=2,
        )
        revision = {
            **body,
            "writerConversationId": "conv_two",
            "revision": 2,
            "blockVersion": block.version,
            "embedSource": "updated issue reference",
        }
        updated = self.client.post(self.url, revision)
        assert updated.status_code == 200, updated.data
        block.refresh_from_db()
        assert block.producing_writer_run is not None
        assert block.producing_writer_run.uuid == retry_uuid
        assert (
            block.executions.get(block_version=block.version).seer_run_id
            == block.producing_writer_run_id
        )
        original_execution.refresh_from_db()
        assert original_execution.seer_run is not None
        assert original_execution.seer_run.uuid == writer_uuid
        self.notebook.refresh_from_db()
        assert (
            self.client.delete(
                detail,
                {
                    **removal,
                    "writerConversationId": "conv_two",
                    "version": block.version,
                    "notebookVersion": self.notebook.version,
                },
                format="json",
            ).status_code
            == 204
        )

    def test_writer_retry_can_switch_runtimes_in_both_directions(self) -> None:
        run = self.create_workflow_run(self.organization, self.user)
        node = self.create_workflow_node_run(run, "notebook/write", {}, status="running")
        node.update(checkpoint={**node.checkpoint, "explorer_run_id": 91})
        self.bind_workflow(run.uuid)
        link_writer_run(self.organization, run.uuid, 91, None)
        author = {"workflowRunId": str(run.uuid)}
        assert self.write(**author, writerRunId=91).status_code == 201

        node.update(
            checkpoint={
                **node.checkpoint,
                "explorer_run_id": None,
                "conversation_id": "conv_writer",
                "attempt": 2,
            }
        )
        assert self.write(**author, writerRunId=91, key="stale_explorer").status_code == 409
        link_writer_run(
            self.organization,
            run.uuid,
            conversation_id="conv_writer",
            node_run_id=node.uuid,
            attempt=2,
        )
        assert (
            self.write(**author, writerConversationId="conv_writer", key="harness").status_code
            == 201
        )
        assert (
            self.write(
                **author, writerConversationId="conv_writer", writerRunId=91, key="ambiguous"
            ).status_code
            == 400
        )

        node.update(
            checkpoint={
                **node.checkpoint,
                "explorer_run_id": 7,
                "conversation_id": None,
                "attempt": 3,
            }
        )
        assert (
            self.write(
                **author, writerConversationId="conv_writer", key="stale_harness"
            ).status_code
            == 409
        )
        link_writer_run(self.organization, run.uuid, 7, None)
        assert self.write(**author, writerRunId=7, key="new_explorer").status_code == 201
        assert self.write(**author, writerRunId=91, key="old_explorer").status_code == 409

    def test_workflow_finalizers_share_a_revision_and_save_once(self) -> None:
        run_id = uuid4()
        url = self.workflow_url(run_id)
        opened = self.client.post(url, {"title": "Draft"})
        assert opened.status_code == 200
        link_writer_run(self.organization, run_id, 91, None)
        notebook = Notebook.objects.get(id=opened.data["notebookId"])
        self.create_notebook_block(notebook=notebook, content="Issue recurred")
        revision = self.client.get(url).data["revision"]

        def deliver(section: str, result: dict[str, Any]) -> None:
            body = {"writerRunId": 91, "revision": revision, "section": section, "result": result}
            response = self.client.put(url, body)
            assert response.status_code == 204, response.data

        steps = {
            "suggestions": [{"key": "inspect", "title": "Inspect issue", "rationale": "Verify."}]
        }
        deliver("nextSteps", steps)
        deliver(
            "metadata",
            {"title": "Recurrence", "summary": "One issue", "description": "It recurred."},
        )
        notebook.refresh_from_db()
        assert notebook.title == "Recurrence"
        assert notebook.action_requests.get().key == "inspect"
        version = notebook.version
        deliver("nextSteps", steps)
        notebook.refresh_from_db()
        assert notebook.version == version

    def test_takeover_supersedes_only_the_previous_workflows_suggestions(self) -> None:
        first, second = uuid4(), uuid4()
        first_url = self.bind_workflow(first)
        link_writer_run(self.organization, first, 91, None)
        self.create_notebook_block(notebook=self.notebook, content="Evidence")
        self.create_notebook_action_request(self.notebook, key="inspect")
        revision = self.client.get(first_url).data["revision"]
        steps = {
            "writerRunId": 91,
            "section": "nextSteps",
            "revision": revision,
            "result": {
                "suggestions": [{"key": "inspect", "title": "Inspect", "rationale": "Verify."}]
            },
        }
        assert self.client.put(first_url, steps, format="json").status_code == 204
        second_url = self.bind_workflow(second, first)
        link_writer_run(self.organization, second, 92, None)
        assert self.client.put(first_url, steps, format="json").status_code == 409
        steps["writerRunId"] = 92
        assert self.client.put(second_url, steps, format="json").status_code == 204
        assert self.notebook.action_requests.filter(key="inspect", state="suggested").count() == 2
        self.create_notebook_block(notebook=self.notebook, position=1, content="New evidence")
        latest = self.client.get(first_url).data["revision"]
        assert (
            self.client.put(
                second_url,
                {**steps, "revision": latest, "result": {"suggestions": []}},
                format="json",
            ).status_code
            == 204
        )
        assert self.notebook.action_requests.get(workflow_run__run_id=first).state == "superseded"
        assert self.notebook.action_requests.get(workflow_run__run_id=second).state == "superseded"
        assert self.notebook.action_requests.get(workflow_run__isnull=True).state == "suggested"

    def test_finalizer_validates_nested_items_before_delivery(self) -> None:
        url = self.bind_workflow(uuid4())
        revision = self.client.get(url).data["revision"]
        with patch(
            "sentry.notebooks.endpoints.organization_notebook_workflow.deliver_finalizer"
        ) as deliver:
            metadata = self.client.put(
                url,
                {
                    "writerRunId": 91,
                    "revision": revision,
                    "section": "metadata",
                    "result": {"title": "Report"},
                },
                format="json",
            )
            assert metadata.status_code == 400
            assert set(metadata.data["result"]) == {"summary", "description"}
            valid = {"key": "inspect", "title": "Inspect", "rationale": "Verify."}
            steps = self.client.put(
                url,
                {
                    "revision": revision,
                    "writerRunId": 91,
                    "section": "nextSteps",
                    "result": {"suggestions": [valid, {**valid, "key": "Bad Key"}]},
                },
                format="json",
            )
            assert steps.status_code == 400
            errors = steps.json()["result"]["suggestions"]
            assert errors[0] == {}
            assert "key" in errors[1]
            deliver.assert_not_called()

    def test_manual_title_survives_metadata_delivery(self) -> None:
        run_id = uuid4()
        url = self.workflow_url(run_id)
        opened = self.client.post(url, {"title": "Draft", "projectIds": [self.project.id]})
        assert opened.status_code == 200
        link_writer_run(self.organization, run_id, 91, None)
        self.notebook = Notebook.objects.get(pk=opened.data["notebookId"])
        self.create_notebook_block(notebook=self.notebook, content="Evidence")
        revision = self.client.get(url).data["revision"]
        detail = reverse(
            "sentry-api-0-organization-notebook-details",
            args=[self.organization.slug, self.notebook.id],
        )
        renamed = self.client.put(
            detail,
            {"title": "Maintainer title", "notebookVersion": self.notebook.version},
            format="json",
        )
        assert renamed.status_code == 200
        metadata = {"title": "Generated title", "summary": "New summary", "description": "Details"}
        assert (
            self.client.put(
                url,
                {
                    "writerRunId": 91,
                    "section": "metadata",
                    "revision": revision,
                    "result": metadata,
                },
                format="json",
            ).status_code
            == 204
        )
        next_run = uuid4()
        later_url = self.bind_workflow(next_run, run_id)
        link_writer_run(self.organization, next_run, 92, None)
        assert (
            self.client.put(
                url,
                {
                    "writerRunId": 91,
                    "section": "metadata",
                    "revision": revision,
                    "result": metadata,
                },
                format="json",
            ).status_code
            == 409
        )
        metadata["summary"] = "Second run summary"
        assert (
            self.client.put(
                later_url,
                {
                    "writerRunId": 92,
                    "section": "metadata",
                    "revision": revision,
                    "result": metadata,
                },
                format="json",
            ).status_code
            == 204
        )
        self.notebook.refresh_from_db()
        assert (self.notebook.title, self.notebook.summary, self.notebook.summary_description) == (
            "Maintainer title",
            "Second run summary",
            "Details",
        )

    def test_creates_then_updates_by_key(self) -> None:
        user_block = self.create_notebook_block(notebook=self.notebook, position=0, kind="text")

        created = self.write(title="Summary", content="First draft")

        assert created.status_code == 201, created.data
        assert created.data["producerKey"] == "summary"
        assert created.data["producerRevision"] == 1
        assert created.data["position"] == user_block.position + 1
        assert created.data["outputStatus"] == "available"
        assert created.data["output"]["markdown"] == "First draft"
        assert created.data["createdBy"] is None
        execution = NotebookBlockExecution.objects.get(block_id=created.data["id"])
        assert execution.status == NotebookBlockExecutionStatus.COMPLETED

        updated = self.write(content="Second draft")

        assert updated.status_code == 200, updated.data
        assert updated.data["id"] == created.data["id"]
        assert updated.data["content"] == "Second draft"
        assert updated.data["title"] == "Summary"
        assert updated.data["position"] == created.data["position"]
        assert NotebookBlockExecution.objects.filter(block_id=created.data["id"]).count() == 1
        self.notebook.refresh_from_db()
        assert self.notebook.version == 3

    def test_stores_the_key_under_the_producer(self) -> None:
        response = self.write()

        assert response.status_code == 201, response.data
        assert response.data["producerKey"] == "summary"
        block = NotebookBlock.objects.get(id=response.data["id"])
        assert block.producer_key == "example:summary"

    def test_key_must_fit_with_the_producer_prefix(self) -> None:
        response = self.write(key="k" * 128)

        assert response.status_code == 400
        assert set(response.data) == {"key"}
        assert not NotebookBlock.objects.filter(notebook=self.notebook).exists()

    def test_agent_token_writes_by_key(self) -> None:
        token, _ = agent_token.encode_agent_token(
            user_id=self.user.id,
            organization_id=self.organization.id,
            scopes=["org:read"],
            session_id="notebook-producer",
        )
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")

        response = self.write()

        assert response.status_code == 201, response.data
        assert response.data["producerKey"] == "summary"

    def test_revision_can_rise_by_at_most_the_step(self) -> None:
        assert self.write(revision=MAX_REVISION_STEP).status_code == 201

        too_far = self.write(revision=2 * MAX_REVISION_STEP + 1)
        assert too_far.status_code == 400, too_far.data
        assert set(too_far.data) == {"revision"}

        within = self.write(revision=2 * MAX_REVISION_STEP)
        assert within.status_code == 200, within.data
        assert within.data["producerRevision"] == 2 * MAX_REVISION_STEP

    def test_a_new_key_cannot_jump_past_the_step(self) -> None:
        response = self.write(revision=MAX_REVISION_STEP + 1)

        assert response.status_code == 400, response.data
        assert set(response.data) == {"revision"}
        assert not NotebookBlock.objects.filter(notebook=self.notebook).exists()

    def test_one_write_cannot_fence_a_key(self) -> None:
        created = self.write()
        NotebookBlock.objects.filter(id=created.data["id"]).update(deleted_at=timezone.now())

        fenced = self.write(revision=BoundedPositiveIntegerField.MAX_VALUE)

        assert fenced.status_code == 400, fenced.data
        assert self.write(revision=2).status_code == 201
        assert NotebookBlock.objects.get(id=created.data["id"]).producer_revision == 1

    def test_user_session_cannot_write_by_key(self) -> None:
        self.client.credentials()
        self.login_as(self.user)

        response = self.write()

        assert response.status_code == 403, response.data
        assert not NotebookBlock.objects.filter(notebook=self.notebook).exists()

    def test_records_the_notebook_projects_on_the_execution(self) -> None:
        response = self.write()

        assert response.status_code == 201, response.data
        execution = NotebookBlockExecution.objects.get(block_id=response.data["id"])
        assert list(execution.data_project_links.values_list("project_id", flat=True)) == [
            self.project.id
        ]

    def test_writes_to_a_notebook_without_projects(self) -> None:
        NotebookProject.objects.filter(notebook=self.notebook).delete()

        response = self.write()

        assert response.status_code == 201, response.data
        execution = NotebookBlockExecution.objects.get(block_id=response.data["id"])
        assert not execution.data_project_links.exists()

    def test_rejects_oversized_content_on_the_content_field(self) -> None:
        response = self.write(content="a" * (MAX_MARKDOWN_CHARS + 1))

        assert response.status_code == 400
        assert set(response.data) == {"content"}
        assert not NotebookBlock.objects.filter(notebook=self.notebook).exists()

    def ordered_block_ids(self) -> list[str]:
        return [
            str(block_id)
            for block_id in NotebookBlock.objects.filter(
                notebook=self.notebook, deleted_at__isnull=True
            )
            .order_by("position", "id")
            .values_list("id", flat=True)
        ]

    def test_inserts_at_a_position(self) -> None:
        first = self.create_notebook_block(notebook=self.notebook, position=0, kind="text")
        second = self.create_notebook_block(notebook=self.notebook, position=1, kind="text")

        response = self.write(position=1)

        assert response.status_code == 201, response.data
        assert response.data["position"] == 1
        assert self.ordered_block_ids() == [str(first.id), response.data["id"], str(second.id)]
        second.refresh_from_db()
        assert second.position == 2

    def test_clamps_a_large_position_and_later_appends_still_work(self) -> None:
        user_block = self.create_notebook_block(notebook=self.notebook, position=0, kind="text")

        response = self.write(position=BoundedPositiveIntegerField.MAX_VALUE)

        assert response.status_code == 201, response.data
        assert response.data["position"] == 1
        appended = self.write(key="details")
        assert appended.status_code == 201, appended.data
        assert appended.data["position"] == 2
        assert self.ordered_block_ids() == [
            str(user_block.id),
            response.data["id"],
            appended.data["id"],
        ]

    def test_moves_an_existing_block_to_a_position(self) -> None:
        user_block = self.create_notebook_block(notebook=self.notebook, position=0, kind="text")
        created = self.write()
        assert created.data["position"] == 1

        moved = self.write(revision=2, position=0)

        assert moved.status_code == 200, moved.data
        assert moved.data["position"] == 0
        assert self.ordered_block_ids() == [created.data["id"], str(user_block.id)]

    def test_overwrites_a_user_edit(self) -> None:
        created = self.write(content="Generated")
        block = NotebookBlock.objects.get(id=created.data["id"])
        self.notebook.refresh_from_db()
        edited = self.client.put(
            reverse(
                "sentry-api-0-organization-notebook-block-details",
                kwargs={
                    "organization_id_or_slug": self.organization.slug,
                    "notebook_id": self.notebook.id,
                    "block_id": block.id,
                },
            ),
            data={
                "notebookVersion": self.notebook.version,
                "version": block.version,
                "content": "Edited by a person",
            },
            format="json",
        )
        assert edited.status_code == 200, edited.data

        rewritten = self.write(content="Generated again")

        assert rewritten.status_code == 200, rewritten.data
        assert rewritten.data["content"] == "Generated again"

    def test_brings_back_a_deleted_block(self) -> None:
        created = self.write(content="Generated")
        block = NotebookBlock.objects.get(id=created.data["id"])
        self.notebook.refresh_from_db()
        deleted = self.client.delete(
            reverse(
                "sentry-api-0-organization-notebook-block-details",
                kwargs={
                    "organization_id_or_slug": self.organization.slug,
                    "notebook_id": self.notebook.id,
                    "block_id": block.id,
                },
            ),
            data={"notebookVersion": self.notebook.version, "version": block.version},
            format="json",
        )
        assert deleted.status_code == 204

        restored = self.write(content="Generated again")

        assert restored.status_code == 201, restored.data
        assert restored.data["id"] == created.data["id"]
        block.refresh_from_db()
        assert block.deleted_at is None
        assert block.content == "Generated again"

    def test_a_newer_revision_conflicts(self) -> None:
        assert self.write(revision=2, content="Newer").status_code == 201

        response = self.write(revision=1, content="Older")

        assert response.status_code == 409, response.data
        assert NotebookBlock.objects.get(notebook=self.notebook).content == "Newer"

    def test_a_new_revision_updates_the_block(self) -> None:
        created = self.write(content="First")

        revised = self.write(revision=2, content="Second")

        assert revised.status_code == 200, revised.data
        assert revised.data["id"] == created.data["id"]
        assert revised.data["producerRevision"] == 2

    def test_archived_notebook_is_read_only(self) -> None:
        self.notebook.update(status=NotebookStatus.ARCHIVED)

        response = self.write(content="Late")

        assert response.status_code == 400
        assert response.data == {"detail": "Archived investigations are read-only."}
        assert not NotebookBlock.objects.filter(notebook=self.notebook).exists()

    def test_needs_one_way_to_write(self) -> None:
        for data in (
            {"kind": "text"},
            {"kind": "text", "key": "summary"},
            {"kind": "text", "revision": 1},
            {"kind": "text", "notebookVersion": 1, "key": "summary", "revision": 1},
            {"kind": "text", "notebookVersion": 1, "position": 0},
            {"kind": "query", "key": "summary", "revision": 1, "content": "Text"},
            {"kind": "text", "key": "summary", "revision": 1},
            {"kind": "text", "key": "summary", "revision": 1, "content": ""},
        ):
            response = self.client.post(self.url, data=data, format="json")

            assert response.status_code == 400, data
        assert not NotebookBlock.objects.filter(notebook=self.notebook).exists()

    def test_user_blocks_have_no_producer_fields(self) -> None:
        response = self.client.post(
            self.url, data={"notebookVersion": 1, "kind": "text"}, format="json"
        )

        assert response.status_code == 201, response.data
        assert response.data["producerKey"] is None
        assert response.data["producerRevision"] is None

    def test_refuses_notebooks_without_a_producer_source(self) -> None:
        manual = self.create_notebook(organization=self.organization, title="Manual")
        engine = self.create_notebook(
            organization=self.organization,
            title="Engine",
            source_type="metric_open_period",
            source_key="metric_open_period:1:1",
            source={"type": "metric_open_period", "ref": {}},
            source_revision=1,
        )
        for notebook in (manual, engine):
            self.create_notebook_project(notebook, self.project)
            response = self.client.post(
                self.blocks_url(notebook),
                data={"key": "summary", "revision": 1, "kind": "text", "content": "Text"},
                format="json",
            )

            assert response.status_code == 400, response.data
            assert response.data["detail"][0].code == "not_producer_notebook"
            assert not NotebookBlock.objects.filter(notebook=notebook).exists()


class ConcurrentNotebookWorkflowWriterTest(TransactionTestCase):
    def test_writer_request_observes_a_concurrent_checkpoint_replacement(self) -> None:
        organization = self.create_organization()
        user = self.create_user()
        notebook = self.create_notebook(organization=organization, created_by=user)
        run = self.create_workflow_run(organization, user)
        node = self.create_workflow_node_run(run, "notebook/write", {}, status="running")
        node.update(checkpoint={**node.checkpoint, "conversation_id": "conv_original"})
        self.create_notebook_workflow_run(notebook, run)
        link_writer_run(
            organization,
            run.uuid,
            conversation_id="conv_original",
            node_run_id=node.uuid,
            attempt=1,
        )

        checkpoint_updated = Event()
        writer_check_started = Event()
        using = router.db_for_write(WorkflowRun)

        def replace_attempt() -> None:
            close_old_connections()
            try:
                with transaction.atomic(using=using):
                    update_checkpoint(
                        run,
                        {
                            "version": run.version,
                            "run": {},
                            "nodes": [
                                {**node.checkpoint, "attempt": 2, "conversation_id": "conv_new"}
                            ],
                        },
                    )
                    checkpoint_updated.set()
                    assert writer_check_started.wait(timeout=10)
            finally:
                close_old_connections()

        def observe_checkpoint_read(
            execute: Callable[[str, Any, bool, dict[str, Any]], Any],
            sql: str,
            params: Any,
            many: bool,
            context: dict[str, Any],
        ) -> Any:
            if "investigations_workflowrun" in sql and "FOR UPDATE" in sql:
                writer_check_started.set()
            return execute(sql, params, many, context)

        with ContextPropagatingThreadPoolExecutor(max_workers=1) as executor:
            replacement = executor.submit(replace_attempt)
            try:
                assert checkpoint_updated.wait(timeout=10)
                with connections[using].execute_wrapper(observe_checkpoint_read):
                    with pytest.raises(NotebookWriterConflict):
                        write_workflow_block(
                            notebook,
                            workflow_run_id=run.uuid,
                            writer_run_id="conv_original",
                            key="late",
                            revision=1,
                            kind="text",
                            content="Outdated",
                            user_id=user.id,
                        )
            finally:
                writer_check_started.set()
            replacement.result(timeout=15)
        assert not notebook.blocks.exists()
