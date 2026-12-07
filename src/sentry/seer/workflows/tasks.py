from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from django.utils import timezone

from sentry.seer.models.workflow import (
    SeerWorkflowExecutionStatus,
    SeerWorkflowRunExecution,
    WorkflowRunError,
)
from sentry.seer.workflows.runs import InvalidWorkflowTransition, SeerWorkflowRunLifecycle
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import seer_tasks

logger = logging.getLogger(__name__)

# How long an execution may stay running before it is failed.
EXECUTION_DEADLINE = timedelta(minutes=90)
# Executions whose run is older than this are no longer looked at.
EXPIRY_LOOKBACK = timedelta(hours=24)
EXPIRY_BATCH_SIZE = 1000


@instrumented_task(
    name="sentry.seer.workflows.tasks.expire_automation_executions",
    namespace=seer_tasks,
    processing_deadline_duration=60,
    silo_mode=SiloMode.CELL,
)
def expire_automation_executions(**kwargs: Any) -> None:
    """Fail the executions of any automation that are still running past the deadline.

    Whatever the execution started keeps running; its later completion is ignored.
    """
    now = timezone.now()
    executions = (
        SeerWorkflowRunExecution.objects.filter(
            status=SeerWorkflowExecutionStatus.RUNNING,
            date_added__lt=now - EXECUTION_DEADLINE,
            # The bound lets the lookup use the runs' date_added index.
            run__date_added__gte=now - EXPIRY_LOOKBACK,
        )
        .select_related("run")
        .order_by("run__date_added", "id")[:EXPIRY_BATCH_SIZE]
    )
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
