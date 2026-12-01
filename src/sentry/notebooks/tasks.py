from __future__ import annotations

from taskbroker_client.retry import Retry
from taskbroker_client.state import current_task
from taskbroker_client.worker.workerchild import ProcessingDeadlineExceeded

from sentry.notebooks.agent import (
    build_title_context,
    fail_title_generation,
    pending_titles,
    save_generated_title,
    validate_title_metadata,
)
from sentry.notebooks.models import NotebookBlockExecution, NotebookStatus
from sentry.notebooks.services import mark_block_execution_dispatch_failed
from sentry.notebooks.telemetry import record_execution_failed
from sentry.seer.oneshot import run_oneshot
from sentry.seer.seer_setup import has_seer_access
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import seer_tasks
from sentry.viewer_context import Actor, ActorType, ViewerContext, viewer_context_scope


class InvalidTitleMetadata(Exception):
    pass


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


@instrumented_task(
    name="sentry.notebooks.tasks.generate_notebook_title",
    namespace=seer_tasks,
    processing_deadline_duration=60,
    retry=Retry(times=2, delay=30, on=(Exception, ProcessingDeadlineExceeded)),
)
def generate_notebook_title(notebook_id: int) -> None:
    try:
        notebook = pending_titles(notebook_id).select_related("organization").first()
        if notebook is None:
            return
        if notebook.status != NotebookStatus.ACTIVE or not has_seer_access(notebook.organization):
            fail_title_generation(notebook_id, reason="unavailable")
            return
        with viewer_context_scope(
            ViewerContext(
                actor=Actor(type=ActorType.SYSTEM), organization_id=notebook.organization_id
            )
        ):
            result = run_oneshot(
                "notebook_metadata",
                {"context": build_title_context(notebook)},
                notebook.organization,
                timeout=30,
            )
        metadata = validate_title_metadata(result)
        if metadata is None:
            raise InvalidTitleMetadata
        save_generated_title(notebook_id, metadata)
    except (Exception, ProcessingDeadlineExceeded) as error:
        task = current_task()
        if task is None or not task.retries_remaining:
            fail_title_generation(
                notebook_id,
                reason=(
                    "invalid_result"
                    if isinstance(error, InvalidTitleMetadata)
                    else "seer_execution_failed"
                ),
            )
        raise
