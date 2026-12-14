import logging
from datetime import timedelta
from time import monotonic
from uuid import UUID

from django.utils import timezone
from taskbroker_client.state import current_task

from sentry import eventstream
from sentry.db.models.fields.bounded import I32_MAX
from sentry.inbox.issue_merge import merge_issue_inbox_items
from sentry.issues.derived.processing import invalidate_group_derived_data
from sentry.issues.merge_logging import log_operation
from sentry.issues.merge_tracking import IssueMoveError, get_group_for_move, get_merge_samples
from sentry.issues.models.issuemergeoperation import (
    IssueMergeOperation,
    OperationFailureReason,
    OperationStatus,
    StaleOperationBatch,
    release_claim,
    release_claim_with_failure,
)
from sentry.killswitches import killswitch_matches_context
from sentry.models.group import Group
from sentry.models.grouphash import GroupHash
from sentry.models.groupredirect import GroupRedirect
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task, track_group_async_operation
from sentry.tasks.merge import delete_logger, next_merge_object_batch
from sentry.tasks.post_process import fetch_buffered_group_stats
from sentry.taskworker.namespaces import issues_merge_tasks
from sentry.taskworker.selfchain_idempotency import already_spawned, mark_spawned
from sentry.utils import metrics

LEASE = timedelta(minutes=10)
_TASK_KEY = "run_merge_operation"


@instrumented_task(
    name="sentry.tasks.run_merge_operation",
    namespace=issues_merge_tasks,
    processing_deadline_duration=300,
    silo_mode=SiloMode.CELL,
)
@track_group_async_operation
def run_merge_operation(
    project_id: int, operation_id: int, worker_token: str | None = None
) -> bool:
    """Return False when this task marks the merge as needing attention."""
    task = current_task()
    if task and already_spawned(_TASK_KEY, task.id):
        metrics.incr("taskworker.selfchain.duplicate_skipped", tags={"task": _TASK_KEY})
        return True

    operation = IssueMergeOperation.objects.get_or_none(
        project_id=project_id,
        id=operation_id,
        status__in=(OperationStatus.QUEUED, OperationStatus.MOVING),
        # The legacy worker's tracking rows don't carry the input to end_merge.
        batch_cursor__has_key="eventstream_state",
    )
    if operation is None:
        return True
    if killswitch_matches_context("merge.killswitch-projects", {"project_id": project_id}):
        if worker_token is None or release_claim(operation, UUID(worker_token)):
            log_operation(operation, "issue_merge.paused", reason="project_killswitch")
        return True

    if worker_token is None:
        token = operation.claim(lease_duration=LEASE)
        if token is None:
            return True
        operation.refresh_from_db()
        if operation.status != OperationStatus.MOVING:
            return True
    else:
        token = UUID(worker_token)
        if not operation.renew_move_lease(token, LEASE):
            return True
    log_operation(operation, "issue_merge.worker_started", stage="move")
    try:
        if operation.batch_cursor.get("source_index") == len(operation.source_group_ids):
            return send_end_merge(operation, token)
        apply_merge_batch(operation, token)
    except StaleOperationBatch:
        return True
    except IssueMoveError as exc:
        marked_failed = release_claim_with_failure(operation, token, failure_reason=exc.reason)
        if marked_failed:
            log_operation(
                operation,
                "issue_merge.needs_attention",
                level=logging.WARNING,
                reason=exc.reason,
            )
        return not marked_failed
    run_merge_operation.delay(project_id, operation_id, str(token))
    if task:
        mark_spawned(_TASK_KEY, task.id)
    return True


def send_end_merge(operation: IssueMergeOperation, token: UUID) -> bool:
    state = operation.batch_cursor["eventstream_state"]
    invalidate_group_derived_data(operation.destination_group_id)
    # Save the cutoff before sending so the poller can check the same move even if
    # the worker dies before it learns whether the send succeeded.
    with operation.apply_batch(
        worker_token=token, next_cursor={"eventstream_state": state}, lease_duration=LEASE
    ) as locked:
        cutoff = timezone.now()
        locked.update(
            status=OperationStatus.WAITING_FOR_SNUBA,
            historical_cutoff=cutoff,
            worker_token=None,
            lease_expires_at=None,
        )
    log_operation(
        operation,
        "issue_merge.waiting_for_snuba",
        historical_cutoff=cutoff.isoformat(),
        transaction_id=state.get("transaction_id"),
    )
    if eventstream.backend.end_merge(state, cutoff=cutoff) is None:
        # This backend does not issue a historical move.
        marked_failed = operation.update_if_waiting_for_snuba(
            status=OperationStatus.NEEDS_ATTENTION,
            failure_reason=OperationFailureReason.END_MERGE_UNSUPPORTED,
        )
        if marked_failed:
            log_operation(
                operation,
                "issue_merge.needs_attention",
                level=logging.WARNING,
                reason=OperationFailureReason.END_MERGE_UNSUPPORTED,
            )
        return not marked_failed
    return True


def apply_merge_batch(operation: IssueMergeOperation, token: UUID) -> None:
    """Sample all sources, move one batch of related rows, or finish the current source.

    Finishing a source commits its redirect, deletion, and survivor counts with the cursor.
    Related rows on other databases can commit earlier. A retry selects only rows
    that still point to the source.
    """
    started = monotonic()
    cursor = operation.batch_cursor
    eventstream_state = cursor["eventstream_state"]
    project_id = operation.project_id
    if not operation.sample_event_ids_by_source:
        samples = get_merge_samples(project_id, operation.source_group_ids)
        if len(samples) != len(operation.source_group_ids):
            raise IssueMoveError(OperationFailureReason.SOURCE_MISSING)
        with operation.apply_batch(
            worker_token=token, lease_duration=LEASE, next_cursor={**cursor, "source_index": 0}
        ) as locked_operation:
            locked_operation.update(sample_event_ids_by_source=samples)
        log_operation(
            operation,
            "issue_merge.sources_sampled",
            duration_ms=round((monotonic() - started) * 1000),
        )
        metrics.incr("merge.started")
        return

    source_index = cursor["source_index"]
    source_id = operation.source_group_ids[source_index]
    groups = Group.objects.filter(project_id=project_id).select_related("project")
    source = get_group_for_move(groups.filter(id=source_id), OperationFailureReason.SOURCE_MISSING)
    destination = get_group_for_move(
        groups.filter(id=operation.destination_group_id), OperationFailureReason.DESTINATION_MISSING
    )
    batch = next_merge_object_batch(source, destination)
    if batch:
        with operation.apply_batch(
            worker_token=token, lease_duration=LEASE, next_cursor={**cursor, **batch.position}
        ):
            batch.move(destination, eventstream_state.get("transaction_id"))
        log_operation(
            operation,
            "issue_merge.batch_complete",
            rows_processed=len(batch.objects),
            **batch.position,
            duration_ms=round((monotonic() - started) * 1000),
        )
        return

    next_cursor = {"eventstream_state": eventstream_state, "source_index": source_index + 1}
    with operation.apply_batch(worker_token=token, lease_duration=LEASE, next_cursor=next_cursor):
        # Reload both issues under lock so overlapping contributions use the survivor's
        # latest counts and dates. Deleting the source commits with the cursor advance.
        locked_groups = groups.select_for_update(of=("self",))
        source = get_group_for_move(
            locked_groups.filter(id=source_id), OperationFailureReason.SOURCE_MISSING
        )
        destination = get_group_for_move(
            locked_groups.filter(id=destination.id), OperationFailureReason.DESTINATION_MISSING
        )
        # Ingestion can attach a fingerprint between the last batch scan and this lock.
        GroupHash.objects.filter(project_id=project_id, group=source).update(group=destination)
        fetch_buffered_group_stats(source)
        destination.update(
            first_seen=min(destination.first_seen, source.first_seen),
            last_seen=max(destination.last_seen, source.last_seen),
            times_seen=min(I32_MAX, destination.times_seen + source.times_seen_with_pending),
            num_comments=min(I32_MAX, (destination.num_comments or 0) + (source.num_comments or 0)),
        )
        merge_issue_inbox_items(source, destination)
        GroupRedirect.create_for_group(source, destination)
        source.delete()
    log_operation(
        operation,
        "issue_merge.source_merged",
        transaction_id=eventstream_state.get("transaction_id"),
    )
    delete_logger.info(
        "object.delete.executed",
        extra={
            "object_id": source_id,
            "transaction_id": eventstream_state.get("transaction_id"),
            "model": Group.__name__,
        },
    )
