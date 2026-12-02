from datetime import timedelta
from functools import partial
from uuid import UUID

from django.utils import timezone

from sentry import eventstream
from sentry.db.models.fields.bounded import I32_MAX
from sentry.issues.derived.processing import invalidate_group_derived_data
from sentry.issues.merge_tracking import get_merge_samples, record_local_move_completion
from sentry.issues.models.issuemergeoperation import (
    IssueMergeOperation,
    MergePhase,
    OperationStatus,
    OperationStep,
    StaleOperationBatch,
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
from sentry.utils import metrics

LEASE = timedelta(minutes=10)


@instrumented_task(
    name="sentry.tasks.run_merge_operation",
    namespace=issues_merge_tasks,
    processing_deadline_duration=300,
    silo_mode=SiloMode.CELL,
)
@track_group_async_operation
def run_merge_operation(
    project_id: int, operation_id: int, worker_token: str | None = None
) -> None:
    operation = IssueMergeOperation.objects.get_or_none(
        project_id=project_id,
        id=operation_id,
        is_resumable=True,
        step=OperationStep.MOVE,
        status__in=(OperationStatus.QUEUED, OperationStatus.RUNNING),
    )
    if operation is None or operation.batch_cursor["phase"] == MergePhase.SENDING_END_MERGE:
        return
    paused = killswitch_matches_context("merge.killswitch-projects", {"project_id": project_id})
    if worker_token is None:
        if paused:
            return
        token = operation.claim(lease_duration=LEASE)
        if token is None:
            return
        operation.refresh_from_db()
        if (
            operation.step != OperationStep.MOVE
            or operation.batch_cursor["phase"] == MergePhase.SENDING_END_MERGE
        ):
            return
    else:
        token = UUID(worker_token)
        if operation.worker_token != token:
            return
    if paused:
        operation.release_claim(token, OperationStatus.QUEUED)
        return
    try:
        more = apply_merge_batch(operation, token)
    except StaleOperationBatch:
        return
    except Group.DoesNotExist:
        operation.release_claim(token, OperationStatus.NEEDS_ATTENTION)
        return
    if more:
        run_merge_operation.delay(project_id, operation_id, str(token))


def apply_merge_batch(operation: IssueMergeOperation, token: UUID) -> bool:
    """Apply one batch and return whether another local task is needed."""
    cursor = operation.batch_cursor
    phase = MergePhase(cursor["phase"])
    state = cursor["eventstream_state"]
    advance = partial(
        operation.apply_batch, worker_token=token, expected_cursor=cursor, lease_duration=LEASE
    )
    project_id = operation.project_id
    if phase == MergePhase.SAMPLE_EVENTS:
        samples = get_merge_samples(project_id, operation.source_group_ids)
        if len(samples) != len(operation.source_group_ids):
            raise Group.DoesNotExist("A merge source disappeared before sampling")
        with advance(
            next_cursor={**cursor, "phase": MergePhase.MOVE_SOURCES, "source_index": 0}
        ) as locked:
            locked.update(sample_event_ids_by_source=samples)
        metrics.incr("merge.started")
        return True

    if phase == MergePhase.SEND_END_MERGE:
        cutoff = operation.historical_cutoff
        assert cutoff is not None
        invalidate_group_derived_data(operation.destination_group_id)
        # After this commit, a replacement worker cannot tell whether Snuba received the command.
        with advance(next_cursor={**cursor, "phase": MergePhase.SENDING_END_MERGE}):
            pass
        confirmed_cutoff = None
        try:
            confirmed_cutoff = eventstream.backend.end_merge(state, cutoff=cutoff)
        finally:
            record_local_move_completion(
                IssueMergeOperation,
                project_id,
                operation.id,
                confirmed_cutoff,
                batch_cursor={},
                worker_token=None,
                lease_expires_at=None,
            )
        return False

    assert phase == MergePhase.MOVE_SOURCES
    index = cursor["source_index"]
    groups = Group.objects.filter(project_id=project_id).select_related("project")
    source = groups.get(id=operation.source_group_ids[index])
    destination = groups.get(id=operation.destination_group_id)
    batch = next_merge_object_batch(source, destination)
    if batch:
        with advance(next_cursor={**cursor, **batch.position}):
            batch.move(destination, state.get("transaction_id"))
        return True

    last_source = index + 1 == len(operation.source_group_ids)
    next_cursor = (
        {"phase": MergePhase.SEND_END_MERGE, "eventstream_state": state}
        if last_source
        else {
            "phase": MergePhase.MOVE_SOURCES,
            "eventstream_state": state,
            "source_index": index + 1,
        }
    )
    with advance(next_cursor=next_cursor) as locked:
        # Reload both issues under lock so overlapping contributions use the survivor's
        # latest counts and dates. Deleting the source commits with the cursor advance.
        locked_groups = groups.select_for_update(of=("self",))
        source = locked_groups.get(id=source.id)
        destination = locked_groups.get(id=destination.id)
        # Ingestion can attach a fingerprint between the last batch scan and this lock.
        GroupHash.objects.filter(project_id=project_id, group=source).update(group=destination)
        fetch_buffered_group_stats(source)
        destination.update(
            first_seen=min(destination.first_seen, source.first_seen),
            last_seen=max(destination.last_seen, source.last_seen),
            times_seen=min(I32_MAX, destination.times_seen + source.times_seen_with_pending),
            num_comments=min(I32_MAX, (destination.num_comments or 0) + (source.num_comments or 0)),
        )
        GroupRedirect.create_for_group(source, destination)
        source.delete()
        if last_source:
            locked.update(historical_cutoff=timezone.now())
    delete_logger.info(
        "object.delete.executed",
        extra={
            "object_id": operation.source_group_ids[index],
            "transaction_id": state.get("transaction_id"),
            "model": Group.__name__,
        },
    )
    return True
