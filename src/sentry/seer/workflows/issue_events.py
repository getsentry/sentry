from __future__ import annotations

from collections.abc import Collection
from enum import StrEnum
from typing import Any

from sentry.utils import json
from sentry.workflow_engine.models import DataCondition, DataConditionGroup, Workflow
from sentry.workflow_engine.models.data_condition import Condition


class IssueTrigger(StrEnum):
    """Named as the matching webhook events are."""

    ISSUE_CREATED = "issue.created"
    ISSUE_RESOLVED = "issue.resolved"
    ISSUE_UNRESOLVED = "issue.unresolved"


def trigger_conditions(triggers: Collection[IssueTrigger]) -> list[tuple[Condition, Any]]:
    conditions: list[tuple[Condition, Any]] = []
    if IssueTrigger.ISSUE_CREATED in triggers:
        conditions.append((Condition.FIRST_SEEN_EVENT, True))
    if IssueTrigger.ISSUE_RESOLVED in triggers:
        conditions.append((Condition.ISSUE_RESOLVED_TRIGGER, True))
    if IssueTrigger.ISSUE_UNRESOLVED in triggers:
        conditions.append((Condition.REGRESSION_EVENT, True))
        conditions.append((Condition.REAPPEARED_EVENT, True))
    return conditions


def set_trigger_conditions(workflow: Workflow, triggers: Collection[IssueTrigger]) -> None:
    group = workflow.when_condition_group
    if group is None:
        group = DataConditionGroup.objects.create(
            organization_id=workflow.organization_id,
            logic_type=DataConditionGroup.Type.ANY_SHORT_CIRCUIT,
        )
        workflow.when_condition_group = group
        workflow.save(update_fields=["when_condition_group", "date_updated"])

    wanted = trigger_conditions(triggers)
    existing = DataCondition.objects.filter(condition_group=group)
    if sorted(map(json.dumps, existing.values_list("type", "comparison"))) == sorted(
        map(json.dumps, wanted)
    ):
        return
    existing.delete()
    for condition_type, comparison in wanted:
        DataCondition.objects.create(
            condition_group=group,
            type=condition_type,
            comparison=comparison,
            condition_result=True,
        )
