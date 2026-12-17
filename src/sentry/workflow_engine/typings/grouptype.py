from dataclasses import dataclass

from sentry.issues.grouptype import GroupCategory, GroupType
from sentry.workflow_engine.registry import detector_settings_registry
from sentry.workflow_engine.types import (
    NO_API_OPERATIONS_AVAILABLE,
    DetectorSettings,
    DetectorType,
    WorkflowEngineAPIOperation,
)


# hidden group type, used for issue stream detector
@dataclass(frozen=True)
class IssueStreamGroupType(GroupType):
    type_id = -1
    slug = "issue_stream"
    description = "Issue Stream"
    category = GroupCategory.ERROR.value
    released = False
    in_default_search = False
    enable_auto_resolve = False
    enable_escalation_detection = False
    enable_status_change_workflow_notifications = False
    enable_workflow_notifications = False
    enable_user_priority_changes = False
    enable_user_resolution = False


@detector_settings_registry.register(DetectorType.ISSUE_STREAM)
class IssueStreamDetectorSettings(DetectorSettings):
    api_availability = {
        **DetectorSettings.DEFAULT_API_AVAILABILITY,
        WorkflowEngineAPIOperation.DISCOVER: False,
    }
    config_schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "properties": {"organization_id": {"type": "integer"}},
        "additionalProperties": False,
    }


@detector_settings_registry.register(DetectorType.ORGANIZATION_ACTIVITY)
class OrganizationActivityDetectorSettings(DetectorSettings):
    api_availability = NO_API_OPERATIONS_AVAILABLE
    config_schema = {
        "type": "object",
        "properties": {
            "organization_id": {
                "type": "integer",
                "minimum": 1,
                "description": "ID of the organization that owns the activity detector",
            }
        },
        "required": ["organization_id"],
        "additionalProperties": False,
    }
