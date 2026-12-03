from __future__ import annotations

import logging
from collections.abc import Collection, Sequence
from datetime import datetime, timezone

from django.db.models import OuterRef, Subquery

from sentry.utils import metrics
from sentry.workflow_engine.models import (
    DataCondition,
    DataConditionGroup,
    Workflow,
    WorkflowFireHistory,
)
from sentry.workflow_engine.types import WorkflowEventData, WorkflowId
from sentry.workflow_engine.utils import scopedstats

logger = logging.getLogger(__name__)

EnqueuedAction = tuple[DataConditionGroup, list[DataCondition]]


@scopedstats.timer()
def create_workflow_fire_histories(
    eligible_workflow_ids: Collection[WorkflowId],
    event_data: WorkflowEventData,
    *,
    is_delayed: bool = False,
    start_timestamp: datetime | None = None,
) -> list[WorkflowFireHistory]:
    """Record one fire per eligible workflow in the event's organization."""
    organization = event_data.get_organization()
    workflow_ids = set(
        Workflow.objects.filter(
            id__in=eligible_workflow_ids, organization_id=organization.id
        ).values_list("id", flat=True)
    )
    event_id = event_data.event_id

    if start_timestamp:
        fire_latency_seconds = (datetime.now(timezone.utc) - start_timestamp).total_seconds()

        for _ in workflow_ids:
            metrics.timing(
                "workflow_fire_history.latency",
                fire_latency_seconds,
                tags={
                    "delayed": is_delayed,
                    "group_type": event_data.group.issue_type.slug if event_data.group else "none",
                },
            )

    fire_histories = [
        WorkflowFireHistory(
            workflow_id=workflow_id,
            group=event_data.group,
            event_id=event_id,
        )
        for workflow_id in workflow_ids
    ]
    return WorkflowFireHistory.objects.bulk_create(fire_histories)


def get_last_fired_dates(workflow_ids: Sequence[int]) -> dict[int, datetime | None]:
    """
    Efficiently retrieves the last fire date for each workflow id.

    Returns a dict mapping workflow_id to last fire date. If a workflow has never
    fired, its value will be None. If a workflow_id doesn't exist, it will not
    appear in the returned dict.
    """
    if not workflow_ids:
        return {}

    # Uses a correlated subquery with LIMIT 1 to leverage the (workflow, date_added)
    # index, avoiding a full index scan that MAX() + GROUP BY would require.
    latest_fire_subquery = (
        WorkflowFireHistory.objects.filter(workflow_id=OuterRef("id"))
        .order_by("-date_added")
        .values("date_added")[:1]
    )

    results = (
        Workflow.objects.filter(id__in=workflow_ids)
        .annotate(last_fire=Subquery(latest_fire_subquery))
        .values_list("id", "last_fire")
    )
    return {wf_id: last_fire for wf_id, last_fire in results}
