from __future__ import annotations

import logging
from functools import partial

from django.db import router, transaction
from django.db.models import OuterRef, Subquery
from django.db.models.functions import Coalesce

from sentry.investigations.models import InvestigationOrchestrationStatus, WorkflowRun
from sentry.notebooks.models import NotebookWorkflowRun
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


def finish_execution_if_outputs_done(
    execution: SeerWorkflowRunExecution, *, organization_id: int
) -> None:
    bindings = NotebookWorkflowRun.objects.filter(notebook_id=OuterRef("notebook_id"))
    # Follow the run active when the output was linked, or its first run if still unbound.
    # A later user recheck on the same notebook belongs to a different workflow execution.
    links = (
        SeerWorkflowOutputLink.objects.filter(
            execution=execution, notebook__organization_id=organization_id
        )
        .alias(
            workflow_uuid=Coalesce(
                Subquery(
                    bindings.filter(date_added__lte=OuterRef("date_added"))
                    .order_by("-id")
                    .values("run_id")[:1]
                ),
                Subquery(bindings.order_by("id").values("run_id")[:1]),
            ),
        )
        .annotate(
            workflow=Subquery(
                WorkflowRun.objects.filter(
                    organization_id=organization_id, uuid=OuterRef("workflow_uuid")
                ).values("checkpoint__status")[:1]
            )
        )
    )
    statuses = set()
    for workflow, legacy, key, archived, launch in links.values_list(
        "workflow",
        "notebook__orchestration_run__status",
        "notebook__source_key",
        "notebook__status",
        "notebook__workflow_launch__status",
    ):
        if workflow:
            statuses.add("completed" if workflow == "succeeded" else workflow)
        elif (key or "").startswith("v2:metric_open_period:"):
            statuses.add("cancelled" if archived == "archived" else launch or "pending")
        elif legacy:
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


def finish_executions_for_workflow_run(run: WorkflowRun) -> None:
    """Once the investigation workflow run's terminal checkpoint commits, complete the
    automation executions that output its notebook. A failure here is logged and leaves the
    checkpoint saved.
    """
    transaction.on_commit(
        partial(_finish_executions, run), using=router.db_for_write(SeerWorkflowRunExecution)
    )


def _finish_executions(run: WorkflowRun) -> None:
    status = run.checkpoint["status"]
    notebook_id = run.checkpoint.get("notebook_id")
    log_extra = {
        "organization_id": run.organization_id,
        "workflow_run_id": str(run.uuid),
        "notebook_id": notebook_id,
    }
    if notebook_id is None:
        return
    error = None
    if status == "failed":
        error = WorkflowRunError(
            code="investigation_failed", message="The investigation failed to complete."
        )
    elif status == "cancelled":
        error = WorkflowRunError(
            code="investigation_cancelled", message="The investigation was cancelled."
        )
    try:
        executions = SeerWorkflowRunExecution.objects.filter(
            run__organization_id=run.organization_id,
            status=SeerWorkflowExecutionStatus.RUNNING,
            output_links__notebook_id=notebook_id,
        )
        for execution in executions:
            try:
                SeerWorkflowRunLifecycle(
                    run_id=execution.run_id, organization_id=run.organization_id
                ).complete_execution(execution.id, error=error)
            except InvalidWorkflowTransition:
                logger.info(
                    "seer.workflow.execution_completion_conflict",
                    extra={**log_extra, "execution_id": execution.id},
                )
    except Exception:
        logger.exception("seer.workflow.finish_executions_failed", extra=log_extra)
