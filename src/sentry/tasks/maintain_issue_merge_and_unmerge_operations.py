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
        # Start with the newest operations, then work back to older ones even as new ones arrive.
        key = f"issue-merge-poll:before-id:{kind}"
        before_id = cache.get(key)
        waiting = model.objects.filter(WAITING_FOR_SNUBA)
        if before_id is not None:
            waiting = waiting.filter(id__lt=before_id)
        rows = list(waiting.order_by("-id").values_list("id", "project_id")[: batch_size + 1])
        batch = rows[:batch_size]
        for operation_id, project_id in batch:
            poll_issue_merge_operation.delay(kind, operation_id, project_id)

        if len(rows) > batch_size:
            cache.set(key, batch[-1][0], timeout=86400)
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
    operation = (
        OPERATION_MODELS[kind]
        .objects.select_related("project__organization")
        .get_or_none(WAITING_FOR_SNUBA, id=operation_id, project_id=project_id)
    )
    if operation is None or operation.historical_cutoff is None:
        return

    status = complete_if_events_moved(operation)
    if status == OperationStatus.COMPLETE:
        metrics.timing(
            "issue_merge.completion_check.time_to_completion",
            (timezone.now() - operation.historical_cutoff).total_seconds(),
            tags={"kind": kind},
            sample_rate=1.0,
        )
    elif status == OperationStatus.RUNNING:
        metrics.incr("issue_merge.completion_check.running", tags={"kind": kind}, sample_rate=1.0)
