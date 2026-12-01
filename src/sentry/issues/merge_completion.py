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


def complete_if_events_moved(
    operation: IssueMergeOperation | IssueUnmergeOperation,
) -> OperationStatus | None:
    """Return RUNNING while waiting, or COMPLETE or NEEDS_ATTENTION if this poll set it.

    Return None if the operation is no longer waiting or another poll finished it first.
    Query errors propagate and leave the operation available for another poll.
    """
    if (
        operation.status != OperationStatus.RUNNING
        or operation.step != OperationStep.WAIT_FOR_SNUBA
        or operation.historical_cutoff is None
    ):
        return None

    if isinstance(operation, IssueMergeOperation):
        status = _merge_poll_status(operation)
    else:
        status = _unmerge_poll_status(operation, operation.historical_cutoff)
    if status == OperationStatus.RUNNING:
        if datetime.now(UTC) < operation.historical_cutoff + MAX_WAIT_FOR_SNUBA:
            return OperationStatus.RUNNING
        status = OperationStatus.NEEDS_ATTENTION

    updated = (
        type(operation)
        .objects.filter(
            project_id=operation.project_id,
            id=operation.id,
            status=OperationStatus.RUNNING,
            step=OperationStep.WAIT_FOR_SNUBA,
        )
        .update(status=status, date_updated=Now())
    )
    if not updated:
        return None
    if status == OperationStatus.NEEDS_ATTENTION:
        logger.warning(
            "issue_merge.completion_check.needs_attention",
            extra={
                "model": type(operation).__name__,
                "operation_id": operation.id,
                "project_id": operation.project_id,
                "historical_cutoff": operation.historical_cutoff.isoformat(),
            },
        )
    return status


def _merge_poll_status(operation: IssueMergeOperation) -> OperationStatus:
    samples = operation.sample_event_ids_by_source
    sources = operation.source_group_ids
    if not sources or samples.keys() != {str(source) for source in sources}:
        # Without a sampling result for each source, we can't tell whether the merge has finished.
        return OperationStatus.NEEDS_ATTENTION

    nonempty = [sample for sample in samples.values() if sample is not None]
    if not nonempty:
        return OperationStatus.COMPLETE

    event_ids = sorted(sample["event_id"] for sample in nonempty)
    days = sorted(
        {datetime.fromisoformat(sample["event_day"]).replace(tzinfo=UTC) for sample in nonempty}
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
    hashes = sorted(set(operation.group_hashes))
    if not hashes or operation.destination_group_id is None:
        return OperationStatus.RUNNING
    owned_count = GroupHash.objects.filter(
        project_id=operation.project_id, group_id=operation.destination_group_id, hash__in=hashes
    ).count()
    if owned_count != len(hashes):
        return OperationStatus.RUNNING

    remaining = _count_event_matches(
        operation.project,
        operation.source_group_id,
        [
            Condition(Column("primary_hash"), Op.IN, hashes),
            Condition(Column("received"), Op.LTE, cutoff),
        ],
        limit=1,
        referrer=Referrer.ISSUES_UNMERGE_COMPLETION,
    )
    return OperationStatus.RUNNING if remaining else OperationStatus.COMPLETE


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
