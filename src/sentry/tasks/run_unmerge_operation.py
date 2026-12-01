from datetime import timedelta
from functools import partial
from typing import Any
from uuid import UUID

from django.db.models import F
from django.db.models.functions import Now

from sentry import eventstream, similarity
from sentry.issues.action_log import ActionSource, action_context_scope
from sentry.issues.merge_tracking import record_end_send
from sentry.issues.models.issuemergeoperation import (
    IssueUnmergeOperation,
    OperationStatus,
    OperationStep,
    StaleOperationBatch,
)
from sentry.killswitches import killswitch_matches_context
from sentry.models.group import Group
from sentry.seer.similarity.utils import project_uses_seer_similarity
from sentry.services.eventstore.models import Event, GroupEvent
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.tasks.unmerge import (
    get_caches,
    get_group_backfill_attributes,
    get_group_creation_attributes,
    lock_hashes,
    move_event_records,
    move_hashes_and_record_activity,
    publish_destination_first_seen,
    repair_group_environment_data,
    repair_group_release_data,
    unlock_hashes,
)
from sentry.taskworker.namespaces import issues_merge_tasks
from sentry.unmerge import PrimaryHashUnmergeReplacement
from sentry.utils.query import TaskBulkQueryState
from sentry.utils.snuba import raw_query

LEASE = timedelta(minutes=10)
MAX_EVENTS = 100


def read_batch(
    operation: IssueUnmergeOperation,
    source: Group,
    position: TaskBulkQueryState | None,
) -> tuple[list[GroupEvent], TaskBulkQueryState | None]:
    # Only the first event is needed to create the destination. No event-owned records
    # may move until that destination ID has committed on the operation row.
    conditions: list[list[Any] | tuple[str, str, Any]] = [
        ["primary_hash", "IN", operation.group_hashes]
    ]
    if position:
        timestamp = position["timestamp"]
        conditions.extend(
            [
                ["timestamp", "<=", timestamp],
                [["timestamp", "<", timestamp], ["event_id", "<", position["event_id"]]],
            ]
        )
    refs = raw_query(
        filter_keys={"project_id": [operation.project_id], "group_id": [source.id]},
        selected_columns=["timestamp", "event_id", "platform", "tags.key", "tags.value"],
        orderby=["-timestamp", "-event_id"],
        conditions=conditions,
        limit=1 if operation.destination_group_id is None else MAX_EVENTS,
        referrer="unmerge",
        tenant_ids={"organization_id": source.project.organization_id},
    )["data"]
    events: list[GroupEvent] = []
    for ref in refs:
        # Backfill uses indexed tags and timestamps. Only creating the destination
        # or indexing similarity needs to load a full crash payload from nodestore.
        data = Event(project_id=operation.project_id, event_id=ref["event_id"]).data
        events.append(
            GroupEvent(
                project_id=operation.project_id,
                event_id=ref["event_id"],
                group=source,
                data=data,
                snuba_data=ref,
            )
        )
    if refs:
        position = {"timestamp": refs[-1]["timestamp"], "event_id": refs[-1]["event_id"]}
    return events, position


@instrumented_task(
    name="sentry.tasks.run_unmerge_operation",
    namespace=issues_merge_tasks,
    processing_deadline_duration=300,
    silo_mode=SiloMode.CELL,
)
def run_unmerge_operation(
    project_id: int, operation_id: int, worker_token: str | None = None
) -> None:
    operation = IssueUnmergeOperation.objects.get_or_none(
        project_id=project_id,
        id=operation_id,
        is_resumable=True,
        step=OperationStep.MOVE,
        status__in=(OperationStatus.QUEUED, OperationStatus.RUNNING),
    )
    if operation is None or operation.batch_cursor.get("phase") == "end":
        return
    paused = killswitch_matches_context("unmerge.killswitch-projects", {"project_id": project_id})
    if worker_token is None:
        if paused:
            return
        token = operation.claim(lease_duration=LEASE)
        if token is None:
            return
        # The previous owner may have committed a batch between our read and the claim.
        operation.refresh_from_db()
        if operation.step != OperationStep.MOVE or operation.batch_cursor.get("phase") == "end":
            return
    else:
        token = UUID(worker_token)
        if operation.worker_token != token:
            return
    if paused:
        # Keep the hashes locked and the cursor intact for the next worker.
        release_unmerge_claim(operation, token, OperationStatus.QUEUED)
        return
    with action_context_scope(ActionSource.SYSTEM):
        try:
            more = apply_unmerge_batch(operation, token)
        except StaleOperationBatch:
            return
        except Group.DoesNotExist:
            # A deleted issue cannot be restored by replaying this batch. Keep its cursor for repair.
            release_unmerge_claim(operation, token, OperationStatus.NEEDS_ATTENTION)
            return
    if more:
        run_unmerge_operation.delay(project_id, operation_id, str(token))


def release_unmerge_claim(
    operation: IssueUnmergeOperation, token: UUID, status: OperationStatus
) -> None:
    IssueUnmergeOperation.objects.filter(
        project_id=operation.project_id,
        id=operation.id,
        status=OperationStatus.RUNNING,
        step=OperationStep.MOVE,
        worker_token=token,
        lease_expires_at__gt=Now(),
        batch_cursor=operation.batch_cursor,
    ).update(status=status, worker_token=None, lease_expires_at=None, date_updated=Now())


def apply_unmerge_batch(operation: IssueUnmergeOperation, token: UUID) -> bool:
    """Return whether the worker should dispatch another local batch."""
    cursor = operation.batch_cursor
    advance = partial(
        operation.apply_batch, worker_token=token, expected_cursor=cursor, lease_duration=LEASE
    )
    project_id = operation.project_id
    hashes = operation.group_hashes
    if not cursor:
        with advance(next_cursor={"phase": "scan"}) as locked:
            if not lock_hashes(project_id, operation.source_group_id, hashes, require_all=True):
                locked.update(status=OperationStatus.NEEDS_ATTENTION)
                return False
        return True

    source = Group.objects.select_related("project").get(
        project_id=project_id, id=operation.source_group_id
    )
    project = source.project
    destination_groups = Group.objects.filter(
        project_id=project_id, id=operation.destination_group_id
    )
    if cursor["phase"] == "start":
        destination = destination_groups.get()
        replacement = PrimaryHashUnmergeReplacement(hashes)
        # Snuba ignores start_unmerge. A retry here can send another start, but only the
        # state committed with the hash move is used to send the historical end_unmerge.
        state = replacement.start_snuba_replacement(project, source.id, destination.id)
        with advance(next_cursor={"phase": "scan", "eventstream_state": state}):
            move_hashes_and_record_activity(
                project,
                source.id,
                destination.id,
                operation.actor_id,
                replacement,
                hashes,
            )
        return True

    events, position = read_batch(operation, source, cursor.get("position"))
    caches = get_caches()
    if events and operation.destination_group_id is None:
        fields = get_group_creation_attributes(caches, source, events)
        # The first batch will count this event after the destination commits.
        fields["times_seen"] = 0
        short_id = project.next_short_id()
        with advance(next_cursor={"phase": "start"}) as locked:
            destination = Group.objects.create(project=project, short_id=short_id, **fields)
            locked.update(destination_group_id=destination.id)
        return True

    if events:
        with advance(next_cursor={**cursor, "position": position}):
            destination = destination_groups.select_for_update().get()
            for event in events:
                event.group = destination
            # Attachments and reports use a different database. Replaying these assignments
            # after a rollback always writes the same, already committed destination ID.
            move_event_records(project_id, destination.id, [event.event_id for event in events])
            fields = get_group_backfill_attributes(caches, destination, events)
            fields["times_seen"] = F("times_seen") + len(events)
            destination.update(**fields)
            repair_group_environment_data(caches, project, events)
            repair_group_release_data(caches, project, events)
        if not project_uses_seer_similarity(project):
            # Similarity may load the full event body. Release each event before loading another.
            events.reverse()
            while events:
                similarity.record(project, [events.pop()])
        return True

    state = cursor.get("eventstream_state")
    with advance(next_cursor={**cursor, "phase": "end"}) as locked:
        if operation.destination_group_id is not None:
            destination_id = (
                destination_groups.select_for_update().values_list("id", flat=True).get()
            )
            publish_destination_first_seen(project, [destination_id])
        unlock_hashes(project_id, hashes)
        if not state:
            locked.update(status=OperationStatus.NEEDS_ATTENTION)
            return False
    # Once this boundary commits, redelivery must not issue a second end command.
    # A worker lost during the send leaves the saved state available for investigation.
    cutoff = None
    try:
        cutoff = eventstream.backend.end_unmerge(state)
    finally:
        record_end_send(
            IssueUnmergeOperation,
            project_id,
            operation.id,
            cutoff,
            batch_cursor={},
            worker_token=None,
            lease_expires_at=None,
        )
    return False
