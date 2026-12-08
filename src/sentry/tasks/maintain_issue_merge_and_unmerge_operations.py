import logging
from datetime import timedelta

from django.core.cache import cache
from django.db.models import Count, Q
from django.utils import timezone

from sentry import options
from sentry.issues.merge_logging import log_operation, log_worker_errors
from sentry.issues.models.issuemergeoperation import (
    REFRESH_READY_TO_CLAIM,
    IssueMergeOperation,
    IssueUnmergeOperation,
    OperationStatus,
)
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.tasks.refresh_unmerge_source import refresh_unmerge_source_group_records
from sentry.taskworker.namespaces import issues_merge_tasks
from sentry.types.cell import get_local_cell
from sentry.utils import metrics

MAX_WAIT_FOR_SNUBA = timedelta(hours=25)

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
    # Emit zero when the last operation leaves a status so the graph drops back to zero.
    tags = {"kind": kind, "cell": cell}
    for status in OperationStatus:
        metrics.gauge(
            "issue_merge.operations",
            counts.get(status, 0),
            tags={**tags, "status": status.value},
            sample_rate=1.0,
        )
    metrics.gauge(
        "issue_merge.operations.waiting_for_snuba",
        counts.get(OperationStatus.WAITING_FOR_SNUBA, 0),
        tags=tags,
        sample_rate=1.0,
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
            waiting.order_by("-id").values_list("id", "project_id", "status")[: batch_size + 1]
        )
        batch = rows[:batch_size]
        for operation_id, project_id, status in batch:
            if status == OperationStatus.REFRESHING_SOURCE:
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

    with log_worker_errors(operation, "wait_for_snuba"):
        if advance_if_events_moved(operation):
            # This timer measures the historical event move. An unmerge still has to refresh its source.
            metrics.timing(
                "issue_merge.completion_check.time_to_completion",
                (timezone.now() - operation.historical_cutoff).total_seconds(),
                tags={"kind": kind},
                sample_rate=1.0,
            )
            if isinstance(operation, IssueUnmergeOperation):
                refresh_unmerge_source_group_records.delay(project_id, operation_id)


def advance_if_events_moved(operation: IssueMergeOperation | IssueUnmergeOperation) -> bool:
    """Return True if this poll advanced the operation after confirming the event move."""
    if operation.status != OperationStatus.WAITING_FOR_SNUBA or operation.historical_cutoff is None:
        return False

    if operation.check_for_snuba_completion():
        if not operation.on_snuba_completion():
            return False
        status = (
            OperationStatus.COMPLETE
            if isinstance(operation, IssueMergeOperation)
            else OperationStatus.REFRESHING_SOURCE
        )
        log_operation(
            operation,
            "issue_move.snuba_confirmed",
            status=status,
            historical_cutoff=operation.historical_cutoff.isoformat(),
        )
        return True
    if timezone.now() < operation.historical_cutoff + MAX_WAIT_FOR_SNUBA:
        return False

    if operation.update_if_waiting_for_snuba(status=OperationStatus.NEEDS_ATTENTION):
        log_operation(
            operation,
            "issue_move.needs_attention",
            level=logging.WARNING,
            reason="snuba_timeout",
            historical_cutoff=operation.historical_cutoff.isoformat(),
        )
    return False
