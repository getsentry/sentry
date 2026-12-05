import logging
from collections.abc import Iterator
from datetime import timedelta
from functools import partial

from django.core.cache import cache
from django.db import router, transaction
from django.db.models import Count, Model, Q, QuerySet
from django.db.models.functions import Now
from django.utils import timezone

from sentry import options
from sentry.issues.models.issuemergeoperation import (
    REFRESH_READY_TO_CLAIM,
    IssueMergeOperation,
    IssueUnmergeOperation,
    OperationStatus,
)
from sentry.killswitches import killswitch_matches_context
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.tasks.refresh_unmerge_source import refresh_unmerge_source_group_records
from sentry.tasks.run_merge_operation import run_merge_operation
from sentry.tasks.run_unmerge_operation import dispatch_waiting_unmerges, run_unmerge_operation
from sentry.taskworker.namespaces import issues_merge_tasks
from sentry.types.cell import get_local_cell
from sentry.utils import metrics
from sentry.utils.safe import safe_execute

logger = logging.getLogger("sentry.issues.merge_completion")
MAX_WAIT_FOR_SNUBA = timedelta(hours=25)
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
        if recovery_size > 0:
            recover_stalled_operations(kind, model, recovery_size)
        if poll_size <= 0:
            continue
        eligible = WAITING_FOR_SNUBA
        if model is IssueUnmergeOperation and recovery_size <= 0:
            # With recovery enabled, stalled refreshes use the same retry budget as moves.
            eligible |= REFRESH_READY_TO_CLAIM
        waiting = model.objects.filter(eligible).values_list("id", "project_id", "status")
        for operation_id, project_id, status in operation_page(
            waiting, f"issue-merge-poll:before-id:{kind}", poll_size
        ):
            if status == OperationStatus.REFRESHING_SOURCE:
                refresh_unmerge_source_group_records.delay(project_id, operation_id)
            else:
                poll_issue_merge_operation.delay(kind, operation_id, project_id)


def operation_page[T: tuple[object, ...]](
    operations: QuerySet[Model, T], key: str, size: int
) -> Iterator[T]:
    """Page newest first without starving older rows. The first selected field must be the ID."""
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
    # Legacy workers never claimed a lease. Before the first claim (or after a pause),
    # only the resumable workers' saved cursors identify requests safe to dispatch.
    queued_cursor = Q(batch_cursor__has_key="eventstream_state")
    if model is IssueUnmergeOperation:
        queued_cursor |= Q(batch_cursor__has_key="position")
    eligible = Q(historical_cutoff__isnull=True) & (
        (Q(status=OperationStatus.QUEUED) & queued_cursor)
        | Q(status=OperationStatus.MOVING, worker_token__isnull=False, lease_expires_at__lte=Now())
    )
    if model is IssueUnmergeOperation:
        eligible |= REFRESH_READY_TO_CLAIM
    stalled = model.objects.filter(eligible, date_updated__lte=Now() - DISPATCH_GRACE)
    rows = stalled.values_list(
        "id", "project_id", "status", "date_updated", "retries_without_progress", "batch_cursor"
    )
    for operation_id, project_id, status, updated_at, retries, cursor in operation_page(
        rows, f"issue-merge-recovery:before-id:{kind}", size
    ):
        if killswitch_matches_context(f"{kind}.killswitch-projects", {"project_id": project_id}):
            continue

        # Recheck the lease and last update. A worker may have advanced or another
        # maintenance tick may already have dispatched a retry from this cursor.
        unchanged = stalled.filter(id=operation_id, date_updated=updated_at)
        if retries >= MAX_RECOVERY_ATTEMPTS:
            if unchanged.update(
                status=OperationStatus.NEEDS_ATTENTION,
                lease_expires_at=None,
                worker_token=None,
                date_updated=Now(),
            ):
                logger.error(
                    "issue_merge.recovery.exhausted",
                    extra={
                        "kind": kind,
                        "operation_id": operation_id,
                        "project_id": project_id,
                        "status": status,
                        "batch_cursor": {
                            k: v for k, v in cursor.items() if k != "eventstream_state"
                        },
                        "retries_without_progress": retries,
                    },
                )
            continue
        if unchanged.update(retries_without_progress=retries + 1, date_updated=Now()):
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
        if isinstance(operation, IssueUnmergeOperation) and not operation.admitted:
            refresh_unmerge_source_group_records.delay(project_id, operation_id)


def advance_if_events_moved(operation: IssueMergeOperation | IssueUnmergeOperation) -> bool:
    """Return True if this poll advanced the operation after confirming the event move."""
    if operation.status != OperationStatus.WAITING_FOR_SNUBA or operation.historical_cutoff is None:
        return False

    if operation.check_for_snuba_completion():
        if isinstance(operation, IssueUnmergeOperation) and operation.admitted:
            db = router.db_for_write(IssueUnmergeOperation)
            with transaction.atomic(using=db):
                if not operation.on_snuba_completion():
                    return False
                dispatch_waiting_unmerges(operation.project_id, operation.source_group_id)
                transaction.on_commit(
                    partial(
                        safe_execute,
                        refresh_unmerge_source_group_records.delay,
                        operation.project_id,
                        operation.id,
                    ),
                    using=db,
                )
                return True
        return operation.on_snuba_completion()
    if timezone.now() < operation.historical_cutoff + MAX_WAIT_FOR_SNUBA:
        return False

    if operation.update_if_waiting_for_snuba(status=OperationStatus.NEEDS_ATTENTION):
        logger.warning(
            "issue_merge.completion_check.needs_attention",
            extra={
                "model": type(operation).__name__,
                "operation_id": operation.id,
                "project_id": operation.project_id,
                "historical_cutoff": operation.historical_cutoff.isoformat(),
            },
        )
    return False
