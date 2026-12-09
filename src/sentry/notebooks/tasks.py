from __future__ import annotations

from sentry.notebooks.models import NotebookBlockExecution
from sentry.notebooks.services import mark_block_execution_dispatch_failed
from sentry.notebooks.telemetry import record_execution_failed
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import seer_tasks


@instrumented_task(
    name="sentry.tasks.seer.investigation.dispatch_investigation_execution",
    namespace=seer_tasks,
)
def dispatch_notebook_execution(execution_id: int) -> None:
    execution = (
        NotebookBlockExecution.objects.select_related("block__notebook__organization")
        .filter(id=execution_id)
        .get_or_none()
    )
    if execution is not None and mark_block_execution_dispatch_failed(execution):
        execution.refresh_from_db(fields=["completed_at"])
        record_execution_failed(execution, reason="dispatch_failed", seer_run_id=None)
