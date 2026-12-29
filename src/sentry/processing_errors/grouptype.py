from __future__ import annotations

from dataclasses import dataclass

from sentry_redis_tools.sliding_windows_rate_limiter import Quota

from sentry.issues.grouptype import GroupCategory, GroupType, NotificationConfig
from sentry.types.group import PriorityLevel
from sentry.workflow_engine.registry import detector_settings_registry
from sentry.workflow_engine.types import (
    NO_API_OPERATIONS_AVAILABLE,
    DetectorSettings,
    DetectorType,
)

# Nothing creates these issues anymore. The types stay registered until the existing issues and
# detectors are deleted, because loading a group or detector with an unregistered type raises.


@dataclass(frozen=True)
class SourcemapConfigurationType(GroupType):
    type_id = 13001
    slug = "sourcemap_configuration"
    description = "Source Map Configuration Issue"
    category = GroupCategory.CONFIGURATION.value
    released = False
    default_priority = PriorityLevel.LOW
    enable_auto_resolve = False
    enable_escalation_detection = False
    creation_quota = Quota(3600, 60, 100)
    notification_config = NotificationConfig(context=[])
    enable_user_priority_changes = False
    enable_user_resolution = False
    # For the moment, we only want to show these issue types in the ui
    enable_status_change_workflow_notifications = False
    enable_workflow_notifications = False
    # We want to show these separately to normal issue types
    in_default_search = False


@detector_settings_registry.register(DetectorType.SOURCEMAP_CONFIGURATION)
class SourcemapConfigurationDetectorSettings(DetectorSettings):
    api_availability = NO_API_OPERATIONS_AVAILABLE


@dataclass(frozen=True)
class LowValueSpanConfigurationType(GroupType):
    type_id = 13002
    slug = "low_value_span_configuration"
    description = "Low-Value Span Configuration Issue"
    category = GroupCategory.CONFIGURATION.value
    released = False
    default_priority = PriorityLevel.LOW
    enable_auto_resolve = False
    enable_escalation_detection = False
    creation_quota = Quota(3600, 60, 100)
    notification_config = NotificationConfig(context=[])
    enable_user_priority_changes = False
    enable_user_resolution = False
    enable_status_change_workflow_notifications = False
    enable_workflow_notifications = False
    in_default_search = False
