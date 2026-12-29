"""
Machine-readable `code`s for the 400s that creating or updating an alert
(workflow) returns. The response carries the code next to the usual field
errors, so clients such as the Sentry CLI can tell the failures apart without
matching on message text.
"""

from sentry.api.serializers.rest_framework.environment import ENVIRONMENT_NOT_FOUND
from sentry.workflow_engine.types import DataConditionHandler

INVALID_TRIGGER_CONDITION = "invalid_trigger_condition"
"""A condition that isn't a trigger, such as a filter, is in `triggers`."""

INVALID_FILTER_CONDITION = "invalid_filter_condition"
"""A condition that isn't a filter, such as a trigger, is in `actionFilters`."""

INVALID_DETECTOR_TRIGGER_CONDITION = "invalid_detector_trigger_condition"
"""A condition that isn't a detector trigger is in a detector's conditions."""

CONDITION_GROUP_ERROR_CODES = {
    DataConditionHandler.Group.WORKFLOW_TRIGGER: INVALID_TRIGGER_CONDITION,
    DataConditionHandler.Group.ACTION_FILTER: INVALID_FILTER_CONDITION,
    DataConditionHandler.Group.DETECTOR_TRIGGER: INVALID_DETECTOR_TRIGGER_CONDITION,
}
"""The code for a condition that doesn't belong in a group, by group."""

WORKFLOW_ERROR_CODES = frozenset(
    {ENVIRONMENT_NOT_FOUND, INVALID_TRIGGER_CONDITION, INVALID_FILTER_CONDITION}
)
"""Codes that alert create and update validation raises."""
