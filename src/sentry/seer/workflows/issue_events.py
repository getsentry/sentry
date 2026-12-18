from __future__ import annotations

from collections.abc import Collection
from enum import StrEnum

from sentry.workflow_engine.models import DataCondition, DataConditionGroup, Workflow
from sentry.workflow_engine.models.data_condition import Condition


class IssueTrigger(StrEnum):
    ISSUE_CREATED = "issue.created"
    ISSUE_RESOLVED = "issue.resolved"
    ISSUE_UNRESOLVED = "issue.unresolved"


TRIGGER_CONDITIONS = {
    IssueTrigger.ISSUE_CREATED: [Condition.FIRST_SEEN_EVENT],
    IssueTrigger.ISSUE_RESOLVED: [Condition.ISSUE_RESOLVED_TRIGGER],
    IssueTrigger.ISSUE_UNRESOLVED: [Condition.REGRESSION_EVENT, Condition.REAPPEARED_EVENT],
}


def set_trigger_conditions(workflow: Workflow, triggers: Collection[IssueTrigger]) -> None:
    group = workflow.when_condition_group
    if group is None:
        group = DataConditionGroup.objects.create(
            organization_id=workflow.organization_id,
            logic_type=DataConditionGroup.Type.ANY_SHORT_CIRCUIT,
        )
        workflow.when_condition_group = group
        workflow.save(update_fields=["when_condition_group", "date_updated"])

    wanted = {condition for trigger in triggers for condition in TRIGGER_CONDITIONS[trigger]}
    existing = DataCondition.objects.filter(condition_group=group)
    if set(existing.values_list("type", flat=True)) == wanted:
        return
    existing.delete()
    for condition in sorted(wanted):
        DataCondition.objects.create(
            condition_group=group, type=condition, comparison=True, condition_result=True
        )
