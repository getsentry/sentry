from __future__ import annotations

import logging
from concurrent.futures import Executor
from datetime import timedelta
from typing import Any
from uuid import UUID

from django.utils import timezone

from sentry.investigations.services.workflow_client import forward_workflow_request
from sentry.notebooks.models import NotebookWorkflowRun
from sentry.seer.models.workflow import (
    SeerWorkflowExecutionStatus,
    SeerWorkflowRunExecution,
    WorkflowRunError,
)
from sentry.seer.workflows.runs import InvalidWorkflowTransition, SeerWorkflowRunLifecycle
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import seer_tasks
from sentry.utils.concurrent import ContextPropagatingThreadPoolExecutor
from sentry.viewer_context import Actor, ActorType, ViewerContext, viewer_context_scope

logger = logging.getLogger(__name__)

# How long an execution may stay running before it is failed.
EXECUTION_DEADLINE = timedelta(minutes=90)
# Executions whose run is older than this are no longer looked at.
EXPIRY_LOOKBACK = timedelta(hours=24)
EXPIRY_BATCH_SIZE = 1000
# Concurrent cancel requests to Seer.
CANCEL_WORKERS = 8


@instrumented_task(
    name="sentry.seer.workflows.tasks.expire_automation_executions",
    namespace=seer_tasks,
    processing_deadline_duration=60,
    silo_mode=SiloMode.CELL,
)
def expire_automation_executions(**kwargs: Any) -> None:
    """Fail the executions of any automation that are still running past the deadline.

    Investigations the execution started are cancelled. Anything else it started keeps
    running, and its later completion is ignored.
    """
    now = timezone.now()
    executions = (
        SeerWorkflowRunExecution.objects.filter(
            status=SeerWorkflowExecutionStatus.RUNNING,
            date_added__lt=now - EXECUTION_DEADLINE,
            # The bound lets the lookup use the runs' date_added index.
            run__date_added__gte=now - EXPIRY_LOOKBACK,
        )
        .select_related("run__workflow_config")
        .order_by("run__date_added", "id")[:EXPIRY_BATCH_SIZE]
    )
    # Leaving the block waits for every cancel request to finish.
    with ContextPropagatingThreadPoolExecutor(max_workers=CANCEL_WORKERS) as pool:
        for execution in executions:
            try:
                SeerWorkflowRunLifecycle(
                    run_id=execution.run_id, organization_id=execution.run.organization_id
                ).complete_execution(
                    execution.id,
                    error=WorkflowRunError(
                        code="timed_out", message="The automation did not finish in time."
                    ),
                )
            except InvalidWorkflowTransition:
                logger.info(
                    "seer.workflow.execution_completion_conflict",
                    extra={"execution_id": execution.id},
                )
                continue
            cancel_investigations(execution, pool)


def cancel_investigations(execution: SeerWorkflowRunExecution, pool: Executor) -> None:
    """Ask Seer to stop the investigation workflows the execution started."""
    config = execution.run.workflow_config
    if config is None or config.service_account_id is None:
        return
    organization_id = execution.run.organization_id
    run_ids = NotebookWorkflowRun.objects.filter(
        organization_id=organization_id,
        notebook__workflow_output_links__execution=execution,
    ).values_list("run_id", flat=True)
    # The automation's service account owns its workflow runs, so it sends the cancel.
    viewer = ViewerContext(
        organization_id=organization_id,
        actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=config.service_account_id),
    )
    for run_id in run_ids:
        pool.submit(cancel_workflow_run, run_id, viewer=viewer, execution_id=execution.id)


def cancel_workflow_run(run_id: UUID, *, viewer: ViewerContext, execution_id: int) -> None:
    try:
        with viewer_context_scope(viewer):
            response = forward_workflow_request(
                "POST", f"/runs/{run_id}/commands", operation="commands", data={"command": "cancel"}
            )
    except Exception:
        # The pool drops exceptions, so record them here.
        logger.exception(
            "seer.workflow.investigation_cancel_error",
            extra={"execution_id": execution_id, "workflow_run_id": str(run_id)},
        )
        return
    if response.status_code >= 400:
        logger.warning(
            "seer.workflow.investigation_cancel_failed",
            extra={
                "execution_id": execution_id,
                "workflow_run_id": str(run_id),
                "status": response.status_code,
            },
        )
