from typing import Any

from django.db.models import Q

from sentry.seer.autofix.constants import FixabilityScoreThresholds
from sentry.workflow_engine.models.data_condition import Condition
from sentry.workflow_engine.preview import ActionFilterPreviewBehavior, ActionFilterPreviewPlan
from sentry.workflow_engine.registry import condition_handler_registry
from sentry.workflow_engine.types import (
    ActionFilterDataConditionHandler,
    DataConditionHandler,
    WorkflowEventData,
)


class SeerActionabilityGreaterOrEqualPreviewBehavior(ActionFilterPreviewBehavior):
    def filter_preview(self, plan: ActionFilterPreviewPlan, comparison: Any) -> None:
        plan.add_group_filter(
            Q(seer_fixability_score__gte=FixabilityScoreThresholds[comparison.upper()].value)
        )


@condition_handler_registry.register(Condition.SEER_ACTIONABILITY_GREATER_OR_EQUAL)
class SeerActionabilityGreaterOrEqualConditionHandler(
    ActionFilterDataConditionHandler[WorkflowEventData]
):
    preview_behavior = SeerActionabilityGreaterOrEqualPreviewBehavior()
    subgroup = DataConditionHandler.Subgroup.ISSUE_ATTRIBUTES
    label_template = "The issue's Seer actionability is at least {value}"
    comparison_json_schema = {
        "type": "string",
        "enum": [threshold.to_str() for threshold in FixabilityScoreThresholds],
    }

    @staticmethod
    def evaluate_value(event_data: WorkflowEventData, comparison: Any) -> bool:
        score = event_data.require_group().seer_fixability_score
        return score is not None and score >= FixabilityScoreThresholds[comparison.upper()].value
