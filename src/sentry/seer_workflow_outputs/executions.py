from __future__ import annotations

import logging
from datetime import datetime, timedelta
from uuid import UUID

from sentry.investigations.models import (
    InvestigationOrchestrationRun,
    InvestigationOrchestrationStatus,
)
from sentry.notebooks.models import Notebook
from sentry.seer.models.workflow import (
    SeerWorkflowExecutionStatus,
    SeerWorkflowRunExecution,
    WorkflowRunError,
)
from sentry.seer.workflows.runs import InvalidWorkflowTransition, SeerWorkflowRunLifecycle
from sentry.seer_workflow_outputs.models import SeerWorkflowOutputLink

logger = logging.getLogger(__name__)

TERMINAL_INVESTIGATION_STATUSES = frozenset(
    {
        InvestigationOrchestrationStatus.COMPLETED,
        InvestigationOrchestrationStatus.FAILED,
        InvestigationOrchestrationStatus.CANCELLED,
    }
)

# How long before its investigation workflow run an execution's run can have been created.
WORKFLOW_START_WINDOW = timedelta(minutes=5)


def finish_execution_if_outputs_done(
    execution: SeerWorkflowRunExecution, *, organization_id: int
) -> None:
    statuses = set(
        InvestigationOrchestrationRun.objects.filter(
            investigation__workflow_output_links__execution_id=execution.id
        ).values_list("status", flat=True)
    )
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


def finish_executions_for_workflow_run(
    *,
    organization_id: int,
    request_id: UUID,
    started_at: datetime,
    status: str,
    notebook_id: int | None,
) -> None:
    """Complete the executions related to an investigation workflow run, linking notebook
    output.

    `started_at` is when the workflow run was created. `status` is its terminal checkpoint
    status: succeeded, failed or cancelled.
    """
    error = None
    if status == "failed":
        error = WorkflowRunError(
            code="investigation_failed", message="The investigation failed to complete."
        )
    elif status == "cancelled":
        error = WorkflowRunError(
            code="investigation_cancelled", message="The investigation was cancelled."
        )
    notebook_exists = (
        notebook_id is not None
        and Notebook.objects.filter(id=notebook_id, organization_id=organization_id).exists()
    )
    if error is None and notebook_id is not None and not notebook_exists:
        error = WorkflowRunError(
            code="output_unavailable", message="Failed to link notebook output"
        )

    executions = SeerWorkflowRunExecution.objects.filter(
        run__organization_id=organization_id,
        run__date_added__gte=started_at - WORKFLOW_START_WINDOW,
        status=SeerWorkflowExecutionStatus.RUNNING,
        extras__workflow_request_id=str(request_id),  # TODO: monitor performance
    )
    for execution in executions:
        if notebook_id is not None and notebook_exists:
            SeerWorkflowOutputLink.objects.get_or_create(
                execution=execution, notebook_id=notebook_id
            )
        try:
            SeerWorkflowRunLifecycle(
                run_id=execution.run_id, organization_id=organization_id
            ).complete_execution(execution.id, error=error)
        except InvalidWorkflowTransition:
            logger.info(
                "seer.workflow.execution_completion_conflict",
                extra={"execution_id": execution.id, "workflow_request_id": str(request_id)},
            )
