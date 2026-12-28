from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from rest_framework import serializers

from sentry import features
from sentry.exceptions import InvalidSearchQuery
from sentry.issues.grouptype import GroupCategory, GroupType, NotificationConfig
from sentry.models.organization import Organization
from sentry.ratelimits.sliding_windows import Quota
from sentry.sessions_v2.detector import SessionRegressionDetectorHandler
from sentry.sessions_v2.flag_guardrail import CONFIG_SCHEMA as GUARDRAIL_CONFIG_SCHEMA
from sentry.sessions_v2.flag_guardrail import (
    FlagGuardrailDetectorHandler,
    GuardrailConfig,
    GuardrailConfigError,
    validate_guardrail,
)
from sentry.sessions_v2.monitors import (
    CONFIG_SCHEMA,
    MonitorConfig,
    MonitorConfigError,
    SessionHealthDetectorHandler,
    validate_monitor,
)
from sentry.types.group import PriorityLevel
from sentry.workflow_engine.endpoints.validators.base import BaseDetectorTypeValidator
from sentry.workflow_engine.registry import detector_settings_registry
from sentry.workflow_engine.types import (
    NO_API_OPERATIONS_AVAILABLE,
    DetectorSettings,
    DetectorType,
    FeatureGate,
    WorkflowEngineAPIOperation,
)

SESSIONS_V2_FEATURE = "organizations:sessions-v2"


@dataclass(frozen=True)
class SessionHealthRegressionGroupType(GroupType):
    """An issue of the session regression detector: a health marker's rate, the session volume
    or a classifier's hit rate regressed for a project or release, in the cohort named by the
    issue. One issue per project and marker; the detector resolves it when the cohort recovers.

    Gated by `organizations:sessions-v2` rather than the issue type's own flags, so one flag
    turns sessions v2 on or off as a whole.
    """

    type_id = 12001
    slug = DetectorType.SESSION_HEALTH_REGRESSION.value
    description = "Session Health Regression"
    category = GroupCategory.METRIC.value
    default_priority = PriorityLevel.MEDIUM
    released = False
    # The detector evaluates once a night and resolves the issue on the first good night, not
    # on the absence of events.
    enable_auto_resolve = False
    enable_escalation_detection = False
    # The detector opens at most a few per project per night.
    creation_quota = Quota(3600, 60, 50)
    notification_config = NotificationConfig(context=[])

    @classmethod
    def build_visible_feature_name(cls) -> list[str]:
        # Shown in the issue stream wherever sessions v2 is on. Registering it again here keeps
        # its flagpole strategy and API exposure.
        return [SESSIONS_V2_FEATURE]

    @classmethod
    def allow_ingest(cls, organization: Organization) -> bool:
        return features.has(SESSIONS_V2_FEATURE, organization)

    @classmethod
    def allow_post_process_group(cls, organization: Organization) -> bool:
        return features.has(SESSIONS_V2_FEATURE, organization)


@detector_settings_registry.register(DetectorType.SESSION_HEALTH_REGRESSION)
class SessionHealthRegressionDetectorSettings(DetectorSettings):
    # Provisioned per project by the nightly task, never created or listed through the API;
    # its issues link to it.
    api_availability = {
        **NO_API_OPERATIONS_AVAILABLE,
        WorkflowEngineAPIOperation.GET: FeatureGate(SESSIONS_V2_FEATURE),
    }
    handler = SessionRegressionDetectorHandler


@dataclass(frozen=True)
class SessionHealthGroupType(GroupType):
    """An issue of a session health monitor: a health marker's rate (or the healthy, crash-free
    or classifier rate) past its threshold or anomalous, or a session SLO burning its error
    budget, for a project or one cohort of it. One issue per monitor and cohort; the monitor
    resolves it when the cohort is back under its threshold."""

    type_id = 12002
    slug = DetectorType.SESSION_HEALTH.value
    description = "Session Health"
    category = GroupCategory.METRIC.value
    default_priority = PriorityLevel.MEDIUM
    released = False
    # The monitor resolves its issues itself.
    enable_auto_resolve = False
    enable_escalation_detection = False
    creation_quota = Quota(3600, 60, 100)
    notification_config = NotificationConfig(context=[])

    @classmethod
    def build_visible_feature_name(cls) -> list[str]:
        return [SESSIONS_V2_FEATURE]

    @classmethod
    def allow_ingest(cls, organization: Organization) -> bool:
        return features.has(SESSIONS_V2_FEATURE, organization)

    @classmethod
    def allow_post_process_group(cls, organization: Organization) -> bool:
        return features.has(SESSIONS_V2_FEATURE, organization)


class SessionHealthDetectorValidator(BaseDetectorTypeValidator):
    """A session health monitor reads the sessions dataset itself on a schedule: it has no data
    source. Its config must resolve against the project's sessions: the marker must exist and
    apply to the project, and the query and grouping must be valid."""

    data_source_required = False

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        attrs = super().validate(attrs)
        config: MonitorConfig | None = attrs.get("config")
        if config is None:
            if self.instance is None:
                raise serializers.ValidationError({"config": ["This field is required."]})
            return attrs
        if not config.get("kind") or not config.get("metric"):
            # The schema check after this reports what is missing.
            return attrs
        try:
            validate_monitor(self.context["project"], config)
        except (MonitorConfigError, InvalidSearchQuery) as error:
            raise serializers.ValidationError({"config": [str(error)]})
        return attrs


@detector_settings_registry.register(DetectorType.SESSION_HEALTH)
class SessionHealthDetectorSettings(DetectorSettings):
    # Created, listed and edited through the monitors API wherever sessions v2 is on.
    api_availability = {
        operation: FeatureGate(SESSIONS_V2_FEATURE) for operation in WorkflowEngineAPIOperation
    }
    handler = SessionHealthDetectorHandler
    validator = SessionHealthDetectorValidator
    config_schema = CONFIG_SCHEMA


class FlagGuardrailDetectorValidator(BaseDetectorTypeValidator):
    """A flag rollout guardrail reads the sessions dataset itself on a schedule: it has no data
    source. Its flag, cohorts, marker and query must resolve against the project's sessions."""

    data_source_required = False

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        attrs = super().validate(attrs)
        config: GuardrailConfig | None = attrs.get("config")
        if config is None:
            if self.instance is None:
                raise serializers.ValidationError({"config": ["This field is required."]})
            return attrs
        if not config.get("flag") or not config.get("metric"):
            # The schema check after this reports what is missing.
            return attrs
        try:
            validate_guardrail(self.context["project"], config)
        except (GuardrailConfigError, InvalidSearchQuery) as error:
            raise serializers.ValidationError({"config": [str(error)]})
        return attrs


@detector_settings_registry.register(DetectorType.FLAG_ROLLOUT_GUARDRAIL)
class FlagGuardrailDetectorSettings(DetectorSettings):
    # Created, listed and edited through the monitors API wherever sessions v2 is on, and shown
    # on the flag's drawer (`sessions-v2/flag-guardrails/`) too. Its issues are Session Health
    # issues and link to it.
    api_availability = {
        operation: FeatureGate(SESSIONS_V2_FEATURE) for operation in WorkflowEngineAPIOperation
    }
    handler = FlagGuardrailDetectorHandler
    validator = FlagGuardrailDetectorValidator
    config_schema = GUARDRAIL_CONFIG_SCHEMA
