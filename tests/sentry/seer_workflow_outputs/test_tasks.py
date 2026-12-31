from __future__ import annotations

from sentry.seer.models.workflow import (
    SeerWorkflowExecutionStatus,
    SeerWorkflowRunStatus,
    SeerWorkflowStrategy,
)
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

    def test_finished_executions_are_left_alone(self) -> None:
        notebook = self.create_notebook(self.organization, title="Example error spike")
        run = self.create_workflow_run(self.organization, self.user, status="failed")
        self.create_notebook_workflow_run(notebook, run)
        Factories.create_seer_workflow_output_link(self.execution, notebook=notebook)
        self.execution.update(status=SeerWorkflowExecutionStatus.COMPLETE)

        finish_investigation_executions(investigation_id=notebook.id)

        self.execution.refresh_from_db()
        assert self.execution.status == SeerWorkflowExecutionStatus.COMPLETE
