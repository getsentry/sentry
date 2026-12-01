from __future__ import annotations

from sentry.investigations.models import (
    InvestigationOrchestrationRun,
    InvestigationOrchestrationStatus,
    WorkflowRun,
)
from sentry.notebooks.models import NotebookWorkflowRun
from sentry.seer.models.workflow import SeerWorkflowRunExecution, WorkflowRunError
from sentry.seer.workflows.runs import SeerWorkflowRunLifecycle

TERMINAL_INVESTIGATION_STATUSES = frozenset(
    {
        InvestigationOrchestrationStatus.COMPLETED,
        InvestigationOrchestrationStatus.FAILED,
        InvestigationOrchestrationStatus.CANCELLED,
    }
)
WORKFLOW_RUN_STATUSES = {
    "succeeded": InvestigationOrchestrationStatus.COMPLETED,
    "failed": InvestigationOrchestrationStatus.FAILED,
    "cancelled": InvestigationOrchestrationStatus.CANCELLED,
}


def finish_execution_if_outputs_done(
    execution: SeerWorkflowRunExecution, *, organization_id: int
) -> None:
    statuses = set(
        InvestigationOrchestrationRun.objects.filter(
            investigation__workflow_output_links__execution_id=execution.id
        ).values_list("status", flat=True)
    )
    workflow_runs = NotebookWorkflowRun.objects.filter(
        organization_id=organization_id, notebook__workflow_output_links__execution_id=execution.id
    ).values("run_id")
    statuses.update(
        WORKFLOW_RUN_STATUSES.get(status, InvestigationOrchestrationStatus.PROCESSING)
        for status in WorkflowRun.objects.filter(
            organization_id=organization_id, uuid__in=workflow_runs
        ).values_list("checkpoint__status", flat=True)
    )
    # A workflow notebook has no run until Seer accepts the launch.
    if not statuses or not statuses <= TERMINAL_INVESTIGATION_STATUSES:
        return
    error = None
    if InvestigationOrchestrationStatus.FAILED in statuses:
        error = WorkflowRunError(
            code="investigation_failed", message="The investigation did not finish."
        )
    elif InvestigationOrchestrationStatus.CANCELLED in statuses:
        error = WorkflowRunError(
            code="investigation_cancelled", message="The investigation was cancelled."
        )
    SeerWorkflowRunLifecycle(
        run_id=execution.run_id, organization_id=organization_id
    ).complete_execution(execution.id, error=error)
