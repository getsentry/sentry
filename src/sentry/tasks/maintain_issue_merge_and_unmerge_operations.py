import logging
from collections.abc import Iterator
from datetime import timedelta

from django.core.cache import cache
from django.db.models import Count, Model, Q, QuerySet
from django.db.models.functions import Now
from django.utils import timezone

from sentry import options
from sentry.issues.merge_logging import log_operation
from sentry.issues.models.issuemergeoperation import (
    REFRESH_READY_TO_CLAIM,
    IssueMergeOperation,
    IssueUnmergeOperation,
    OperationFailureReason,
    OperationStatus,
)
from sentry.killswitches import killswitch_matches_context
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.tasks.refresh_unmerge_source import refresh_unmerge_source_group_records
from sentry.tasks.run_merge_operation import run_merge_operation
from sentry.tasks.run_unmerge_operation import run_unmerge_operation
from sentry.taskworker.namespaces import issues_merge_tasks
from sentry.types.cell import get_local_cell
from sentry.utils import metrics

logger = logging.getLogger(__name__)

MERGE_SNUBA_TIMEOUT = timedelta(hours=25)
# Unmerges without samples wait for Snuba to remove old rows during partition optimization.
UNMERGE_SNUBA_TIMEOUT = timedelta(hours=72)
# Give a dispatched task time to start before counting another missed delivery.
DISPATCH_GRACE = timedelta(minutes=10)
MAX_RECOVERY_ATTEMPTS = 3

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
    poll_size = options.get("issues.merge-completion.poll-batch-size")
    recovery_size = options.get("issues.merge-recovery.batch-size")
    if poll_size <= 0 and recovery_size <= 0:
        return

    cell = get_local_cell().name
    for kind, model in OPERATION_MODELS.items():
        record_operation_counts(model, kind, cell)
        recover_stalled_operations(kind, model, recovery_size)
        waiting = model.objects.filter(WAITING_FOR_SNUBA).values_list("id", "project_id")
        for operation_id, project_id in operation_page(
            waiting, f"issue-merge-poll:before-id:{kind}", poll_size
        ):
            poll_issue_merge_operation.delay(kind, operation_id, project_id)


def operation_page[T: tuple[object, ...]](
    operations: QuerySet[Model, T], key: str, size: int
) -> Iterator[T]:
    """Yield up to `size` eligible operations in descending ID order.

    If another page remains, cache the last yielded ID so the next run starts
    below it. This gives older operations a turn even when newer ones are still
    eligible. After the last page, the next run starts from the newest ID again.

    The first field in each row must be the operation ID used for pagination.
    """
    if size <= 0:
        return
    before_id = cache.get(key)
    if before_id is not None:
        operations = operations.filter(id__lt=before_id)
    rows = list(operations.order_by("-id")[: size + 1])
    yield from rows[:size]
    if len(rows) > size:
        cache.set(key, rows[size - 1][0], timeout=86400)
    elif before_id is not None:
        cache.delete(key)


def recover_stalled_operations(
    kind: str, model: type[IssueMergeOperation] | type[IssueUnmergeOperation], size: int
) -> None:
    eligible = Q(status=OperationStatus.QUEUED) | Q(
        status=OperationStatus.MOVING, lease_expires_at__lte=Now()
    )
    if model is IssueUnmergeOperation:
        eligible |= REFRESH_READY_TO_CLAIM
    stalled = model.objects.filter(eligible, date_updated__lte=Now() - DISPATCH_GRACE)
    rows = stalled.values_list(
        "id", "project_id", "status", "retries_without_progress", "batch_cursor", "lease_expires_at"
    )
    for operation_id, project_id, status, retries, cursor, lease_expires_at in operation_page(
        rows, f"issue-merge-recovery:before-id:{kind}", size
    ):
        if killswitch_matches_context(f"{kind}.killswitch-projects", {"project_id": project_id}):
            continue

        # The worker may have renewed its lease or committed a batch since the scan.
        # Only retry or mark it as needing attention if the row is still stalled.
        still_stalled = stalled.filter(
            id=operation_id, status=status, retries_without_progress=retries
        )
        fields = {
            "kind": kind,
            "operation_id": operation_id,
            "project_id": project_id,
            "status": status,
            "batch_cursor": {
                k: cursor[k]
                for k in ("source_index", "model", "last_object_id", "position")
                if k in cursor
            },
            "lease_expires_at": lease_expires_at.isoformat() if lease_expires_at else None,
        }
        if retries >= MAX_RECOVERY_ATTEMPTS:
            if still_stalled.update(
                status=OperationStatus.NEEDS_ATTENTION,
                failure_reason=(
                    OperationFailureReason.SOURCE_REFRESH_RETRIES_EXHAUSTED
                    if status == OperationStatus.REFRESHING_SOURCE
                    else OperationFailureReason.MOVE_RETRIES_EXHAUSTED
                ),
                lease_expires_at=None,
                worker_token=None,
                date_updated=Now(),
            ):
                logger.error(
                    "issue_merge.needs_attention"
                    if kind == "merge"
                    else "issue_unmerge.needs_attention",
                    extra={
                        **fields,
                        "reason": "retries_exhausted",
                        "retries_without_progress": retries,
                    },
                )
            continue
        # Record the attempt before dispatch so a missed delivery also counts.
        if not still_stalled.update(retries_without_progress=retries + 1, date_updated=Now()):
            continue
        logger.info(
            "issue_merge.recovery_retry_requested"
            if kind == "merge"
            else "issue_unmerge.recovery_retry_requested",
            extra={**fields, "retries_without_progress": retries + 1},
        )
        if status == OperationStatus.REFRESHING_SOURCE:
            refresh_unmerge_source_group_records.delay(project_id, operation_id)
        elif model is IssueMergeOperation:
            run_merge_operation.delay(project_id, operation_id)
        else:
            run_unmerge_operation.delay(project_id, operation_id)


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
            refresh_unmerge_source_group_records.delay(project_id, operation_id)


def advance_if_events_moved(operation: IssueMergeOperation | IssueUnmergeOperation) -> bool:
    """Return True if this poll advanced the operation after confirming the event move."""
    if operation.status != OperationStatus.WAITING_FOR_SNUBA or operation.historical_cutoff is None:
        return False

    is_merge = isinstance(operation, IssueMergeOperation)
    check = operation.check_for_snuba_completion()
    if check.complete:
        if not operation.on_snuba_completion():
            return False
        status = OperationStatus.COMPLETE if is_merge else OperationStatus.REFRESHING_SOURCE
        log_operation(
            operation,
            "issue_merge.snuba_confirmed" if is_merge else "issue_unmerge.snuba_confirmed",
            status=status,
            historical_cutoff=operation.historical_cutoff.isoformat(),
        )
        return True
    timeout = MERGE_SNUBA_TIMEOUT if is_merge else UNMERGE_SNUBA_TIMEOUT
    if timezone.now() < operation.historical_cutoff + timeout:
        return False

    if operation.update_if_waiting_for_snuba(
        status=OperationStatus.NEEDS_ATTENTION,
        failure_reason=OperationFailureReason.SNUBA_MOVE_CONFIRMATION_TIMED_OUT,
    ):
        log_operation(
            operation,
            "issue_merge.needs_attention" if is_merge else "issue_unmerge.needs_attention",
            level=logging.WARNING,
            reason=OperationFailureReason.SNUBA_MOVE_CONFIRMATION_TIMED_OUT,
            missing_event_ids=check.missing_event_ids,
            remaining_source_event_id=check.remaining_source_event_id,
            historical_cutoff=operation.historical_cutoff.isoformat(),
        )
    return False
