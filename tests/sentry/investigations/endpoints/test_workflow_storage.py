from typing import Any
from unittest.mock import MagicMock, patch
from uuid import UUID, uuid4

from django.db import router, transaction
from django.test import override_settings
from django.urls import reverse
from rest_framework.response import Response

from sentry.investigations.models import WorkflowNodeRun, WorkflowRun, WorkflowRunEvent
from sentry.investigations.services.workflow_report import notebook_report
from sentry.investigations.services.workflow_runtime import workflow_launch_request_id
from sentry.investigations.tasks import handle_workflow_run_events
from sentry.models.project import Project
from sentry.notebooks.models import Notebook, NotebookSourceType, NotebookWorkflowRun
from sentry.notebooks.services.notebooks import default_notebook_title
from sentry.notifications.models.inboxitem import InboxItem
from sentry.notifications.models.inboxitemevent import InboxActorType, InboxItemEvent
from sentry.seer.models.workflow import (
    SeerWorkflowExecutionStatus,
    SeerWorkflowRun,
    SeerWorkflowRunExecution,
    SeerWorkflowRunStatus,
    SeerWorkflowStrategy,
)
from sentry.service_accounts.services.service_account import service_account_service
from sentry.testutils.cases import APITestCase
from sentry.testutils.factories import Factories
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.outbox import outbox_runner
from sentry.viewer_context import Actor, ActorType, ViewerContext, encode_viewer_context
from sentry.workflow_engine.models import Detector
from sentry.workflow_engine.types import DetectorType


@override_settings(SEER_API_SHARED_SECRET="signed-system-workflow-integration-test")
@with_feature("organizations:investigations")
class WorkflowStorageTest(APITestCase):
    endpoint = "sentry-api-0-workflow-storage"

    def setUp(self) -> None:
        super().setUp()
        self.run_id = str(UUID("e225e501-619a-8f73-952b-fd7ad14beadb"))
        self.node = str(UUID("be92e441-ac8e-828e-b725-e94ba689ffff"))
        self.system = {
            "HTTP_X_VIEWER_CONTEXT": encode_viewer_context(
                ViewerContext(
                    actor=Actor(type=ActorType.SYSTEM), organization_id=self.organization.id
                )
            )
        }
        self.url = reverse(self.endpoint, args=[self.organization.slug, self.run_id])
        self.checkpoint = {
            "id": self.run_id,
            "request_id": str(uuid4()),
            "workflow_id": str(uuid4()),
            "input": {},
            "organization_id": self.organization.id,
            "execution_identity": {
                "actor_type": "user",
                "actor_id": self.user.id,
                "organization_id": self.organization.id,
            },
            "max_attempts": 1,
            "status": "running",
        }
        self.leaf: dict[str, Any] = {
            "id": self.node,
            "workflow_run_id": self.run_id,
            "node_id": "scan",
            "organization_id": self.organization.id,
            "status": "running",
            "state": {"output_schema": "BroadScanArtifact"},
            "attempt": 1,
            "explorer_run_id": 100,
            "next_check_at": None,
            "item_index": None,
        }
        self.payload: dict[str, Any] = {
            "run": self.checkpoint,
            "nodes": [self.leaf],
            "definition": {
                "name": "Example",
                "nodes": {"scan": {}},
                "output": "$scan",
                "notebook": True,
            },
            "destination": {"projectIds": []},
        }

    def finish_run(self, status: str = "succeeded") -> None:
        update = {
            "version": 1,
            "run": {"status": status},
            "nodes": [{**self.leaf, "status": status}],
        }
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.put(self.url, update, format="json", **self.system)
        assert response.status_code == 204, response.data

    def start_scheduled_investigation(self) -> tuple[SeerWorkflowRun, SeerWorkflowRunExecution]:
        """Start a scheduled investigation whose output is this run's notebook."""
        response = self.client.post(self.url, self.payload, format="json", **self.system)
        assert response.status_code == 200, response.data
        config = Factories.create_seer_workflow_config(
            self.organization, strategy=SeerWorkflowStrategy.SCHEDULED_INVESTIGATION
        )
        automation_run = Factories.create_seer_workflow_run(
            self.organization, workflow_config=config, status=SeerWorkflowRunStatus.RUNNING
        )
        execution = Factories.create_seer_workflow_run_execution(
            automation_run, status=SeerWorkflowExecutionStatus.RUNNING
        )
        Factories.create_seer_workflow_output_link(
            execution,
            notebook_id=WorkflowRun.objects.get(uuid=self.run_id).checkpoint["notebook_id"],
        )
        return automation_run, execution

    def test_manual_seed_with_metric_references_opens_its_own_notebook(self) -> None:
        self.payload["definition"]["name"] = "breached_metrics"
        self.checkpoint["input"] = {
            "type": "manual",
            "prompt": "Compare these incidents",
            "seed": {"metricIssueId": "7", "openPeriodId": "3"},
        }
        response = self.client.post(self.url, self.payload, format="json", **self.system)
        assert response.status_code == 200, response.data
        assert (
            NotebookWorkflowRun.objects.get(run_id=self.run_id).notebook.source_type
            != NotebookSourceType.METRIC_OPEN_PERIOD
        )

    def test_detector_highlight_is_saved_before_the_writer_starts(self) -> None:
        self.assert_detector_highlight_saved()

    def test_highlight_is_attached_to_the_draft_for_the_same_occurrence(self) -> None:
        occurrence_id = UUID(self.payload["run"]["request_id"]).hex
        source = {"ref": {"occurrenceId": occurrence_id}}
        draft = self.create_notebook(
            organization=self.organization,
            source_type=NotebookSourceType.DETECTOR,
            source_key=occurrence_id,
            source_revision=1,
            source=source,
        )
        self.payload["destination"]["notebookId"] = str(draft.id)
        self.assert_detector_highlight_saved()
        draft.refresh_from_db()
        assert draft.source["ref"] == source["ref"]
        assert "highlightQuery" in draft.source

    def assert_detector_highlight_saved(self) -> None:
        self.payload["definition"]["name"] = "anomaly_verification_then_full"
        self.payload["destination"]["projectIds"] = [self.project.id]
        self.checkpoint["input"] = {
            "type": "anomaly",
            "detector_id": self.create_anomaly_detector().id,
            "project_ids": [self.project.id],
            "environment": "",
            "query_windows": {
                "baseline": {"start": "2026-01-01T09:01:00Z", "end": "2026-01-01T10:01:00Z"},
                "incident": {"start": "2026-01-01T10:01:00Z", "end": "2026-01-01T10:06:00Z"},
            },
            "evidence": {
                "signal": "endpoints",
                "metric": "failure_rate",
                "change_type": "spike",
            },
            "firing_series": {
                "dataset": "spans",
                "aggregate": "failure_rate()",
                "query": "is_transaction:true",
                "group_by": "transaction",
                "dimension_value": "GET /orders/*",
            },
        }
        for _ in range(2):
            response = self.client.post(self.url, self.payload, format="json", **self.system)
            assert response.status_code == 200, response.data
        notebook = NotebookWorkflowRun.objects.get(run_id=self.run_id).notebook
        query = notebook.source["highlightQuery"]
        assert query["projectId"] == str(self.project.id)
        assert (query["start"], query["end"]) == ("2026-01-01T09:01:00Z", "2026-01-01T10:06:00Z")
        assert query["snubaQuery"]["query"] == (
            r'is_transaction:true AND transaction:"GET /orders/\*" AND (!has:environment OR environment:"")'
        )

    def test_successful_run_completes_automation_execution(self) -> None:
        automation_run, execution = self.start_scheduled_investigation()

        with self.tasks():
            self.finish_run()

        execution.refresh_from_db()
        automation_run.refresh_from_db()
        assert execution.status == SeerWorkflowExecutionStatus.COMPLETE
        assert execution.extras == {}
        assert automation_run.status == SeerWorkflowRunStatus.COMPLETE

    def test_failed_run_fails_automation_execution(self) -> None:
        automation_run, execution = self.start_scheduled_investigation()

        with self.tasks():
            self.finish_run("failed")

        execution.refresh_from_db()
        automation_run.refresh_from_db()
        assert execution.status == SeerWorkflowExecutionStatus.FAILED
        assert execution.extras["error"]["code"] == "investigation_failed"
        assert automation_run.status == SeerWorkflowRunStatus.FAILED

    def test_cancelled_run_fails_automation_execution(self) -> None:
        _, execution = self.start_scheduled_investigation()

        with self.tasks():
            self.finish_run("cancelled")

        execution.refresh_from_db()
        assert execution.status == SeerWorkflowExecutionStatus.FAILED
        assert execution.extras["error"]["code"] == "investigation_cancelled"

    def test_automation_execution_waits_for_every_linked_run(self) -> None:
        _, execution = self.start_scheduled_investigation()
        other_run_id = str(uuid4())
        other_url = reverse(self.endpoint, args=[self.organization.slug, other_run_id])
        other = {
            **self.payload,
            "run": {**self.checkpoint, "id": other_run_id, "request_id": str(uuid4())},
            "nodes": [{**self.leaf, "id": str(uuid4()), "workflow_run_id": other_run_id}],
        }
        response = self.client.post(other_url, other, format="json", **self.system)
        assert response.status_code == 200, response.data
        Factories.create_seer_workflow_output_link(
            execution,
            notebook_id=WorkflowRun.objects.get(uuid=other_run_id).checkpoint["notebook_id"],
        )

        with self.tasks():
            self.finish_run()

        execution.refresh_from_db()
        assert execution.status == SeerWorkflowExecutionStatus.RUNNING

    @patch("sentry.seer_workflow_outputs.tasks.finish_investigation_executions.delay")
    @patch("sentry.seer.entrypoints.operator.process_investigation_updates.delay")
    def test_investigation_updates_on_finished_run(
        self, update_entrypoints: MagicMock, finish_executions: MagicMock
    ) -> None:
        response = self.client.post(self.url, self.payload, format="json", **self.system)
        assert response.status_code == 200, response.data
        notebook_id = WorkflowRun.objects.get(uuid=self.run_id).checkpoint["notebook_id"]

        self.finish_run()

        finish_executions.assert_called_once_with(investigation_id=notebook_id)
        # Only called for non-manual breached metric runs
        update_entrypoints.assert_not_called()

    @patch("sentry.seer_workflow_outputs.tasks.finish_investigation_executions.delay")
    @patch("sentry.seer.entrypoints.operator.process_investigation_updates.delay")
    def test_investigation_updates_on_manual_breached_metric_run(
        self, update_entrypoints: MagicMock, finish_executions: MagicMock
    ) -> None:
        self.payload["definition"]["name"] = "breached_metrics"
        self.checkpoint["input"] = {"type": "manual", "prompt": "Compare these incidents"}
        response = self.client.post(self.url, self.payload, format="json", **self.system)
        assert response.status_code == 200, response.data
        notebook_id = WorkflowRun.objects.get(uuid=self.run_id).checkpoint["notebook_id"]

        self.finish_run()

        finish_executions.assert_called_once_with(investigation_id=notebook_id)
        # Only called for non-manual breached metric runs
        update_entrypoints.assert_not_called()

    @patch("sentry.seer_workflow_outputs.tasks.finish_investigation_executions.delay")
    @patch("sentry.seer.entrypoints.operator.process_investigation_updates.delay")
    def test_investigation_updates_on_archive_notebook(
        self, update_entrypoints: MagicMock, finish_executions: MagicMock
    ) -> None:
        response = self.client.post(self.url, self.payload, format="json", **self.system)
        assert response.status_code == 200, response.data
        notebook = Notebook.objects.get(
            pk=WorkflowRun.objects.get(uuid=self.run_id).checkpoint["notebook_id"]
        )
        self.login_as(self.user)

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.delete(
                f"/api/0/organizations/{self.organization.slug}/notebooks/{notebook.id}/",
                {"notebookVersion": notebook.version},
                format="json",
            )
        assert response.status_code == 204, response.data

        finish_executions.assert_called_once_with(investigation_id=notebook.id)
        # Only called for non-manual breached metric runs
        update_entrypoints.assert_not_called()

    def test_monitor_launch_can_name_its_preallocated_draft(self) -> None:
        notebook = self.create_notebook(
            organization=self.organization,
            source_type=NotebookSourceType.METRIC_OPEN_PERIOD,
            source_key="v2:metric:example",
            source_revision=1,
            title=default_notebook_title(NotebookSourceType.METRIC_OPEN_PERIOD),
        )
        self.checkpoint["request_id"] = str(workflow_launch_request_id(notebook.id))
        self.payload["destination"] = {"projectIds": [], "notebookId": str(notebook.id)}
        response = self.client.post(self.url, self.payload, format="json", **self.system)
        assert response.status_code == 200, response.data
        assert not NotebookWorkflowRun.objects.get(
            notebook=notebook, run_id=self.run_id
        ).preserve_title

    def create_anomaly_detector(self, project: Project | None = None) -> Detector:
        return self.create_detector(
            project=project or self.project, type=DetectorType.ANOMALY_DETECTION.value
        )

    def anomaly_input(self, detector_id: int) -> dict[str, Any]:
        # The anomaly as Seer saves it in the run's input: snake_case, with Seer's own extras.
        return {
            "type": "anomaly",
            "detector_id": detector_id,
            "project_ids": [self.project.id],
            "environment": "production",
            "group_key": "group",
            "urgency": "medium",
            "detected_at": "2026-01-01T12:00:00Z",
            "evidence": {
                "signal": "errors",
                "change_type": "spike",
                "started_at": "2026-01-01T11:57:00Z",
                "metric": "count",
                "series": {"dataset": "errors", "aggregate": "count()", "query": ""},
            },
            "query_windows": {},
        }

    def test_anomaly_run_opens_a_detector_notebook(self) -> None:
        detector = self.create_anomaly_detector()
        self.checkpoint["input"] = self.anomaly_input(detector.id)
        self.payload["destination"] = {"projectIds": [self.project.id]}

        response = self.client.post(self.url, self.payload, format="json", **self.system)

        assert response.status_code == 200, response.data
        notebook = Notebook.objects.get(
            pk=WorkflowRun.objects.get(uuid=self.run_id).checkpoint["notebook_id"]
        )
        assert notebook.source_type == NotebookSourceType.DETECTOR
        assert notebook.source_key == UUID(self.checkpoint["request_id"]).hex
        assert notebook.source["ref"] == {
            "detectorId": detector.id,
            "occurrenceId": notebook.source_key,
        }
        assert notebook.source["snapshot"] == {
            "type": "anomaly",
            "detector_id": detector.id,
            "project_ids": [self.project.id],
            "environment": "production",
            "evidence": {
                "signal": "errors",
                "change_type": "spike",
                "metric": "count",
                "dimension_value": None,
            },
        }
        assert notebook.created_by_id == self.user.id
        assert notebook.title == "Investigating errors spike (production)"
        assert list(notebook.projects.all()) == [self.project]
        assert not NotebookWorkflowRun.objects.get(
            notebook=notebook, run_id=self.run_id
        ).preserve_title

    def test_anomaly_run_for_another_organizations_detector_is_rejected(self) -> None:
        other = self.create_project(organization=self.create_organization())
        self.checkpoint["input"] = self.anomaly_input(self.create_anomaly_detector(other).id)
        self.payload["destination"] = {"projectIds": [self.project.id]}

        response = self.client.post(self.url, self.payload, format="json", **self.system)

        assert response.status_code == 400, response.data
        assert not Notebook.objects.filter(organization=self.organization).exists()

    def test_anomaly_run_for_another_detector_type_is_rejected(self) -> None:
        self.checkpoint["input"] = self.anomaly_input(self.create_detector(project=self.project).id)
        self.payload["destination"] = {"projectIds": [self.project.id]}

        response = self.client.post(self.url, self.payload, format="json", **self.system)

        assert response.status_code == 400, response.data
        assert not Notebook.objects.filter(organization=self.organization).exists()

    def test_atomic_creation_checkpoint_activity_and_notebook_projection(self) -> None:
        def create() -> Response:
            return self.client.post(self.url, self.payload, format="json", **self.system)

        response = create()
        assert response.status_code == 200, response.data
        assert response.data["created"]
        assert not create().data["created"]
        run = WorkflowRun.objects.get(uuid=self.run_id)
        notebook = run.checkpoint["notebook_id"]
        request = {
            **self.leaf,
            "status": "succeeded",
            "state": {
                "output_schema": "BroadScanArtifact",
                "output": {
                    "summary": "A spike",
                    "hypotheses": [
                        {
                            "statement": "Bad release",
                            "rationale": "Errors after deploy",
                            "verificationSteps": [
                                {
                                    "title": "Compare releases",
                                    "method": "Group by release",
                                    "objective": "Check regression",
                                }
                            ],
                        }
                    ],
                },
            },
        }
        update = {"version": 1, "run": {"status": "running"}, "nodes": [request]}
        assert self.client.put(self.url, update, format="json", **self.system).status_code == 204
        assert (
            self.client.put(
                self.url, {**update, "nodes": [self.leaf]}, format="json", **self.system
            ).status_code
            == 409
        )
        node_url = reverse(self.endpoint, args=[self.organization.slug, self.node])
        activity = {
            "explorer_run_id": 100,
            "updatedAt": "2026-01-02T00:00:00Z",
            "session": {
                "blocks": [{"message": {"role": "assistant", "content": "Checking releases"}}]
            },
        }
        assert (
            self.client.patch(node_url, activity, format="json", **self.system).status_code == 204
        )
        assert (
            self.client.patch(
                node_url,
                {**activity, "session": {"blocks": []}, "updatedAt": "2026-01-01T00:00:00Z"},
                format="json",
                **self.system,
            ).status_code
            == 204
        )
        self.login_as(self.user)
        public_url = reverse(
            "sentry-api-0-organization-investigation-workflow-run",
            args=[self.organization.slug, self.run_id],
        )
        public = self.client.get(public_url, {"activity": 1})
        assert public.status_code == 200
        assert public.data["notebookId"] == str(notebook)
        assert public.data["nodes"][0]["attempts"] == [activity]
        assert "execution_identity" not in public.data
        notebook_response = self.client.get(
            f"/api/0/organizations/{self.organization.slug}/notebooks/{notebook}/"
        )
        assert notebook_response.status_code == 200
        report = notebook_response.data["workflowReport"]
        assert report["active"]
        assert report["activity"] == ["Checking releases"]
        assert report["hypotheses"][0]["verificationSteps"][0]["title"] == "Compare releases"
        terminal = {
            "version": 2,
            "run": {
                "status": "failed",
                "started_at": "2026-11-21T23:30:58Z",
                "finished_at": "2026-11-21T23:40:15Z",
            },
            "nodes": [],
        }
        assert self.client.put(self.url, terminal, format="json", **self.system).status_code == 204
        final = self.client.get(notebook_response.wsgi_request.path).data["workflowReport"]
        assert not final["active"]
        assert final["elapsedSeconds"] == 557
        # Signing in as a member cannot grant access to the worker API.
        assert self.client.get(self.url).status_code in (401, 403)

    def test_node_status_events_are_written_before_the_post_commit_wakeup(self) -> None:
        next_node = {**self.leaf, "id": str(uuid4()), "node_id": "next", "status": "pending"}
        self.payload["nodes"].append(next_node)
        assert (
            self.client.post(self.url, self.payload, format="json", **self.system).status_code
            == 200
        )
        run = WorkflowRun.objects.get(uuid=self.run_id)
        assert not run.events.exists()
        timing = {
            "created_at": "2020-01-01T00:00:00Z",
            "attempt_started_at": "2020-01-01T00:01:00Z",
            "updated_at": "2020-01-01T00:02:00Z",
            "next_check_at": "2020-01-01T00:03:00Z",
        }
        ready_node = {**next_node, "status": "ready"}
        update = {
            "version": 1,
            "run": {"status": "running"},
            "nodes": [
                {
                    **self.leaf,
                    **timing,
                    "status": "succeeded",
                    "state": {"output": "not in the event"},
                    "lease_token": str(uuid4()),
                    "lease_expires_at": "2020-01-01T00:04:00Z",
                },
                ready_node,
                {**next_node, "id": str(uuid4()), "node_id": "new", "status": "ready"},
            ],
        }
        with patch.object(handle_workflow_run_events, "delay") as enqueue:
            with transaction.atomic(using=router.db_for_write(WorkflowRun)):
                assert (
                    self.client.put(self.url, update, format="json", **self.system).status_code
                    == 204
                )
                events = list(run.events.order_by("version", "id"))
                assert [(event.version, event.kind) for event in events] == [
                    (2, WorkflowRunEvent.Kind.NODE_STATUS_CHANGED),
                    (2, WorkflowRunEvent.Kind.NODE_STATUS_CHANGED),
                ]
                assert events[0].payload == {
                    "id": self.node,
                    "node_id": "scan",
                    "status": "succeeded",
                    "attempt": 1,
                    "item_index": None,
                    "organization_id": self.organization.id,
                    "workflow_id": self.checkpoint["workflow_id"],
                    "workflow_run_id": self.run_id,
                    **timing,
                }
                assert events[1].payload["id"] == next_node["id"]
                assert events[1].payload["status"] == "ready"
                assert not run.events.filter(handled_at__isnull=False).exists()
                enqueue.assert_not_called()
            enqueue.assert_called_once_with(run.id)
            enqueue.reset_mock()

            assert (
                self.client.put(self.url, update, format="json", **self.system).status_code == 409
            )
            heartbeat = {
                **update,
                "version": 2,
                "nodes": [
                    {
                        **ready_node,
                        "state": {"phase": "next"},
                        "explorer_run_id": 101,
                        "updated_at": "2020-01-01T00:03:00Z",
                        "next_check_at": "2020-01-01T00:04:00Z",
                        "lease_token": str(uuid4()),
                        "lease_expires_at": "2020-01-01T00:05:00Z",
                    }
                ],
            }
            assert (
                self.client.put(self.url, heartbeat, format="json", **self.system).status_code
                == 204
            )
            enqueue.assert_not_called()
        run.refresh_from_db()
        assert run.version == 3
        assert run.events.count() == 2

        handle_workflow_run_events(run.id)
        handled = list(run.events.order_by("id").values_list("handled_at", flat=True))
        assert len(handled) == 2 and all(handled)
        handle_workflow_run_events(run.id)
        assert list(run.events.order_by("id").values_list("handled_at", flat=True)) == handled

    def test_harness_conversation_checkpoint_round_trip(self) -> None:
        self.leaf.update(explorer_run_id=None, conversation_id="conv_initial")
        response = self.client.post(self.url, self.payload, format="json", **self.system)
        assert response.status_code == 200, response.data
        assert self.client.get(self.url, **self.system).data["nodes"] == [self.leaf]

        retry = {**self.leaf, "attempt": 2, "conversation_id": "conv_retry"}
        update = {"version": 1, "run": {}, "nodes": [retry]}
        assert self.client.put(self.url, update, format="json", **self.system).status_code == 204
        assert self.client.get(self.url, **self.system).data["nodes"] == [retry]

        without_conversation = {
            key: value for key, value in retry.items() if key != "conversation_id"
        }
        update = {"version": 2, "run": {}, "nodes": [without_conversation]}
        assert self.client.put(self.url, update, format="json", **self.system).status_code == 204
        assert self.client.get(self.url, **self.system).data["nodes"] == [retry]

    def test_checkpoint_rejects_conflicting_conversation_bindings(self) -> None:
        assert (
            self.client.post(self.url, self.payload, format="json", **self.system).status_code
            == 200
        )
        assert self.client.get(self.url, **self.system).data["nodes"] == [self.leaf]

        for invalid in (
            {**self.leaf, "conversation_id": "both"},
            {**self.leaf, "explorer_run_id": None, "conversation_id": "same_attempt"},
            {**self.leaf, "explorer_run_id": None, "conversation_id": "zero", "attempt": 0},
            {**self.leaf, "explorer_run_id": None, "conversation_id": 123, "attempt": 2},
        ):
            update = {"version": 1, "run": {}, "nodes": [invalid]}
            assert (
                self.client.put(self.url, update, format="json", **self.system).status_code == 400
            )

        harness = {**self.leaf, "explorer_run_id": None, "conversation_id": "conv_a", "attempt": 2}
        update = {"version": 1, "run": {}, "nodes": [harness]}
        assert self.client.put(self.url, update, format="json", **self.system).status_code == 204
        update["version"] = 2
        assert self.client.put(self.url, update, format="json", **self.system).status_code == 204

        for invalid in (
            {**harness, "conversation_id": "conv_b"},
            {**harness, "attempt": 3},
        ):
            update = {"version": 3, "run": {}, "nodes": [invalid]}
            assert (
                self.client.put(self.url, update, format="json", **self.system).status_code == 400
            )
        assert self.client.get(self.url, **self.system).data["nodes"] == [harness]

    def test_rollback_discards_harness_attempt_binding(self) -> None:
        self.leaf.update(explorer_run_id=None, conversation_id="conv_initial")
        assert (
            self.client.post(self.url, self.payload, format="json", **self.system).status_code
            == 200
        )

        retry = {**self.leaf, "attempt": 2, "conversation_id": "conv_retry"}
        invalid = {**retry, "id": str(uuid4()), "workflow_run_id": str(uuid4())}
        update = {"version": 1, "run": {}, "nodes": [retry, invalid]}
        assert self.client.put(self.url, update, format="json", **self.system).status_code == 400

        saved = WorkflowNodeRun.objects.get(uuid=self.node)
        assert saved.checkpoint == self.leaf
        assert saved.activity == {"harness:1": {"conversation_id": "conv_initial"}}

    def test_harness_activity_accepts_a_late_first_snapshot(self) -> None:
        self.leaf.update(explorer_run_id=None, conversation_id="conv_first")
        assert (
            self.client.post(self.url, self.payload, format="json", **self.system).status_code
            == 200
        )
        retry = {**self.leaf, "conversation_id": "conv_second", "attempt": 2}
        update = {"version": 1, "run": {}, "nodes": [retry]}
        assert self.client.put(self.url, update, format="json", **self.system).status_code == 204

        node_url = reverse(self.endpoint, args=[self.organization.slug, self.node])
        late = {
            "conversation_id": "conv_first",
            "attempt": 1,
            "updatedAt": "2026-01-02T00:00:00Z",
            "session": {"blocks": [{"message": {"role": "assistant", "content": "Late"}}]},
        }
        current = {**late, "conversation_id": "conv_second", "attempt": 2}
        for activity in (
            current,
            late,
            {**late, "session": {"blocks": []}},
            {**late, "updatedAt": "2026-01-01T00:00:00Z", "session": {"blocks": []}},
            {**late, "conversation_id": "conv_unknown"},
            {**late, "attempt": 2},
        ):
            response = self.client.patch(node_url, activity, format="json", **self.system)
            assert response.status_code == 204, response.data
        for invalid in (
            {**late, "explorer_run_id": 100},
            {key: value for key, value in late.items() if key != "attempt"},
            {**late, "attempt": 0},
            {**late, "conversation_id": 123},
        ):
            assert (
                self.client.patch(node_url, invalid, format="json", **self.system).status_code
                == 400
            )

        other = self.create_organization()
        other_context = encode_viewer_context(
            ViewerContext(actor=Actor(type=ActorType.SYSTEM), organization_id=other.id)
        )
        other_url = reverse(self.endpoint, args=[other.slug, self.node])
        assert (
            self.client.patch(
                other_url, late, format="json", HTTP_X_VIEWER_CONTEXT=other_context
            ).status_code
            == 404
        )

        saved = WorkflowNodeRun.objects.get(uuid=self.node)
        assert saved.activity == {"harness:1": late, "harness:2": current}

    def test_harness_report_projects_only_the_current_attempt(self) -> None:
        assert (
            self.client.post(self.url, self.payload, format="json", **self.system).status_code
            == 200
        )
        notebook = WorkflowRun.objects.get(uuid=self.run_id).checkpoint["notebook_id"]
        node = WorkflowNodeRun.objects.get(uuid=self.node)
        legacy = {
            "explorer_run_id": 100,
            "updatedAt": "2026-01-04T00:00:00Z",
            "session": {
                "blocks": [{"message": {"role": "assistant", "content": "Explorer history"}}],
                "pendingInput": {"id": "old_question", "prompt": "Old question"},
            },
        }
        node.update(activity={"100": legacy})
        public_url = reverse(
            "sentry-api-0-organization-investigation-workflow-run",
            args=[self.organization.slug, self.run_id],
        )
        node_url = reverse(self.endpoint, args=[self.organization.slug, self.node])
        harness = {
            **self.leaf,
            "attempt": 2,
            "explorer_run_id": None,
            "conversation_id": "conv_scan",
        }
        self.login_as(self.user)

        def report() -> dict[str, Any]:
            return self.client.get(
                f"/api/0/organizations/{self.organization.slug}/notebooks/{notebook}/"
            ).data["workflowReport"]

        update = {"version": 1, "run": {}, "nodes": [{**harness, "status": "awaiting_input"}]}
        assert self.client.put(self.url, update, format="json", **self.system).status_code == 204
        snapshot = self.client.get(public_url, {"activity": 1}).data["nodes"][0]
        assert snapshot["child"] is None
        assert snapshot["attempts"] == [legacy]
        waiting = report()
        assert waiting["pendingInputs"] == []
        assert waiting["currentActivity"] == []
        assert waiting["activity"] == ["Explorer history"]

        activity = {
            "conversation_id": "conv_scan",
            "attempt": 2,
            "updatedAt": "2026-01-01T00:00:00Z",
            "session": {
                "blocks": [
                    {"id": "step", "message": {"role": "assistant", "content": "Harness activity"}}
                ],
                "pendingInput": {"id": "new_question", "prompt": "New question"},
            },
        }
        assert (
            self.client.patch(node_url, activity, format="json", **self.system).status_code == 204
        )
        assert report()["pendingInputs"] == [
            {"nodeId": self.node, "id": "new_question", "prompt": "New question"}
        ]

        update = {"version": 2, "run": {}, "nodes": [harness]}
        assert self.client.put(self.url, update, format="json", **self.system).status_code == 204
        live = report()
        assert live["activity"] == ["Explorer history", "Harness activity"]
        assert live["currentActivity"] == [
            {
                "id": f"{self.node}:harness:conv_scan:step",
                "kind": "thought",
                "text": "Harness activity",
            }
        ]
        assert report()["currentActivity"] == live["currentActivity"]

    def test_rollback_discards_checkpoint_events_and_wakeup(self) -> None:
        assert (
            self.client.post(self.url, self.payload, format="json", **self.system).status_code
            == 200
        )
        run = WorkflowRun.objects.get(uuid=self.run_id)
        update = {
            "version": 1,
            "run": {"status": "succeeded"},
            "nodes": [{**self.leaf, "status": "succeeded"}],
        }
        using = router.db_for_write(WorkflowRun)
        with patch.object(handle_workflow_run_events, "delay") as enqueue:
            with transaction.atomic(using=using):
                assert (
                    self.client.put(self.url, update, format="json", **self.system).status_code
                    == 204
                )
                assert run.events.count() == 1
                transaction.set_rollback(True, using=using)
            enqueue.assert_not_called()
        assert not run.events.exists()
        assert run.nodes.get().checkpoint["status"] == "running"
        run.refresh_from_db()
        assert run.version == 1

    def test_archive_stops_the_run_and_fences_inflight_worker_updates(self) -> None:
        response = self.client.post(self.url, self.payload, format="json", **self.system)
        assert response.status_code == 200
        run = WorkflowRun.objects.get(uuid=self.run_id)
        notebook = Notebook.objects.get(pk=run.checkpoint["notebook_id"])
        self.login_as(self.user)
        response = self.client.delete(
            f"/api/0/organizations/{self.organization.slug}/notebooks/{notebook.id}/",
            {"notebookVersion": notebook.version},
            format="json",
        )
        assert response.status_code == 204, response.data
        run.refresh_from_db()
        assert run.checkpoint["status"] == "cancelled"
        child = run.nodes.get()
        assert child.checkpoint["status"] == "cancelled" and child.next_check_at
        stale = {"version": 1, "run": {"status": "running"}, "nodes": [self.leaf]}
        assert self.client.put(self.url, stale, format="json", **self.system).status_code == 409

    def test_two_rechecks_cannot_take_over_the_same_notebook(self) -> None:
        assert (
            self.client.post(self.url, self.payload, format="json", **self.system).status_code
            == 200
        )
        parent = WorkflowRun.objects.get(uuid=self.run_id)
        binding = NotebookWorkflowRun.objects.get(run_id=self.run_id)
        old_suggestion = self.create_notebook_action_request(
            notebook=binding.notebook, workflow_run=binding, key="check-the-threshold"
        )
        self.payload["destination"] = {
            "projectIds": [],
            "notebookId": parent.checkpoint["notebook_id"],
            "previousRunId": self.run_id,
        }
        for expected in (200, 409):
            run_id = str(uuid4())
            self.payload.update(
                run={**self.checkpoint, "id": run_id, "request_id": str(uuid4())}, nodes=[]
            )
            url = reverse(self.endpoint, args=[self.organization.slug, run_id])
            response = self.client.post(url, self.payload, format="json", **self.system)
            assert response.status_code == expected, response.data
            if expected == 200:
                old_suggestion.refresh_from_db()
                assert old_suggestion.state == "superseded"
                assert not NotebookWorkflowRun.objects.get(run_id=run_id).preserve_title
                assert not self.client.post(url, self.payload, format="json", **self.system).data[
                    "created"
                ]

    def test_specific_breach_must_resolve_unless_a_destination_is_explicit(self) -> None:
        self.payload["definition"]["name"] = "breached_metrics"
        self.checkpoint["input"] = {
            "detector_id": 1,
            "seed": {"metricIssueId": 1, "openPeriodId": 1},
        }
        response = self.client.post(self.url, self.payload, format="json", **self.system)
        assert response.status_code == 400, response.data
        assert not WorkflowRun.objects.filter(uuid=self.run_id).exists()
        assert not Notebook.objects.filter(organization=self.organization).exists()

        target = self.create_notebook(organization=self.organization, created_by=self.user)
        self.payload["destination"]["notebookId"] = target.id
        response = self.client.post(self.url, self.payload, format="json", **self.system)
        assert response.status_code == 200, response.data
        assert WorkflowRun.objects.get(uuid=self.run_id).checkpoint["notebook_id"] == target.id

    def test_monitor_without_a_breach_reference_gets_a_manual_notebook(self) -> None:
        self.payload["definition"]["name"] = "breached_metrics"
        self.checkpoint["input"] = {"detector_id": 1, "seed": {}}
        response = self.client.post(self.url, self.payload, format="json", **self.system)
        assert response.status_code == 200, response.data
        notebook = Notebook.objects.get(
            pk=WorkflowRun.objects.get(uuid=self.run_id).checkpoint["notebook_id"]
        )
        assert notebook.source_type == NotebookSourceType.MANUAL
        assert notebook.source_key is None

    def test_queue_time_activity_and_reporting_phases(self) -> None:
        self.checkpoint.update(status="pending", created_at="2025-01-01T00:00:00Z")
        self.leaf.update(status="ready", explorer_run_id=None)
        created = self.client.post(self.url, self.payload, format="json", **self.system)
        assert created.status_code == 200, created.data
        notebook = WorkflowRun.objects.get(uuid=self.run_id).checkpoint["notebook_id"]
        self.login_as(self.user)
        detail = f"/api/0/organizations/{self.organization.slug}/notebooks/{notebook}/"
        queued = self.client.get(detail).data["workflowReport"]
        collection = f"/api/0/organizations/{self.organization.slug}/notebooks/"
        queued_list = self.client.get(collection, {"runStatus": "pending"})
        assert [(item["id"], item["workflowStatus"]) for item in queued_list.data] == [
            (str(notebook), "pending")
        ]
        assert queued["elapsedSeconds"] > 0
        assert queued["awaitingHypotheses"]
        assert queued["phase"] == "broad_scan"
        assert not queued["currentActivity"]

        self.leaf.update(status="running", explorer_run_id=100)
        update = {
            "version": 1,
            "run": {"status": "running", "started_at": "2025-01-01T00:01:00Z"},
            "nodes": [self.leaf],
        }
        self.client.put(self.url, update, format="json", **self.system)
        node_url = reverse(self.endpoint, args=[self.organization.slug, self.node])
        block = {
            "id": "call",
            "message": {"role": "tool_use", "tool_calls": [{"id": "c", "function": "query"}]},
            "tool_results": [
                {
                    "tool_call_id": "c",
                    "structuredContent": {
                        "calls": [
                            {"id": 1, "title": "Count errors", "status": 200},
                            {"id": 2, "parent": 1, "title": "Nested"},
                            {
                                "id": 3,
                                "llm_description": "Reading traces",
                                "error": "Tool call failed",
                            },
                        ]
                    },
                }
            ],
        }
        activity = {
            "explorer_run_id": 100,
            "updatedAt": "2025-01-01T00:01:05Z",
            "session": {"blocks": [block]},
        }
        assert (
            self.client.patch(node_url, activity, format="json", **self.system).status_code == 204
        )
        live = self.client.get(detail).data["workflowReport"]
        assert [(entry["title"], entry["status"]) for entry in live["currentActivity"]] == [
            ("Count errors", "completed"),
            ("Reading traces", "failed"),
        ]

        self.leaf.update(status="succeeded")
        writer = {
            **self.leaf,
            "id": str(uuid4()),
            "node_id": "notebook/write",
            "status": "running",
            "state": {"output_schema": "NotebookReceipt"},
        }
        update = {"version": 2, "run": {}, "nodes": [self.leaf, writer]}
        assert self.client.put(self.url, update, format="json", **self.system).status_code == 204
        writing = self.client.get(detail).data["workflowReport"]
        assert writing["phase"] == "reporting"
        assert not writing["awaitingHypotheses"]

        final = {
            "version": 3,
            "run": {"status": "succeeded", "finished_at": "2025-01-01T00:02:00Z"},
            "nodes": [],
        }
        assert self.client.put(self.url, final, format="json", **self.system).status_code == 204
        assert self.client.get(detail).data["workflowReport"]["elapsedSeconds"] == 120
        assert self.client.get(collection, {"runStatus": "pending"}).data == []
        assert (
            self.client.get(collection, {"runStatus": "completed"}).data[0]["workflowStatus"]
            == "succeeded"
        )

    def test_saved_evidence_is_attached_to_the_verdict_and_check_that_produced_it(self) -> None:
        hypothesis = {"statement": "Slow downloads", "rationale": "Requests waited"}
        check = {
            "id": "latency",
            "title": "Check latency",
            "method": "Compare requests",
            "objective": "Check the timeout",
        }
        evidence = {
            "kind": "trace",
            "title": "Slow trace",
            "url": "/trace/",
            "summary": "Eight seconds",
            "data": {},
        }
        self.leaf.update(
            status="succeeded",
            state={"output_schema": "BroadScanArtifact", "output": {"hypotheses": [hypothesis]}},
        )
        judge = {
            **self.leaf,
            "id": str(uuid4()),
            "node_id": "judgment",
            "state": {
                "output_schema": "HypothesisJudgmentArtifact",
                "input": {
                    "hypothesis": hypothesis,
                    "evidence": [evidence],
                    "checks": [
                        {
                            "check": check,
                            "status": "succeeded",
                            "output": {"finding": "Deadline reached", "evidence": [evidence]},
                        }
                    ],
                },
                "output": {
                    "verdict": "supported",
                    "confidence": 0.9,
                    "rationale": "The deadline expired",
                    "supportingEvidenceIndexes": [0],
                    "refutingEvidenceIndexes": [],
                },
            },
        }
        self.payload["nodes"].extend(
            [
                judge,
                {
                    **self.leaf,
                    "id": str(uuid4()),
                    "node_id": "notebook/metadata",
                    "state": {
                        "output_schema": "InvestigationNotebookMetadata",
                        "output": {"primaryHypothesisKey": f"hypothesis-{judge['id']}"},
                    },
                },
            ]
        )
        assert (
            self.client.post(self.url, self.payload, format="json", **self.system).status_code
            == 200
        )
        notebook = WorkflowRun.objects.get(uuid=self.run_id).checkpoint["notebook_id"]
        self.login_as(self.user)
        detail = self.client.get(
            f"/api/0/organizations/{self.organization.slug}/notebooks/{notebook}/"
        )
        saved_notebook = Notebook.objects.get(pk=notebook)
        with self.assertNumQueries(4):
            report = notebook_report(saved_notebook, viewer_id=self.user.id)
        assert report is not None
        assert report["hypotheses"] == detail.data["workflowReport"]["hypotheses"]
        card = report["hypotheses"][0]
        assert detail.data["workflowReport"]["primaryHypothesisId"] == card["id"]
        assert card["agentVerdict"]["supportingEvidenceIds"] == [card["evidence"][0]["id"]]
        assert card["verificationSteps"][0]["evidence"][0]["url"] == evidence["url"]

    def test_report_exposes_people_from_the_completed_participants_node(self) -> None:
        output = {
            "participants": [
                {"name": "Alex Chen", "email": "alex@example.com", "extra": "ignored"},
                {"name": "Sam Lee"},
                {"email": "nameless@example.com"},
            ]
        }
        self.leaf.update(
            node_id="participants",
            state={"output_schema": "ParticipantsArtifact", "output": output},
        )
        assert (
            self.client.post(self.url, self.payload, format="json", **self.system).status_code
            == 200
        )
        notebook = NotebookWorkflowRun.objects.get(run_id=self.run_id).notebook
        self.login_as(self.user)
        detail = f"/api/0/organizations/{self.organization.slug}/notebooks/{notebook.id}/"
        assert "participants" not in self.client.get(detail).data["workflowReport"]

        update = {"version": 1, "run": {}, "nodes": [{**self.leaf, "status": "succeeded"}]}
        response = self.client.put(self.url, update, format="json", **self.system)
        assert response.status_code == 204, response.data
        assert self.client.get(detail).data["workflowReport"]["participants"] == [
            {"name": "Alex Chen", "email": "alex@example.com"},
            {"name": "Sam Lee"},
        ]

    @with_feature("organizations:universal-inbox-recording")
    def test_new_participants_get_a_notebook_inbox_event(self) -> None:
        participant = self.create_user()
        with outbox_runner():
            self.create_member(organization=self.organization, user=participant)
        alias = self.create_useremail(user=participant)
        unverified = self.create_useremail(user=self.user, is_verified=False)
        outsider = self.create_user()
        people = [
            {"name": "Participant", "email": alias.email.upper()},
            {"name": "Participant again", "email": participant.email},
            {"name": "Unverified", "email": unverified.email},
            {"name": "Outside this organization", "email": outsider.email},
            {"name": "Name only"},
        ]
        self.leaf.update(node_id="participants", state={"output": {"participants": people}})
        with self.tasks(), self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(self.url, self.payload, format="json", **self.system)
        assert response.status_code == 200, response.data
        assert not InboxItem.objects.exists()

        self.leaf["status"] = "succeeded"
        update = {"version": 1, "run": {}, "nodes": [self.leaf]}
        with self.tasks(), self.captureOnCommitCallbacks(execute=True):
            response = self.client.put(self.url, update, format="json", **self.system)
        assert response.status_code == 204, response.data
        event = InboxItemEvent.objects.get()
        assert event.inbox_item.user_id == participant.id
        assert event.inbox_item.organization_id == self.organization.id
        assert event.inbox_item.subject_type == "notebook"
        assert event.inbox_item.subject_id == str(
            NotebookWorkflowRun.objects.get(run_id=self.run_id).notebook_id
        )
        assert event.type == "notebook.participant_added"
        assert event.data == {"investigation_run_uuid": self.run_id}
        assert event.actor_type == InboxActorType.SYSTEM
        assert event.actor_id is None

        # Replaying a succeeded checkpoint must not recreate a pruned inbox event.
        event.delete()
        with self.tasks(), self.captureOnCommitCallbacks(execute=True):
            response = self.client.put(
                self.url, {**update, "version": 2}, format="json", **self.system
            )
        assert response.status_code == 204, response.data
        assert not InboxItemEvent.objects.exists()

    def test_unrelated_workflow_does_not_promise_hypotheses(self) -> None:
        self.leaf.update(
            status="pending", state={"definition": {"output_schema": "CustomArtifact"}}
        )
        response = self.client.post(self.url, self.payload, format="json", **self.system)
        assert response.status_code == 200
        notebook = WorkflowRun.objects.get(uuid=self.run_id).checkpoint["notebook_id"]
        self.login_as(self.user)
        report = self.client.get(
            f"/api/0/organizations/{self.organization.slug}/notebooks/{notebook}/"
        ).data["workflowReport"]
        assert report["phase"] == "workflow"
        assert not report["awaitingHypotheses"]

    def test_service_account_owns_its_run_and_notebook(self) -> None:
        account = self.create_service_account(
            organization=self.organization, scope_list=["org:read"], all_projects=True
        )
        self.checkpoint["execution_identity"] = {
            "actor_type": "service_account",
            "actor_id": account.id,
            "organization_id": self.organization.id,
        }
        response = self.client.post(self.url, self.payload, format="json", **self.system)
        assert response.status_code == 200, response.data
        run = WorkflowRun.objects.get(uuid=self.run_id)
        assert (run.user_id, run.service_account_id) == (None, account.id)
        notebook = Notebook.objects.get(pk=run.checkpoint["notebook_id"])
        assert (notebook.created_by_id, notebook.created_by_service_account_id) == (
            None,
            account.id,
        )

        def owner_view(**query: object) -> int:
            return self.client.get(self.url, {"view": "check", **query}, **self.system).status_code

        assert owner_view(owner=account.id, owner_type="service_account") == 200
        assert owner_view(owner=account.id) == 404
        assert owner_view(owner="None") == 404

    def test_revoking_project_access_hides_the_run_from_its_owner(self) -> None:
        account = self.create_service_account(
            organization=self.organization, project_ids=[self.project.id], all_projects=False
        )
        self.checkpoint["execution_identity"].update(
            actor_type="service_account", actor_id=account.id
        )
        self.payload["destination"] = {"projectIds": [self.project.id]}
        response = self.client.post(self.url, self.payload, format="json", **self.system)
        assert response.status_code == 200, response.data

        status_url = reverse(
            "sentry-api-0-organization-investigation-workflow-run",
            args=[self.organization.slug, self.run_id],
        )
        account_header = encode_viewer_context(
            ViewerContext(
                organization_id=self.organization.id,
                actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=account.id),
            )
        )

        def assert_owner_views(expected: int) -> None:
            assert (
                self.client.get(
                    status_url, {"activity": "1"}, HTTP_X_VIEWER_CONTEXT=account_header
                ).status_code
                == expected
            )
            for view in ("check", "public"):
                query = {
                    "view": view,
                    "service_account_id": account.id,
                    "owner_type": "service_account",
                }
                assert self.client.get(self.url, query, **self.system).status_code == expected

        assert_owner_views(200)
        with outbox_runner():
            service_account_service.update_service_account(
                organization_id=self.organization.id,
                service_account_id=account.id,
                scope_list=["org:read"],
                project_ids=[],
                all_projects=False,
            )
        assert_owner_views(404)
        assert self.client.get(self.url, **self.system).status_code == 200

    def test_rejects_an_owner_that_is_not_a_user_or_service_account(self) -> None:
        for identity in (
            {"actor_type": "system", "actor_id": self.user.id},
            {"actor_type": "user", "actor_id": None},
        ):
            self.checkpoint["execution_identity"] = {
                **identity,
                "organization_id": self.organization.id,
            }
            response = self.client.post(self.url, self.payload, format="json", **self.system)
            assert response.status_code == 400, response.data
        assert not WorkflowRun.objects.filter(uuid=self.run_id).exists()

    def test_rejects_cross_org_and_rolls_back_an_invalid_graph(self) -> None:
        self.leaf["organization_id"] += 1
        response = self.client.post(self.url, self.payload, format="json", **self.system)
        assert response.status_code == 400
        assert not WorkflowRun.objects.filter(uuid=self.run_id).exists()
        assert not WorkflowNodeRun.objects.filter(uuid=self.node).exists()
        self.system["HTTP_X_VIEWER_CONTEXT"] = encode_viewer_context(
            ViewerContext(
                actor=Actor(type=ActorType.SYSTEM), organization_id=self.organization.id + 1
            )
        )
        assert self.client.post(
            self.url, self.payload, format="json", **self.system
        ).status_code in (403, 404)
