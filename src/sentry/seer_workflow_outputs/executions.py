from __future__ import annotations

from django.db.models import OuterRef, Subquery

from sentry.investigations.models import InvestigationOrchestrationStatus, WorkflowRun
from sentry.notebooks.models import Notebook, NotebookWorkflowRun
from sentry.seer.models.workflow import SeerWorkflowRunExecution, WorkflowRunError
from sentry.seer.workflows.runs import SeerWorkflowRunLifecycle

TERMINAL_INVESTIGATION_STATUSES = frozenset(
    {
        InvestigationOrchestrationStatus.COMPLETED,
        InvestigationOrchestrationStatus.FAILED,
        InvestigationOrchestrationStatus.CANCELLED,
    }
)


def finish_execution_if_outputs_done(
    execution: SeerWorkflowRunExecution, *, organization_id: int
) -> None:
    latest_binding = NotebookWorkflowRun.objects.filter(notebook_id=OuterRef("id")).order_by("-id")
    workflow_status = WorkflowRun.objects.filter(
        organization_id=organization_id, uuid=OuterRef("workflow_uuid")
    ).values("checkpoint__status")[:1]
    outputs = Notebook.objects.filter(
        organization_id=organization_id, workflow_output_links__execution_id=execution.id
    ).annotate(
        workflow_uuid=Subquery(latest_binding.values("run_id")[:1]),
        workflow_status=Subquery(workflow_status),
    )
    statuses = set()
    for key, legacy, workflow, launch, status in outputs.values_list(
        "source_key",
        "orchestration_run__status",
        "workflow_status",
        "workflow_launch__status",
        "status",
    ):
        if workflow is not None:
            statuses.add("completed" if workflow == "succeeded" else workflow)
        elif (key or "").startswith("v2:metric_open_period:"):
            # The output link commits before Seer binds its workflow to the notebook.
            if status == "archived":
                statuses.add("cancelled")
            else:
                statuses.add("failed" if launch == "failed" else "pending")
        elif legacy is not None:
            statuses.add(legacy)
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
