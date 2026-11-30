from datetime import UTC, datetime, timedelta

from django.db.models.functions import Now
from snuba_sdk import Column, Condition, Entity, Flags, Limit, Op, Query, Request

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
from sentry.utils.dates import outside_retention_with_modified_start
from sentry.utils.snuba import raw_snql_query


def complete_if_events_moved(operation: IssueMergeOperation | IssueUnmergeOperation) -> bool:
    """Return True only when this check marks a waiting operation complete.

    Query errors propagate so the caller can distinguish a failed check from a
    move still in progress. Either leaves the operation available for another poll.
    """
    if (
        operation.status != OperationStatus.RUNNING
        or operation.step != OperationStep.WAIT_FOR_SNUBA
        or operation.historical_cutoff is None
    ):
        return False

    if isinstance(operation, IssueMergeOperation):
        moved = _merge_is_visible(operation, operation.historical_cutoff)
    else:
        moved = _unmerge_is_visible(operation, operation.historical_cutoff)

    if not moved:
        return False
    updated = (
        type(operation)
        .objects.filter(
            project_id=operation.project_id,
            id=operation.id,
            status=OperationStatus.RUNNING,
            step=OperationStep.WAIT_FOR_SNUBA,
        )
        .update(status=OperationStatus.COMPLETE, date_updated=Now())
    )
    return updated == 1


def _merge_is_visible(operation: IssueMergeOperation, cutoff: datetime) -> bool:
    samples = operation.sample_event_ids_by_source
    sources = operation.source_group_ids
    if not sources or samples.keys() != {str(source) for source in sources}:
        return False

    empty_sources = [source for source in sources if samples[str(source)] is None]
    expected = {sample for sample in samples.values() if sample is not None}
    if len(expected) + len(empty_sources) != len(sources):
        return False
    if expected:
        found = _matching_event_ids(
            operation.project,
            [operation.destination_group_id],
            [Condition(Column("event_id"), Op.IN, sorted(expected))],
            limit=len(expected),
            distinct=True,
            referrer=Referrer.ISSUES_MERGE_COMPLETION,
        )
        if found != expected:
            return False

    # An event can arrive between the sample lookup and end_merge. Check all empty
    # sources together for any retained event covered by the command.
    if empty_sources:
        remaining = _matching_event_ids(
            operation.project,
            empty_sources,
            [Condition(Column("received"), Op.LTE, cutoff)],
            limit=1,
            referrer=Referrer.ISSUES_MERGE_COMPLETION,
        )
        return not remaining
    return True


def _unmerge_is_visible(operation: IssueUnmergeOperation, cutoff: datetime) -> bool:
    hashes = set(operation.group_hashes)
    if not hashes or operation.destination_group_id is None:
        return False
    owned_count = GroupHash.objects.filter(
        project_id=operation.project_id, group_id=operation.destination_group_id, hash__in=hashes
    ).count()
    if owned_count != len(hashes):
        return False

    remaining = _matching_event_ids(
        operation.project,
        [operation.source_group_id],
        [
            Condition(Column("primary_hash"), Op.IN, sorted(hashes)),
            Condition(Column("received"), Op.LTE, cutoff),
        ],
        limit=1,
        referrer=Referrer.ISSUES_UNMERGE_COMPLETION,
    )
    return not remaining


def _matching_event_ids(
    project: Project,
    group_ids: list[int],
    conditions: list[Condition],
    *,
    limit: int,
    referrer: Referrer,
    distinct: bool = False,
) -> set[str]:
    now = datetime.now(UTC)
    _, start = outside_retention_with_modified_start(
        datetime(1970, 1, 1, tzinfo=UTC), now, project.organization
    )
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
                Condition(Column("group_id"), Op.IN, group_ids),
                *conditions,
            ],
            groupby=[event_id] if distinct else None,
            limit=Limit(limit),
        ),
        flags=Flags(consistent=True),
        tenant_ids={"organization_id": project.organization_id},
    )
    rows = raw_snql_query(request, referrer=referrer, query_source=QuerySource.SENTRY_BACKEND)[
        "data"
    ]
    return {row["event_id"].replace("-", "") for row in rows}
