from datetime import timedelta

from django.core.cache import cache
from django.db.models import Count, Q
from django.utils import timezone

from sentry import options
from sentry.issues.merge_completion import complete_if_events_moved
from sentry.issues.models.issuemergeoperation import (
    IssueMergeOperation,
    IssueUnmergeOperation,
    OperationStatus,
)
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import issues_merge_tasks
from sentry.types.cell import get_local_cell
from sentry.utils import metrics

OPERATION_MODELS: dict[str, type[IssueMergeOperation] | type[IssueUnmergeOperation]] = {
    "merge": IssueMergeOperation,
    "unmerge": IssueUnmergeOperation,
}
WAITING_FOR_SNUBA = Q(
    status=OperationStatus.WAITING_FOR_SNUBA,
    historical_cutoff__isnull=False,
)


def record_operation_counts(
    model: type[IssueMergeOperation] | type[IssueUnmergeOperation], kind: str, cell: str
) -> None:
    counts = dict(model.objects.values_list("status").annotate(total=Count("*")))
    waiting = counts.get(OperationStatus.WAITING_FOR_SNUBA, 0)
    # Preserve the dashboard’s running total across all active stages.
    totals = {
        "queued": counts.get(OperationStatus.QUEUED, 0),
        "running": counts.get(OperationStatus.MOVING, 0) + waiting,
        "complete": counts.get(OperationStatus.COMPLETE, 0),
        "needs_attention": counts.get(OperationStatus.NEEDS_ATTENTION, 0),
    }

    # Emit zero when the last operation leaves a status so the graph drops back to zero.
    tags = {"kind": kind, "cell": cell}
    for status, count in totals.items():
        metrics.gauge(
            "issue_merge.operations",
            count,
            tags={**tags, "status": status},
            sample_rate=1.0,
        )
    metrics.gauge("issue_merge.operations.waiting_for_snuba", waiting, tags=tags, sample_rate=1.0)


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

    cell = get_local_cell().name
    for kind, model in OPERATION_MODELS.items():
        record_operation_counts(model, kind, cell)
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

    if complete_if_events_moved(operation):
        metrics.timing(
            "issue_merge.completion_check.time_to_completion",
            (timezone.now() - operation.historical_cutoff).total_seconds(),
            tags={"kind": kind},
            sample_rate=1.0,
        )
