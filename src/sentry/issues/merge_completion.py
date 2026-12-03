import logging
from datetime import UTC, datetime, timedelta

from snuba_sdk import Column, Condition, Entity, Flags, Function, Limit, Op, Query, Request

from sentry import quotas
from sentry.constants import ALLOWED_FUTURE_DELTA
from sentry.issues.models.issuemergeoperation import (
    IssueMergeOperation,
    IssueUnmergeOperation,
    OperationStatus,
    OperationStep,
    SnubaCompletion,
)
from sentry.models.project import Project
from sentry.snuba.dataset import Dataset
from sentry.snuba.query_sources import QuerySource
from sentry.snuba.referrer import Referrer
from sentry.utils.dates import epoch
from sentry.utils.snuba import raw_snql_query

logger = logging.getLogger(__name__)
MAX_WAIT_FOR_SNUBA = timedelta(hours=25)


def advance_if_events_moved(operation: IssueMergeOperation | IssueUnmergeOperation) -> bool:
    """Return True if this poll advanced the operation after confirming the event move."""
    if (
        operation.status != OperationStatus.RUNNING
        or operation.step != OperationStep.WAIT_FOR_SNUBA
        or operation.historical_cutoff is None
    ):
        return False

    result = operation.check_for_snuba_completion()
    if result is SnubaCompletion.CONFIRMED:
        return operation.on_snuba_completion()
    if (
        result is SnubaCompletion.PENDING
        and datetime.now(UTC) < operation.historical_cutoff + MAX_WAIT_FOR_SNUBA
    ):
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


def merge_samples_on_destination(
    project: Project, destination_id: int, samples: list[dict[str, str]]
) -> bool:
    event_ids = sorted(sample["event_id"] for sample in samples)
    days = sorted(
        {datetime.fromisoformat(sample["event_day"]).replace(tzinfo=UTC) for sample in samples}
    )
    found = _count_event_matches(
        project,
        destination_id,
        [
            Condition(Column("event_id"), Op.IN, event_ids),
            Condition(Function("toStartOfDay", [Column("timestamp")]), Op.IN, days),
        ],
        limit=len(event_ids),
        distinct=True,
        referrer=Referrer.ISSUES_MERGE_COMPLETION,
    )
    return found == len(event_ids)


def unmerge_source_has_events(
    project: Project, source_id: int, hashes: list[str], cutoff: datetime
) -> bool:
    """Check for any selected event still on the source that the historical move should include."""
    return bool(
        _count_event_matches(
            project,
            source_id,
            [
                Condition(Column("primary_hash"), Op.IN, hashes),
                Condition(Column("received"), Op.LTE, cutoff),
            ],
            limit=1,
            referrer=Referrer.ISSUES_UNMERGE_COMPLETION,
        )
    )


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
