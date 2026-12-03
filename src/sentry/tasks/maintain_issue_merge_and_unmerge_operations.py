from collections import Counter
from datetime import timedelta

from django.core.cache import cache
from django.db.models import Count, Q
from django.db.models.functions import Now
from django.utils import timezone

from sentry import options
from sentry.issues.merge_completion import advance_if_events_moved
from sentry.issues.models.issuemergeoperation import (
    REFRESH_READY_TO_CLAIM,
    IssueMergeOperation,
    IssueUnmergeOperation,
    MergePhase,
    OperationStatus,
    OperationStep,
)
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.tasks.refresh_unmerge_source import refresh_unmerge_source_group_records
from sentry.taskworker.namespaces import issues_merge_tasks
from sentry.types.cell import get_local_cell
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


def record_operation_counts(
    model: type[IssueMergeOperation] | type[IssueUnmergeOperation], kind: str, cell: str
) -> None:
    totals: Counter[str] = Counter()
    waiting = 0
    for status, step, count in model.objects.values_list("status", "step").annotate(
        total=Count("*")
    ):
        totals[status] += count
        if status == OperationStatus.RUNNING and step == OperationStep.WAIT_FOR_SNUBA:
            waiting = count

    # Emit zero when the last operation leaves a status so the graph drops back to zero.
    tags = {"kind": kind, "cell": cell}
    for status in OperationStatus:
        metrics.gauge(
            "issue_merge.operations",
            totals[status],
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

    # A merge worker lost during the final send may already have published the historical move.
    IssueMergeOperation.objects.filter(
        status=OperationStatus.RUNNING,
        step=OperationStep.MOVE,
        batch_cursor__phase=MergePhase.SENDING_END_MERGE,
        lease_expires_at__lte=Now(),
    ).update(
        status=OperationStatus.NEEDS_ATTENTION,
        worker_token=None,
        lease_expires_at=None,
        date_updated=Now(),
    )

    cell = get_local_cell().name
    for kind, model in OPERATION_MODELS.items():
        record_operation_counts(model, kind, cell)
        # Start with the newest operations, then work back to older ones even as new ones arrive.
        key = f"issue-merge-poll:before-id:{kind}"
        before_id = cache.get(key)
        eligible = WAITING_FOR_SNUBA
        if model is IssueUnmergeOperation:
            eligible |= REFRESH_READY_TO_CLAIM
        waiting = model.objects.filter(eligible)
        if before_id is not None:
            waiting = waiting.filter(id__lt=before_id)
        rows = list(
            waiting.order_by("-id").values_list("id", "project_id", "step")[: batch_size + 1]
        )
        batch = rows[:batch_size]
        for operation_id, project_id, step in batch:
            if step == OperationStep.REFRESH_SOURCE:
                refresh_unmerge_source_group_records.delay(project_id, operation_id)
            else:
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

    if advance_if_events_moved(operation):
        # This timer measures the historical event move. An unmerge still has to refresh its source.
        metrics.timing(
            "issue_merge.completion_check.time_to_completion",
            (timezone.now() - operation.historical_cutoff).total_seconds(),
            tags={"kind": kind},
            sample_rate=1.0,
        )
        if isinstance(operation, IssueUnmergeOperation):
            refresh_unmerge_source_group_records.delay(project_id, operation.id)
