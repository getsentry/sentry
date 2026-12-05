import logging
from datetime import timedelta
from functools import partial
from typing import Any
from uuid import UUID

from django.db import router, transaction
from django.db.models import F
from django.utils import timezone
from taskbroker_client.state import current_task

from sentry import eventstream, options
from sentry.issues.action_log import ActionSource, action_context_scope
from sentry.issues.merge_admission import take_unmerge_slots
from sentry.issues.models.issuemergeoperation import (
    IssueUnmergeOperation,
    OperationStatus,
    StaleOperationBatch,
    release_claim,
)
from sentry.killswitches import killswitch_matches_context
from sentry.models.group import Group
from sentry.models.grouphash import GroupHash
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
from sentry.taskworker.selfchain_idempotency import already_spawned, mark_spawned
from sentry.unmerge import PrimaryHashUnmergeReplacement
from sentry.utils import metrics
from sentry.utils.query import TaskBulkQueryState
from sentry.utils.safe import safe_execute
from sentry.utils.snuba import raw_query

logger = logging.getLogger(__name__)

LEASE = timedelta(minutes=10)
MAX_EVENTS = 100
_TASK_KEY = "run_unmerge_operation"


class UnmergeHashesUnavailable(Exception):
    """The operation could not lock its full selection on the source issue."""


def dispatch_waiting_unmerges(project_id: int, source_id: int) -> None:
    db = router.db_for_write(Group)
    with transaction.atomic(using=db):
        # The same source lock serializes admission and promotion into the available slots.
        Group.objects.select_for_update().filter(project_id=project_id, pk=source_id).exists()
        for operation_id in take_unmerge_slots(project_id, source_id):
            transaction.on_commit(
                partial(safe_execute, run_unmerge_operation.delay, project_id, operation_id),
                using=db,
            )


def read_batch(
    operation: IssueUnmergeOperation,
    source: Group,
    position: TaskBulkQueryState | None,
    *,
    limit: int,
) -> tuple[list[GroupEvent], TaskBulkQueryState | None]:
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
        limit=limit,
        referrer="unmerge",
        tenant_ids={"organization_id": source.project.organization_id},
    )["data"]
    events: list[GroupEvent] = []
    for ref in refs:
        # Backfill uses indexed tags and timestamps. Only creating the destination
        # needs to load a full crash payload from nodestore.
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
    task = current_task()
    if task and already_spawned(_TASK_KEY, task.id):
        metrics.incr("taskworker.selfchain.duplicate_skipped", tags={"task": _TASK_KEY})
        return

    operation = IssueUnmergeOperation.objects.get_or_none(
        project_id=project_id,
        id=operation_id,
        status__in=(OperationStatus.QUEUED, OperationStatus.MOVING),
    )
    if operation is None:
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
        if operation.status != OperationStatus.MOVING:
            return
    else:
        token = UUID(worker_token)
        if not operation.renew_move_lease(token, LEASE):
            return
    if paused:
        # Keep the hashes locked and the cursor intact for the next worker.
        release_claim(operation, token, OperationStatus.QUEUED)
        return
    with action_context_scope(ActionSource.SYSTEM):
        try:
            more = apply_unmerge_batch(operation, token)
        except StaleOperationBatch:
            return
        except (Group.DoesNotExist, UnmergeHashesUnavailable):
            if operation.admitted and operation.destination_group_id is None:
                with transaction.atomic(using=router.db_for_write(Group)):
                    if release_claim(operation, token, OperationStatus.UNABLE_TO_START):
                        dispatch_waiting_unmerges(project_id, operation.source_group_id)
            else:
                release_claim(operation, token, OperationStatus.NEEDS_ATTENTION)
            return
    if more:
        run_unmerge_operation.delay(project_id, operation_id, str(token))
        if task:
            mark_spawned(_TASK_KEY, task.id)


def apply_unmerge_batch(operation: IssueUnmergeOperation, token: UUID) -> bool:
    """Return whether the worker should dispatch another local batch."""
    cursor = operation.batch_cursor
    advance = partial(operation.apply_batch, worker_token=token, lease_duration=LEASE)
    project_id = operation.project_id
    hashes = operation.group_hashes
    source = Group.objects.select_related("project").get(
        project_id=project_id, id=operation.source_group_id
    )
    project = source.project
    destination_groups = Group.objects.filter(
        project_id=project_id, id=operation.destination_group_id
    )
    destination_id = operation.destination_group_id
    creating_destination = destination_id is None
    if destination_id is not None and "eventstream_state" not in cursor:
        replacement = PrimaryHashUnmergeReplacement(hashes)
        # Snuba ignores start_unmerge. A retry here can send another start, but only the
        # state committed with the hash move is used to send the historical end_unmerge.
        state = None
        if destination_groups.exists():
            state = replacement.start_snuba_replacement(project, source.id, destination_id)
        with advance() as locked:
            if not destination_groups.select_for_update().exists():
                # Creating the destination locked these hashes on the source. The cursor
                # still precedes the hash move, so they can be released without an end_unmerge.
                GroupHash.objects.filter(
                    project_id=project_id,
                    group_id=source.id,
                    hash__in=hashes,
                    state=GroupHash.State.LOCKED_IN_MIGRATION,
                ).update(state=GroupHash.State.UNLOCKED)
                locked.update(
                    status=OperationStatus.NEEDS_ATTENTION, worker_token=None, lease_expires_at=None
                )
                return False
            move_hashes_and_record_activity(
                project,
                source.id,
                destination_id,
                operation.actor_id,
                replacement,
                hashes,
            )
            locked.batch_cursor = {"eventstream_state": state}
        return True

    # One event supplies the destination's initial fields. Copying starts from the
    # beginning once the destination and its hashes have committed.
    events, position = read_batch(
        operation, source, cursor.get("position"), limit=1 if creating_destination else MAX_EVENTS
    )
    caches = get_caches()
    if creating_destination:
        if not events:
            if operation.admitted:
                raise UnmergeHashesUnavailable
            release_claim(operation, token, OperationStatus.NEEDS_ATTENTION)
            return False
        if not events[0].data:
            logger.warning(
                "unmerge.destination_event_payload_missing",
                extra={
                    "project_id": project_id,
                    "source_group_id": source.id,
                    "operation_id": operation.id,
                    "event_id": events[0].event_id,
                },
            )
            # No destination or locks exist yet. Let the lease expire so recovery
            # can repeat the lookup within its normal retry budget.
            if options.get("issues.merge-recovery.batch-size") <= 0:
                release_claim(operation, token, OperationStatus.NEEDS_ATTENTION)
            return False
        fields = get_group_creation_attributes(caches, source, events)
        # The first batch will count this event after the destination commits.
        fields["times_seen"] = 0
        short_id = project.next_short_id()
        with advance() as locked:
            if locked.destination_group_id is not None:
                raise StaleOperationBatch(operation.id)
            if operation.admitted:
                # Recheck under the source lock in case its remaining hashes changed in the queue.
                Group.objects.select_for_update().get(project_id=project_id, pk=source.id)
                if (
                    not GroupHash.objects.filter(
                        project_id=project_id, group_id=source.id, state=GroupHash.State.UNLOCKED
                    )
                    .exclude(hash__in=hashes)
                    .exists()
                ):
                    raise UnmergeHashesUnavailable
            if not lock_hashes(project_id, source.id, hashes, require_all=True):
                raise UnmergeHashesUnavailable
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
            fields["last_seen"] = max(destination.last_seen, events[0].datetime)
            destination.update(**fields)
            repair_group_environment_data(caches, project, events)
            repair_group_release_data(caches, project, events)
        return True

    # Commit the local work before sending. If the worker is interrupted on either
    # side of the send, the poller can still check the same hashes and cutoff.
    state = cursor["eventstream_state"]
    with advance(next_cursor={} if state else None) as locked:
        destination_id = destination_groups.select_for_update().values_list("id", flat=True).get()
        publish_destination_first_seen(project, [destination_id])
        unlock_hashes(project_id, hashes)
        if not state:
            locked.update(
                status=OperationStatus.NEEDS_ATTENTION, worker_token=None, lease_expires_at=None
            )
            return False
        cutoff = timezone.now()
        locked.update(
            status=OperationStatus.WAITING_FOR_SNUBA,
            historical_cutoff=cutoff,
            worker_token=None,
            lease_expires_at=None,
        )
    eventstream.backend.end_unmerge(state, cutoff=cutoff)
    return False
