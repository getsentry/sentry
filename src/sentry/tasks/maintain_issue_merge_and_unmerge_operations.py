from datetime import timedelta

from django.core.cache import cache
from django.db.models import Q
from django.utils import timezone

from sentry import options
from sentry.issues.merge_completion import complete_if_events_moved
from sentry.issues.models.issuemergeoperation import (
    IssueMergeOperation,
    IssueUnmergeOperation,
    OperationStatus,
    OperationStep,
)
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import issues_merge_tasks
from sentry.utils import metrics

OPERATION_MODELS: dict[str, type[IssueMergeOperation] | type[IssueUnmergeOperation]] = {
    "merge": IssueMergeOperation,
    "unmerge": IssueUnmergeOperation,
}
WAITING_FOR_SNUBA = Q(
    status=OperationStatus.RUNNING,
    step=OperationStep.WAIT_FOR_SNUBA,
    historical_cutoff__isnull=False,
)


@instrumented_task(
    name="sentry.tasks.maintain_issue_merge_and_unmerge_operations",
    namespace=issues_merge_tasks,
    silo_mode=SiloMode.CELL,
    expires=timedelta(minutes=5),
    processing_deadline_duration=60,
)
def maintain_issue_merge_and_unmerge_operations() -> None:
    batch_size = options.get("issues.merge-completion.poll-batch-size")
    if batch_size <= 0:
        return

    for kind, model in OPERATION_MODELS.items():
        # Walk toward older IDs so new arrivals cannot extend a sweep indefinitely.
        # Losing this cursor only repeats checks; the operation row holds their result.
        key = f"issue-merge-poll:before-id:{kind}"
        before_id = cache.get(key)
        waiting = model.objects.filter(WAITING_FOR_SNUBA)
        if before_id is not None:
            waiting = waiting.filter(id__lt=before_id)
        rows = list(waiting.order_by("-id").values_list("id", "project_id")[: batch_size + 1])
        for operation_id, project_id in rows[:batch_size]:
            poll_issue_merge_operation.delay(kind, operation_id, project_id)

        if len(rows) > batch_size:
            cache.set(key, rows[batch_size - 1][0], timeout=86400)
        elif before_id is not None:
            cache.delete(key)


@instrumented_task(
    name="sentry.tasks.poll_issue_merge_operation",
    namespace=issues_merge_tasks,
    silo_mode=SiloMode.CELL,
    expires=timedelta(minutes=5),
    processing_deadline_duration=90,
)
def poll_issue_merge_operation(kind: str, operation_id: int, project_id: int) -> None:
    operation = OPERATION_MODELS[kind].objects.get_or_none(
        WAITING_FOR_SNUBA, id=operation_id, project_id=project_id
    )
    if operation is None or operation.historical_cutoff is None:
        return

    with metrics.timer(
        "issue_merge.completion_check.duration", tags={"kind": kind}, sample_rate=1.0
    ) as tags:
        if complete_if_events_moved(operation):
            tags["outcome"] = "complete"
            metrics.timing(
                "issue_merge.completion_check.time_to_completion",
                (timezone.now() - operation.historical_cutoff).total_seconds(),
                tags={"kind": kind},
                sample_rate=1.0,
            )
        else:
            tags["outcome"] = "inconclusive"
