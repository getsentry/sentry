import logging
from datetime import UTC, datetime, timedelta

from django.db.models.functions import Now
from snuba_sdk import Column, Condition, Entity, Flags, Function, Limit, Op, Query, Request

from sentry import quotas
from sentry.constants import ALLOWED_FUTURE_DELTA
from sentry.issues.models.issuemergeoperation import (
    IssueMergeOperation,
    IssueUnmergeOperation,
    OperationStatus,
    OperationStep,
)
from sentry.models.grouphash import GroupHash
from sentry.models.project import Project
from sentry.snuba.dataset import Dataset
from sentry.snuba.query_sources import QuerySource
from sentry.snuba.referrer import Referrer
from sentry.utils.dates import epoch
from sentry.utils.snuba import raw_snql_query

logger = logging.getLogger(__name__)
MAX_WAIT_FOR_SNUBA = timedelta(hours=25)


def advance_if_events_moved(operation: IssueMergeOperation | IssueUnmergeOperation) -> bool:
    """Return True when this poll confirms the historical move and advances the row.

    A merge is then complete. An unmerge must still refresh its source issue.

    False can mean the operation is still waiting, needs attention, or has already
    been updated by another worker. Missing sampling results or a move still
    unconfirmed after 25 hours need attention. Snuba query errors propagate and
    leave the operation available for another poll.
    """
    if (
        operation.status != OperationStatus.RUNNING
        or operation.step != OperationStep.WAIT_FOR_SNUBA
        or operation.historical_cutoff is None
    ):
        return False

    if isinstance(operation, IssueMergeOperation):
        status = _merge_poll_status(operation)
    else:
        status = _unmerge_poll_status(operation, operation.historical_cutoff)
    if status == OperationStatus.RUNNING:
        if datetime.now(UTC) < operation.historical_cutoff + MAX_WAIT_FOR_SNUBA:
            return False
        status = OperationStatus.NEEDS_ATTENTION

    moved = status == OperationStatus.COMPLETE
    next_step = OperationStep.WAIT_FOR_SNUBA
    if moved and isinstance(operation, IssueUnmergeOperation):
        status = OperationStatus.RUNNING
        next_step = OperationStep.REFRESH_SOURCE

    updated = (
        type(operation)
        .objects.filter(
            project_id=operation.project_id,
            id=operation.id,
            status=OperationStatus.RUNNING,
            step=OperationStep.WAIT_FOR_SNUBA,
        )
        .update(
            status=status,
            step=next_step,
            # Keep the original command available if the move needs investigation.
            batch_cursor={} if moved else operation.batch_cursor,
            worker_token=None,
            lease_expires_at=None,
            date_updated=Now(),
        )
    )
    if updated and status == OperationStatus.NEEDS_ATTENTION:
        logger.warning(
            "issue_merge.completion_check.needs_attention",
            extra={
                "model": type(operation).__name__,
                "operation_id": operation.id,
                "project_id": operation.project_id,
                "historical_cutoff": operation.historical_cutoff.isoformat(),
            },
        )
    return updated == 1 and moved


def _merge_poll_status(operation: IssueMergeOperation) -> OperationStatus:
    """Treat the merge as complete when each sampled event appears on the destination.

    Before the merge, we sample one retained event per source issue that has one.
    """
    samples_by_source_id = operation.sample_event_ids_by_source
    source_group_ids = operation.source_group_ids
    # None means the source had no retained event to wait for. A missing key means
    # we never got a sampling result for that source, so we cannot verify its move.
    if not source_group_ids or samples_by_source_id.keys() != {
        str(source_id) for source_id in source_group_ids
    }:
        return OperationStatus.NEEDS_ATTENTION

    saved_samples = [sample for sample in samples_by_source_id.values() if sample is not None]
    if not saved_samples:
        return OperationStatus.COMPLETE

    event_ids = sorted(sample["event_id"] for sample in saved_samples)
    days = sorted(
        {
            datetime.fromisoformat(sample["event_day"]).replace(tzinfo=UTC)
            for sample in saved_samples
        }
    )
    found = _count_event_matches(
        operation.project,
        operation.destination_group_id,
        [
            Condition(Column("event_id"), Op.IN, event_ids),
            Condition(Function("toStartOfDay", [Column("timestamp")]), Op.IN, days),
        ],
        limit=len(event_ids),
        distinct=True,
        referrer=Referrer.ISSUES_MERGE_COMPLETION,
    )
    return OperationStatus.COMPLETE if found == len(event_ids) else OperationStatus.RUNNING


def _unmerge_poll_status(operation: IssueUnmergeOperation, cutoff: datetime) -> OperationStatus:
    """The destination can own the selected hashes in Postgres while their events are
    still on the source in Snuba. One matching source event received at or before
    the move's cutoff is enough to keep waiting.
    """
    hashes = sorted(set(operation.group_hashes))
    if not hashes or operation.destination_group_id is None:
        return OperationStatus.RUNNING
    owned_count = GroupHash.objects.filter(
        project_id=operation.project_id, group_id=operation.destination_group_id, hash__in=hashes
    ).count()
    if owned_count != len(hashes):
        return OperationStatus.RUNNING

    has_remaining_events = bool(
        _count_event_matches(
            operation.project,
            operation.source_group_id,
            [
                Condition(Column("primary_hash"), Op.IN, hashes),
                Condition(Column("received"), Op.LTE, cutoff),
            ],
            limit=1,
            referrer=Referrer.ISSUES_UNMERGE_COMPLETION,
        )
    )
    return OperationStatus.RUNNING if has_remaining_events else OperationStatus.COMPLETE


def _count_event_matches(
    project: Project,
    group_id: int,
    conditions: list[Condition],
    *,
    limit: int,
    referrer: Referrer,
    distinct: bool = False,
) -> int:
    now = datetime.now(UTC)
    retention_days = quotas.backend.get_event_retention(organization=project.organization)
    start = now - timedelta(days=retention_days) if retention_days else epoch
    end = now + ALLOWED_FUTURE_DELTA + timedelta(seconds=1)
    event_id = Column("event_id")
    request = Request(
        dataset=Dataset.Events.value,
        app_id="default",
        query=Query(
            match=Entity("events"),
            select=[event_id],
            where=[
                Condition(Column("project_id"), Op.EQ, project.id),
                Condition(Column("timestamp"), Op.GTE, start),
                Condition(Column("timestamp"), Op.LT, end),
                Condition(Column("group_id"), Op.EQ, group_id),
                *conditions,
            ],
            groupby=[event_id] if distinct else None,
            limit=Limit(limit),
        ),
        flags=Flags(consistent=True),
        tenant_ids={"organization_id": project.organization_id},
    )
    result = raw_snql_query(request, referrer=referrer, query_source=QuerySource.SENTRY_BACKEND)
    return len(result["data"])
