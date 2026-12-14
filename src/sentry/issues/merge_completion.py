from datetime import UTC, datetime, timedelta

from snuba_sdk import Column, Condition, Entity, Flags, Function, Limit, Op, Query, Request

from sentry import quotas
from sentry.constants import ALLOWED_FUTURE_DELTA
from sentry.models.project import Project
from sentry.snuba.dataset import Dataset
from sentry.snuba.query_sources import QuerySource
from sentry.snuba.referrer import Referrer
from sentry.utils.dates import epoch
from sentry.utils.snuba import raw_snql_query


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
