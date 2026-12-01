from __future__ import annotations

from uuid import UUID

from django.db.models import OuterRef, Subquery

from sentry.investigations.models import (
    InvestigationOrchestrationRun,
    InvestigationOrchestrationStatus,
    WorkflowRun,
)
from sentry.notebooks.models import NotebookWorkflowRun
from sentry.seer.models.workflow import SeerWorkflowRunExecution, WorkflowRunError
from sentry.seer.workflows.runs import SeerWorkflowRunLifecycle
from sentry.seer_workflow_outputs.models import SeerWorkflowOutputLink

TERMINAL_INVESTIGATION_STATUSES = frozenset(
    {
        InvestigationOrchestrationStatus.COMPLETED,
        InvestigationOrchestrationStatus.FAILED,
        InvestigationOrchestrationStatus.CANCELLED,
    }
)

# A workflow run's checkpoint status, as the investigation status it finishes with. Any other
# status means the run is still going.
WORKFLOW_RUN_STATUSES = {
    "succeeded": InvestigationOrchestrationStatus.COMPLETED,
    "failed": InvestigationOrchestrationStatus.FAILED,
    "cancelled": InvestigationOrchestrationStatus.CANCELLED,
}


def _workflow_run_statuses(
    execution: SeerWorkflowRunExecution, organization_id: int
) -> set[InvestigationOrchestrationStatus]:
    """The statuses of the workflow runs writing to the execution's notebooks.

    A notebook keeps the bindings of runs it has had before, and only its latest one writes.
    """
    latest_run_id = (
        NotebookWorkflowRun.objects.filter(
            organization_id=organization_id, notebook_id=OuterRef("notebook_id")
        )
        .order_by("-id")
        .values("run_id")[:1]
    )
    run_ids = SeerWorkflowOutputLink.objects.filter(
        execution_id=execution.id, notebook__organization_id=organization_id
    ).values(run_id=Subquery(latest_run_id))
    return {
        WORKFLOW_RUN_STATUSES.get(status, InvestigationOrchestrationStatus.PROCESSING)
        for status in WorkflowRun.objects.filter(
            organization_id=organization_id, uuid__in=run_ids
        ).values_list("checkpoint__status", flat=True)
    }


def finish_execution_if_outputs_done(
    execution: SeerWorkflowRunExecution, *, organization_id: int
) -> None:
    statuses = set(
        InvestigationOrchestrationRun.objects.filter(
            investigation__workflow_output_links__execution_id=execution.id
        ).values_list("status", flat=True)
    ) | _workflow_run_statuses(execution, organization_id)
    if not statuses <= TERMINAL_INVESTIGATION_STATUSES:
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


def link_workflow_run_output(
    execution: SeerWorkflowRunExecution, *, organization_id: int, request_id: UUID
) -> None:
    """Link the notebook a workflow run writes to, so the execution finishes with that run.

    Call this after starting a workflow run on the investigation platform for an automation
    run's execution. A workflow run with no notebook leaves nothing to wait on, so the
    execution finishes now.

    Raises WorkflowRun.DoesNotExist when no workflow run has that request ID, leaving the
    execution unfinished.
    """
    workflow_run = WorkflowRun.objects.get(organization_id=organization_id, request_id=request_id)
    binding = NotebookWorkflowRun.objects.get_or_none(
        organization_id=organization_id, run_id=workflow_run.uuid
    )
    if binding is not None:
        SeerWorkflowOutputLink.objects.get_or_create(
            execution=execution, notebook_id=binding.notebook_id
        )
    finish_execution_if_outputs_done(execution, organization_id=organization_id)
