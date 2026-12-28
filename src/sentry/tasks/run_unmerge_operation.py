import logging
from datetime import timedelta
from functools import partial
from time import monotonic
from typing import Any
from uuid import UUID

from django.db.models import F
from django.utils import timezone
from taskbroker_client.state import current_task

from sentry import eventstream
from sentry.issues.action_log import ActionSource, action_context_scope
from sentry.issues.merge_logging import log_operation
from sentry.issues.merge_tracking import IssueMoveError, get_group_for_move
from sentry.issues.models.issuemergeoperation import (
    IssueUnmergeOperation,
    OperationFailureReason,
    OperationStatus,
    StaleOperationBatch,
    release_claim,
    release_claim_with_failure,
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
from sentry.utils.snuba import raw_query

LEASE = timedelta(minutes=10)
MAX_EVENTS = 100
_TASK_KEY = "run_unmerge_operation"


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
        selected_columns=[
            "timestamp",
            "event_id",
            "primary_hash",
            "platform",
            "tags.key",
            "tags.value",
        ],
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
            log_operation(operation, "issue_unmerge.paused", reason="project_killswitch")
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
        if release_claim(operation, token):
            log_operation(operation, "issue_unmerge.paused", reason="project_killswitch")
        return
    log_operation(operation, "issue_unmerge.worker_started", stage="move")
    with action_context_scope(ActionSource.SYSTEM):
        try:
            more = apply_unmerge_batch(operation, token)
        except StaleOperationBatch:
            return
        except IssueMoveError as exc:
            if release_claim_with_failure(operation, token, failure_reason=exc.reason):
                log_operation(
                    operation,
                    "issue_unmerge.needs_attention",
                    level=logging.WARNING,
                    reason=exc.reason,
                )
            return
        if more:
            run_unmerge_operation.delay(project_id, operation_id, str(token))
            if task:
                mark_spawned(_TASK_KEY, task.id)


def apply_unmerge_batch(operation: IssueUnmergeOperation, token: UUID) -> bool:
    """Return whether the worker should dispatch another local batch."""
    started = monotonic()
    cursor = operation.batch_cursor
    advance = partial(operation.apply_batch, worker_token=token, lease_duration=LEASE)
    project_id = operation.project_id
    hashes = operation.group_hashes
    source = get_group_for_move(
        Group.objects.select_related("project").filter(
            project_id=project_id, id=operation.source_group_id
        ),
        OperationFailureReason.SOURCE_MISSING,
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
                    status=OperationStatus.NEEDS_ATTENTION,
                    failure_reason=OperationFailureReason.DESTINATION_MISSING,
                    worker_token=None,
                    lease_expires_at=None,
                )
                log_operation(
                    operation,
                    "issue_unmerge.destination_missing",
                    level=logging.WARNING,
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
        log_operation(operation, "issue_unmerge.hashes_moved", fingerprint_count=len(hashes))
        return True

    # One event supplies the destination's initial fields. Copying starts from the
    # beginning once the destination and its hashes have committed.
    events, position = read_batch(
        operation, source, cursor.get("position"), limit=1 if creating_destination else MAX_EVENTS
    )
    caches = get_caches()
    if creating_destination:
        if not events:
            if release_claim_with_failure(
                operation, token, failure_reason=OperationFailureReason.NO_MATCHING_EVENTS
            ):
                log_operation(
                    operation,
                    "issue_unmerge.needs_attention",
                    level=logging.WARNING,
                    reason=OperationFailureReason.NO_MATCHING_EVENTS,
                )
            return False
        if not events[0].data:
            # No destination or hash locks exist yet. When this lease expires,
            # maintenance can retry the initial lookup with its usual retry limit.
            log_operation(
                operation,
                "issue_unmerge.destination_event_payload_missing",
                event_id=events[0].event_id,
            )
            return False
        fields = get_group_creation_attributes(caches, source, events)
        # The first batch will count this event after the destination commits.
        fields["times_seen"] = 0
        short_id = project.next_short_id()
        with advance() as locked:
            if locked.destination_group_id is not None:
                raise StaleOperationBatch(operation.id)
            # Two unmerges must take turns checking which fingerprints will stay on the source.
            get_group_for_move(
                Group.objects.select_for_update(no_key=True)
                .filter(project_id=project_id, id=source.id)
                .values_list("id", flat=True),
                OperationFailureReason.SOURCE_MISSING,
            )
            if (
                not GroupHash.objects.filter(
                    project_id=project_id, group_id=source.id, state=GroupHash.State.UNLOCKED
                )
                .exclude(hash__in=hashes)
                .exists()
            ):
                raise IssueMoveError(OperationFailureReason.NO_UNLOCKED_FINGERPRINT_WOULD_REMAIN)
            if not lock_hashes(project_id, source.id, hashes, require_all=True):
                raise IssueMoveError(OperationFailureReason.SELECTED_FINGERPRINTS_UNAVAILABLE)
            destination = Group.objects.create(project=project, short_id=short_id, **fields)
            locked.update(destination_group_id=destination.id)
        log_operation(
            operation, "issue_unmerge.destination_created", destination_group_id=destination.id
        )
        return True

    if events:
        # Save the newest source event for each fingerprint we encounter. Some
        # selected fingerprints have no events left in retention.
        samples = cursor.get("samples_by_hash", {}).copy()
        for event in events:
            fingerprint = event._snuba_data["primary_hash"]
            if fingerprint not in samples:
                samples[fingerprint] = {
                    "event_id": event.event_id,
                    "event_day": event.datetime.date().isoformat(),
                }
        with advance(next_cursor={**cursor, "position": position, "samples_by_hash": samples}):
            destination = get_group_for_move(
                destination_groups.select_for_update(), OperationFailureReason.DESTINATION_MISSING
            )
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
        log_operation(
            operation,
            "issue_unmerge.batch_complete",
            events_processed=len(events),
            position=position,
            duration_ms=round((monotonic() - started) * 1000),
        )
        return True

    # Keep the samples and original command together so polling can continue
    # even if the worker is interrupted during the send.
    state = cursor["eventstream_state"]
    waiting_cursor = {
        "eventstream_state": state,
        "samples_by_hash": cursor.get("samples_by_hash", {}),
    }
    with advance(next_cursor=waiting_cursor if state else None) as locked:
        destination_id = get_group_for_move(
            destination_groups.select_for_update().values_list("id", flat=True),
            OperationFailureReason.DESTINATION_MISSING,
        )
        publish_destination_first_seen(project, [destination_id])
        unlock_hashes(project_id, hashes)
        if not state:
            locked.update(
                status=OperationStatus.NEEDS_ATTENTION,
                failure_reason=OperationFailureReason.END_UNMERGE_INPUTS_MISSING,
                worker_token=None,
                lease_expires_at=None,
            )
            log_operation(
                operation,
                "issue_unmerge.eventstream_state_missing",
                level=logging.WARNING,
            )
            return False
        cutoff = timezone.now()
        locked.update(
            status=OperationStatus.WAITING_FOR_SNUBA,
            historical_cutoff=cutoff,
            worker_token=None,
            lease_expires_at=None,
        )
    log_operation(
        operation,
        "issue_unmerge.waiting_for_snuba",
        historical_cutoff=cutoff.isoformat(),
        transaction_id=state.get("transaction_id"),
    )
    eventstream.backend.end_unmerge(state, cutoff=cutoff)
    return False
