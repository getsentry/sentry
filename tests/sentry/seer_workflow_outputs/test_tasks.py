from __future__ import annotations

from uuid import UUID, uuid4

import pytest

from sentry.investigations.models import InvestigationOrchestrationStatus, WorkflowRun
from sentry.investigations.services.workflow_runtime import create_run, update_checkpoint
from sentry.notebooks.models import Notebook, NotebookWorkflowRun
from sentry.seer.models.workflow import (
    SeerWorkflowExecutionStatus,
    SeerWorkflowRunStatus,
    SeerWorkflowStrategy,
)
from sentry.seer_workflow_outputs.executions import link_workflow_run_output
from sentry.seer_workflow_outputs.tasks import finish_investigation_executions
from sentry.testutils.cases import TestCase
from sentry.testutils.factories import Factories


class FinishInvestigationExecutionsTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        config = Factories.create_seer_workflow_config(
            self.organization, strategy=SeerWorkflowStrategy.BREACHED_METRIC_INVESTIGATION
        )
        self.workflow_run = Factories.create_seer_workflow_run(
            self.organization, workflow_config=config, status=SeerWorkflowRunStatus.RUNNING
        )
        self.execution = Factories.create_seer_workflow_run_execution(
            self.workflow_run, status=SeerWorkflowExecutionStatus.RUNNING
        )

    def link_investigation(self, status: InvestigationOrchestrationStatus) -> Notebook:
        notebook = self.create_notebook(self.organization, title="Example error spike")
        Factories.create_investigation_orchestration_run(notebook, status=status)
        Factories.create_seer_workflow_output_link(self.execution, notebook=notebook)
        return notebook

    def test_failed_investigation_fails_the_run(self) -> None:
        notebook = self.link_investigation(InvestigationOrchestrationStatus.FAILED)

        finish_investigation_executions(investigation_id=notebook.id)

        self.execution.refresh_from_db()
        self.workflow_run.refresh_from_db()
        assert self.execution.status == SeerWorkflowExecutionStatus.FAILED
        assert self.execution.extras == {
            "error": {
                "code": "investigation_failed",
                "message": "The investigation did not finish.",
            }
        }
        assert self.workflow_run.status == SeerWorkflowRunStatus.FAILED

    def test_cancelled_investigation_fails_the_run(self) -> None:
        notebook = self.link_investigation(InvestigationOrchestrationStatus.CANCELLED)

        finish_investigation_executions(investigation_id=notebook.id)

        self.execution.refresh_from_db()
        assert self.execution.status == SeerWorkflowExecutionStatus.FAILED
        assert self.execution.extras["error"]["code"] == "investigation_cancelled"

    def test_execution_waits_for_every_linked_investigation(self) -> None:
        finished = self.link_investigation(InvestigationOrchestrationStatus.COMPLETED)
        pending = self.link_investigation(InvestigationOrchestrationStatus.PROCESSING)

        finish_investigation_executions(investigation_id=finished.id)
        self.execution.refresh_from_db()
        assert self.execution.status == SeerWorkflowExecutionStatus.RUNNING

        pending.orchestration_run.update(status=InvestigationOrchestrationStatus.COMPLETED)
        finish_investigation_executions(investigation_id=pending.id)
        self.execution.refresh_from_db()
        self.workflow_run.refresh_from_db()
        assert self.execution.status == SeerWorkflowExecutionStatus.COMPLETE
        assert self.execution.extras == {"error": None}
        assert self.workflow_run.status == SeerWorkflowRunStatus.COMPLETE

    def test_finished_executions_are_left_alone(self) -> None:
        notebook = self.link_investigation(InvestigationOrchestrationStatus.FAILED)
        self.execution.update(status=SeerWorkflowExecutionStatus.COMPLETE)

        finish_investigation_executions(investigation_id=notebook.id)

        self.execution.refresh_from_db()
        assert self.execution.status == SeerWorkflowExecutionStatus.COMPLETE


class FinishWorkflowRunExecutionsTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        config = Factories.create_seer_workflow_config(
            self.organization, strategy=SeerWorkflowStrategy.SCHEDULED_INVESTIGATION
        )
        self.automation_run = Factories.create_seer_workflow_run(
            self.organization, workflow_config=config, status=SeerWorkflowRunStatus.RUNNING
        )
        self.execution = Factories.create_seer_workflow_run_execution(
            self.automation_run, status=SeerWorkflowExecutionStatus.RUNNING
        )
        self.request_id = uuid4()
        self.platform_run = self.start_workflow(self.request_id, notebook=True)
        self.notebook_id = self.platform_run.checkpoint["notebook_id"]
        link_workflow_run_output(
            self.execution, organization_id=self.organization.id, request_id=self.request_id
        )

    def start_workflow(self, request_id: UUID, *, notebook: bool) -> WorkflowRun:
        run, _ = create_run(
            self.organization,
            {
                "id": str(uuid4()),
                "request_id": str(request_id),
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
            },
            {"name": "Example", "nodes": {"scan": {}}, "output": "$scan", "notebook": notebook},
            [],
            {"projectIds": []},
        )
        return run

    def finish_workflow(self, status: str, run: WorkflowRun | None = None) -> None:
        run = run or self.platform_run
        run.refresh_from_db()
        with self.tasks(), self.capture_on_commit_callbacks(execute=True):
            update_checkpoint(
                run,
                {
                    "version": run.version,
                    "run": {**run.checkpoint, "status": status},
                    "nodes": [],
                },
            )

    def test_links_the_workflow_runs_notebook(self) -> None:
        assert list(self.execution.output_links.values_list("notebook_id", flat=True)) == [
            self.notebook_id
        ]

    def test_running_workflow_keeps_the_execution_open(self) -> None:
        finish_investigation_executions(investigation_id=self.notebook_id)

        self.execution.refresh_from_db()
        assert self.execution.status == SeerWorkflowExecutionStatus.RUNNING

    def test_succeeded_workflow_completes_the_run(self) -> None:
        self.finish_workflow("succeeded")

        self.execution.refresh_from_db()
        self.automation_run.refresh_from_db()
        assert self.execution.status == SeerWorkflowExecutionStatus.COMPLETE
        assert self.automation_run.status == SeerWorkflowRunStatus.COMPLETE

    def test_failed_workflow_fails_the_run(self) -> None:
        self.finish_workflow("failed")

        self.execution.refresh_from_db()
        assert self.execution.status == SeerWorkflowExecutionStatus.FAILED
        assert self.execution.extras["error"]["code"] == "investigation_failed"

    def test_follows_the_notebooks_latest_workflow_run(self) -> None:
        later_run = self.start_workflow(uuid4(), notebook=False)
        NotebookWorkflowRun.objects.create(
            organization=self.organization, run_id=later_run.uuid, notebook_id=self.notebook_id
        )
        later_run.checkpoint = {**later_run.checkpoint, "notebook_id": self.notebook_id}
        later_run.save(update_fields=["checkpoint"])

        self.finish_workflow("failed")
        self.execution.refresh_from_db()
        assert self.execution.status == SeerWorkflowExecutionStatus.RUNNING

        self.finish_workflow("succeeded", later_run)
        self.execution.refresh_from_db()
        assert self.execution.status == SeerWorkflowExecutionStatus.COMPLETE

    def test_unknown_workflow_run_leaves_the_execution_open(self) -> None:
        execution = Factories.create_seer_workflow_run_execution(
            self.automation_run, status=SeerWorkflowExecutionStatus.RUNNING
        )

        with pytest.raises(WorkflowRun.DoesNotExist):
            link_workflow_run_output(
                execution, organization_id=self.organization.id, request_id=uuid4()
            )

        execution.refresh_from_db()
        assert execution.status == SeerWorkflowExecutionStatus.RUNNING
        assert not execution.output_links.exists()
