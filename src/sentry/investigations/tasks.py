import logging

from django.utils import timezone

from sentry.investigations.models import WorkflowRunEvent
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import seer_tasks

logger = logging.getLogger(__name__)


def enqueue_workflow_run_events(run_id: int) -> None:
    try:
        handle_workflow_run_events.delay(run_id)
    except Exception:
        # The checkpoint is already committed. Leave events pending for a later wake-up.
        logger.exception("investigations.workflow_events.enqueue_failed", extra={"run_id": run_id})


@instrumented_task(
    name="sentry.investigations.tasks.handle_workflow_run_events",
    namespace=seer_tasks,
)
def handle_workflow_run_events(run_id: int) -> None:
    # No downstream consumers yet. Acknowledge all pending events in one statement
    # so duplicate wake-ups don't re-handle them or rewrite their timestamps.
    WorkflowRunEvent.objects.filter(run_id=run_id, handled_at__isnull=True).update(
        handled_at=timezone.now()
    )
