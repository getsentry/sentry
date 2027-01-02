import logging
from collections import defaultdict
from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from functools import partial
from typing import Annotated, Any, Literal, NotRequired, TypedDict

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import OuterRef, Q, Subquery, prefetch_related_objects
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, PolymorphicProxySerializer, extend_schema
from pydantic import ValidationError as PydanticValidationError
from rest_framework import serializers
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import SAFE_METHODS
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from sentry import audit_log, features, roles
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import OrganizationEndpoint, OrganizationPermission
from sentry.api.exceptions import UserRequired
from sentry.api.paginator import OffsetPaginator
from sentry.api.serializers.rest_framework.base import convert_dict_key_case, snake_to_camel_case
from sentry.api.utils import to_valid_int_id, to_valid_int_id_list
from sentry.apidocs.constants import RESPONSE_BAD_REQUEST
from sentry.apidocs.descriptions import ApiDescription
from sentry.apidocs.parameters import CursorQueryParam, GlobalParams, OrganizationParams
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.auth.principal import acting_user_id
from sentry.cadence.api import ScheduledTriggerInfo, ScheduledTriggerType, get_schedules
from sentry.constants import ALL_ACCESS_PROJECT_ID, ALL_ACCESS_PROJECTS, ObjectStatus
from sentry.db.models.fields.bounded import I64_MAX
from sentry.integrations.services.integration import RpcIntegration
from sentry.integrations.services.integration.service import integration_service
from sentry.integrations.slack.utils.channel import (
    get_channel_id,
    get_slack_entity_info,
    get_slack_entity_name,
    is_input_a_user_id,
    strip_channel_name,
)
from sentry.integrations.types import IntegrationProviderSlug
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.ratelimits.config import RateLimitConfig
from sentry.seer.models.workflow import (
    SEER_CONFIGURABLE_WORKFLOW_STRATEGIES,
    SeerSkill,
    SeerWorkflowConfig,
    SeerWorkflowConfigExtras,
    SeerWorkflowConfigProject,
    SeerWorkflowFilters,
    SeerWorkflowRun,
    SeerWorkflowStrategy,
    WorkflowSlackDestination,
)
from sentry.seer.workflows.base import (
    REQUIRED_SERVICE_ACCOUNT_SCOPES,
    AllProjects,
    AutomationDefinition,
    ConnectedMonitor,
    IssueTrigger,
    ScopeSelection,
    SeerServiceAccountGrant,
    SelectedMonitors,
    SelectedProjects,
    WorkflowUpdateError,
    lock_config,
)
from sentry.seer.workflows.breached_metrics import get_monitor_project_ids
from sentry.seer.workflows.definitions import DEFINITIONS, get_definition, is_scheduled
from sentry.seer.workflows.scheduled import ScheduleDefinition, ScheduleSettings
from sentry.seer.workflows.triggered import TriggeredDefinition
from sentry.seer.workflows.workflow import SeerWorkflow
from sentry.service_accounts.auth import is_service_account_auth
from sentry.service_accounts.models import (
    GRANTABLE_SCOPES,
    ServiceAccountProjectReplica,
    ServiceAccountReplica,
)
from sentry.service_accounts.services.service_account import RpcServiceAccount
from sentry.shared_integrations.exceptions import (
    ApiRateLimitedError,
    DuplicateDisplayNameError,
    IntegrationError,
)
from sentry.types.ratelimit import RateLimit, RateLimitCategory
from sentry.utils import metrics
from sentry.utils.dates import AVAILABLE_TIMEZONES, parse_stats_period
from sentry.workflow_engine.generated_schema_types import SeerInvestigationActionData

logger = logging.getLogger(__name__)

# The most cron schedules one config can store.
MAX_CRON_SCHEDULES = 20

type ServiceAccountAuditEvent = Literal[
    "SERVICE_ACCOUNT_ADD", "SERVICE_ACCOUNT_EDIT", "SERVICE_ACCOUNT_REMOVE"
]


class SeerServiceAccountResponse(TypedDict):
    serviceAccountId: str
    scopes: list[str]
    projectIds: list[int]
    allProjects: bool


class SlackChannelResponse(TypedDict):
    integrationId: str
    channelId: str
    channelName: str


class CronScheduleResponse(TypedDict):
    crontab: str
    # IANA timezone name the crontab is evaluated in.
    timezone: str


class SeerWorkflowConfigResponse(TypedDict):
    slackChannel: SlackChannelResponse | None
    id: str
    strategy: str
    enabled: bool
    version: int
    # TODO: Rename this, since it is easy to confuse with projectIds.
    projects: Annotated[
        list[int],
        ApiDescription("Every project the automation covers, including its monitors' projects"),
    ]
    projectIds: Annotated[list[int], ApiDescription("The selected projects")]
    monitorIds: Annotated[list[int], ApiDescription("The selected monitors")]
    serviceAccount: SeerServiceAccountResponse | None
    environments: list[str]
    filters: dict[str, Any]
    outputPolicy: dict[str, Any]
    seededDefault: str | None
    actionSettings: SeerInvestigationActionData
    # None when no cron schedules are stored.
    cronSchedules: list[CronScheduleResponse] | None
    triggers: list[IssueTrigger] | None
    # When the automation next starts a run on its schedule, or None if it isn't scheduled to.
    nextFireAt: datetime | None
    dateAdded: datetime
    dateUpdated: datetime
    dateLastRun: NotRequired[datetime]
    lastRunStatus: NotRequired[str | None]
    name: NotRequired[str]
    createdBy: NotRequired[str]
    updatedBy: NotRequired[str]


class SeerWorkflowConfigsResponse(TypedDict):
    configs: list[SeerWorkflowConfigResponse]


class WorkflowConfigListErrorResponse(TypedDict):
    detail: dict[str, str]


class SeerWorkflowConfigPermission(OrganizationPermission):
    # POST and PUT are further limited to the projects the caller can access; DELETE
    # requires global access.
    scope_map = {
        "GET": ["org:read", "org:write", "org:admin", "seer:read"],
        "POST": ["org:write", "org:admin", "seer:write"],
        "PUT": ["org:write", "org:admin", "seer:write"],
        "DELETE": ["org:write", "org:admin", "seer:write"],
    }


class SeerWorkflowConfigEditPermission(SeerWorkflowConfigPermission):
    """Service accounts run automations, so only a person may create, change, or delete one."""

    def has_permission(self, request: Request, view: APIView) -> bool:
        if request.method not in SAFE_METHODS and is_service_account_auth(request.auth):
            raise UserRequired()
        return super().has_permission(request, view)


class ServiceAccountGrantSerializer(serializers.Serializer):
    scopes = serializers.ListField(
        child=serializers.ChoiceField(choices=sorted(GRANTABLE_SCOPES)),
        allow_empty=False,
        help_text="Scopes investigations run with. Must include `seer:write`.",
    )
    projectIds = serializers.ListField(
        child=serializers.IntegerField(min_value=1), default=list, allow_empty=True
    )
    allProjects = serializers.BooleanField(default=False)

    def validate_scopes(self, scopes: list[str]) -> list[str]:
        missing = REQUIRED_SERVICE_ACCOUNT_SCOPES - set(scopes)
        if missing:
            raise serializers.ValidationError(
                f"Automations need {', '.join(sorted(missing))} to run investigations."
            )
        return scopes

    def validate(self, data: dict[str, Any]) -> SeerServiceAccountGrant:
        if data["allProjects"] and data["projectIds"]:
            raise serializers.ValidationError(
                {
                    "projectIds": "A service account with access to all projects can't also list projects."
                }
            )
        return SeerServiceAccountGrant(
            scopes=data["scopes"],
            project_ids=data["projectIds"],
            all_projects=data["allProjects"],
        )


class RejectUnknownFieldsSerializer(serializers.Serializer):
    def to_internal_value(self, data: Any) -> Any:
        validated = super().to_internal_value(data)
        # DRF drops fields a serializer doesn't declare without saying so.
        unknown = set(data) - set(self.fields)
        if unknown:
            raise serializers.ValidationError(
                {"detail": f"This automation type does not take {', '.join(sorted(unknown))}."}
            )
        return validated


class ProjectIdsField(serializers.ListField):
    child = serializers.IntegerField(min_value=ALL_ACCESS_PROJECT_ID)

    def to_internal_value(self, data: Any) -> list[int]:
        value = super().to_internal_value(data)
        if ALL_ACCESS_PROJECT_ID in value and value != [ALL_ACCESS_PROJECT_ID]:
            raise serializers.ValidationError("[-1] cannot be combined with project IDs.")
        return value


class ActionSettingsSerializer(serializers.Serializer):
    prompt = serializers.CharField(required=False, max_length=4096)
    skill = serializers.ChoiceField(choices=[skill.value for skill in SeerSkill], required=False)

    def validate(self, data: dict[str, Any]) -> dict[str, Any]:
        if ("prompt" in data) == ("skill" in data):
            raise serializers.ValidationError("Set a prompt or a skill.")
        return data


class PromptSettingsSerializer(RejectUnknownFieldsSerializer):
    prompt = serializers.CharField(max_length=4096)


def _resolve_slack_channel_destination(
    *, integration: RpcIntegration, input_id: str | None, input_name: str | None
) -> tuple[str, str]:
    if input_name is not None and not strip_channel_name(input_name):
        raise DjangoValidationError("Provide a Slack channel or user name.")

    channel_id = input_id
    prefix = ""
    if channel_id is None:
        if input_name is None:
            raise DjangoValidationError("Provide a Slack channel or user ID or name.")
        try:
            lookup = get_channel_id(integration, input_name)
        except DuplicateDisplayNameError as exc:
            raise DjangoValidationError(
                "Multiple Slack users match that name. Provide the user ID."
            ) from exc
        except ApiRateLimitedError as exc:
            raise DjangoValidationError(
                "Slack rate limited the lookup. Try again or provide the ID."
            ) from exc

        if lookup.timed_out:
            raise DjangoValidationError("Slack lookup timed out. Provide the channel or user ID.")
        channel_id = lookup.channel_id
        if channel_id is None:
            raise DjangoValidationError("Slack channel or user not found.")
        prefix = lookup.prefix

    info = get_slack_entity_info(integration_id=integration.id, input_id=channel_id)
    if is_input_a_user_id(channel_id):
        if info.get("user", {}).get("deleted"):
            raise DjangoValidationError("Choose an active Slack user.")
    else:
        channel = info.get("channel", {})
        if not (channel.get("is_channel") or channel.get("is_group")) or channel.get("is_mpim"):
            raise DjangoValidationError("Choose a Slack channel.")
        if channel.get("is_archived"):
            raise DjangoValidationError("Choose an active Slack channel.")

    name_to_verify = input_name if input_id is not None else None
    resolved_name = get_slack_entity_name(info, input_name=name_to_verify)
    # Match the label SlackNotifyServiceForm constructs from the lookup result.
    label = prefix + strip_channel_name(input_name or resolved_name)
    return channel_id, label


class SlackChannelSerializer(serializers.Serializer):
    integrationId = serializers.IntegerField(min_value=1, max_value=I64_MAX)
    channelId = serializers.CharField(max_length=255, required=False)
    channelName = serializers.CharField(max_length=255, required=False)

    def validate(self, data: dict[str, Any]) -> dict[str, Any]:
        if "channelId" not in data and "channelName" not in data:
            raise serializers.ValidationError("Provide a channelId or channelName.")
        return data

    @staticmethod
    def resolve_slack_destination(
        data: dict[str, Any], organization: Organization
    ) -> WorkflowSlackDestination | None:
        channel = data.get("slackChannel")
        if channel is None:
            return None
        integration_id = channel["integrationId"]
        active = integration_service.organization_context(
            organization_id=organization.id,
            integration_id=integration_id,
            provider=IntegrationProviderSlug.SLACK,
        ).active()
        if active is None:
            raise ValidationError({"slackChannel": "Choose an active Slack workspace."})
        integration, _ = active
        try:
            channel_id, label = _resolve_slack_channel_destination(
                integration=integration,
                input_id=channel.get("channelId"),
                input_name=channel.get("channelName"),
            )
        except DjangoValidationError as exc:
            raise ValidationError({"slackChannel": exc.messages}) from exc
        except (IntegrationError, OSError, ValueError) as exc:
            raise ValidationError(
                {"slackChannel": "Could not validate this Slack destination."}
            ) from exc

        return WorkflowSlackDestination(
            integration_id=integration_id, channel_id=channel_id, channel_name=label
        )


class CronScheduleSerializer(serializers.Serializer):
    # Five-field cron expression, evaluated in ``timezone``.
    crontab = serializers.CharField(max_length=64)
    # IANA timezone name, like ``America/New_York``.
    timezone = serializers.CharField(default="UTC", max_length=64)

    def validate_timezone(self, value: str) -> str:
        if value not in AVAILABLE_TIMEZONES:
            raise serializers.ValidationError("Unknown timezone.")
        return value


class LimitsCronSchedules:
    def validate_cronSchedules(self, value: list[dict[str, str]]) -> list[dict[str, str]]:
        if len(value) > MAX_CRON_SCHEDULES:
            raise serializers.ValidationError(
                f"Configs do not support more than {MAX_CRON_SCHEDULES} crontabs"
            )
        return value


def _rejection_detail(error: WorkflowUpdateError | PydanticValidationError) -> str:
    if isinstance(error, PydanticValidationError):
        return error.errors()[0]["msg"]
    return str(error)


class ProjectScopeFields(RejectUnknownFieldsSerializer):
    # Omitted means no projects on create and no change on update.
    projectIds = ProjectIdsField(
        required=False,
        allow_empty=True,
        help_text="The projects the automation covers. `[-1]` covers all projects.",
    )

    def scope(self, config: SeerWorkflowConfig) -> ScopeSelection | None:
        project_ids = self.validated_data.get("projectIds")
        if project_ids is None:
            return None
        if project_ids == [ALL_ACCESS_PROJECT_ID]:
            return AllProjects()
        return SelectedProjects(tuple(project_ids))


class TriggeredScopeFields(RejectUnknownFieldsSerializer):
    projectIds = ProjectIdsField(
        required=False,
        allow_empty=True,
        help_text=(
            "Projects to cover every issue in. `[-1]` covers all projects, and can't be "
            "combined with `monitorIds`."
        ),
    )
    monitorIds = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        required=False,
        allow_empty=True,
        help_text="Monitors to cover the issues of, in addition to `projectIds`.",
    )

    def validate(self, data: dict[str, Any]) -> dict[str, Any]:
        data = super().validate(data)
        if data.get("projectIds") == [ALL_ACCESS_PROJECT_ID] and data.get("monitorIds"):
            raise serializers.ValidationError(
                {"detail": "All projects cannot be combined with monitors."}
            )
        return data

    def scope(self, config: SeerWorkflowConfig) -> ScopeSelection | None:
        project_ids = self.validated_data.get("projectIds")
        monitor_ids = self.validated_data.get("monitorIds")
        if project_ids is None and monitor_ids is None:
            return None
        return TriggeredDefinition().scope(
            config.organization_id,
            project_ids=project_ids,
            monitor_ids=monitor_ids,
            current=config,
        )


class WorkflowConfigCreateSerializer(RejectUnknownFieldsSerializer):
    slackChannel = SlackChannelSerializer(required=False, allow_null=True)
    enabled = serializers.BooleanField(default=True)
    name = serializers.CharField(default=None, allow_null=True, max_length=64)
    serviceAccount = ServiceAccountGrantSerializer()

    def scope_project_ids(self, organization: Organization) -> list[int]:
        """The projects this automation would cover, which the caller must be able to read."""
        raise NotImplementedError

    def create_workflow(
        self,
        organization: Organization,
        *,
        created_by_id: int | None,
        slack_destination: WorkflowSlackDestination | None,
    ) -> SeerWorkflow:
        raise NotImplementedError


class ScheduledCreateSerializer(
    LimitsCronSchedules, ProjectScopeFields, WorkflowConfigCreateSerializer
):
    strategy = serializers.ChoiceField(choices=[SeerWorkflowStrategy.SCHEDULED_INVESTIGATION.value])
    cronSchedules = CronScheduleSerializer(many=True, allow_empty=False)
    actionSettings = ActionSettingsSerializer(required=False)
    environments = serializers.ListField(
        child=serializers.CharField(max_length=64), default=list, allow_empty=True
    )

    def scope_project_ids(self, organization: Organization) -> list[int]:
        return self.validated_data.get("projectIds") or []

    def create_workflow(
        self,
        organization: Organization,
        *,
        created_by_id: int | None,
        slack_destination: WorkflowSlackDestination | None,
    ) -> SeerWorkflow:
        data = self.validated_data
        project_ids = self.scope_project_ids(organization)
        return SeerWorkflow.create(
            organization_id=organization.id,
            strategy=SeerWorkflowStrategy.SCHEDULED_INVESTIGATION,
            enabled=data["enabled"],
            scope=(
                AllProjects()
                if set(project_ids) == ALL_ACCESS_PROJECTS
                else SelectedProjects(tuple(project_ids))
            ),
            environments=data["environments"],
            name=data.get("name"),
            created_by_id=created_by_id,
            extras=SeerWorkflowConfigExtras(
                slack_destination=slack_destination,
                trigger_settings=ScheduleSettings(cron_schedules=data["cronSchedules"]).dict(),
            ),
            action_settings=data.get("actionSettings"),
            service_account_grant=data["serviceAccount"],
        )


class TriggeredCreateSerializer(TriggeredScopeFields, WorkflowConfigCreateSerializer):
    strategy = serializers.ChoiceField(choices=[SeerWorkflowStrategy.TRIGGERED_INVESTIGATION.value])
    triggers = serializers.ListField(
        child=serializers.ChoiceField(choices=[trigger.value for trigger in IssueTrigger]),
        allow_empty=False,
    )
    environments = serializers.ListField(
        child=serializers.CharField(max_length=64),
        default=list,
        allow_empty=True,
        max_length=1,
        help_text="The environment to run in, at most one. `[]` means all environments.",
    )
    actionSettings = PromptSettingsSerializer()

    def scope_project_ids(self, organization: Organization) -> list[int]:
        data = self.validated_data
        return [
            *(data.get("projectIds") or []),
            *get_monitor_project_ids(data.get("monitorIds") or [], organization),
        ]

    def create_workflow(
        self,
        organization: Organization,
        *,
        created_by_id: int | None,
        slack_destination: WorkflowSlackDestination | None,
    ) -> SeerWorkflow:
        data = self.validated_data
        return SeerWorkflow.create(
            organization_id=organization.id,
            strategy=SeerWorkflowStrategy.TRIGGERED_INVESTIGATION,
            enabled=data["enabled"],
            scope=TriggeredDefinition().scope(
                organization.id,
                project_ids=data.get("projectIds") or [],
                monitor_ids=data.get("monitorIds") or [],
            ),
            name=data.get("name"),
            created_by_id=created_by_id,
            extras=SeerWorkflowConfigExtras(slack_destination=slack_destination),
            action_settings=data.get("actionSettings"),
            triggers=[IssueTrigger(trigger) for trigger in data["triggers"]],
            environments=data["environments"],
            service_account_grant=data["serviceAccount"],
        )


class MetricCreateSerializer(WorkflowConfigCreateSerializer):
    strategy = serializers.ChoiceField(
        choices=[SeerWorkflowStrategy.BREACHED_METRIC_INVESTIGATION.value]
    )
    # The automation's projects come from the connected monitors.
    monitorIds = serializers.ListField(
        child=serializers.IntegerField(min_value=1), required=False, allow_empty=True
    )
    environments = serializers.ListField(
        child=serializers.CharField(max_length=64),
        default=list,
        allow_empty=True,
        max_length=1,
        help_text="The environment to run in, at most one. `[]` means all environments.",
    )

    def scope_project_ids(self, organization: Organization) -> list[int]:
        return get_monitor_project_ids(self.validated_data.get("monitorIds") or [], organization)

    def create_workflow(
        self,
        organization: Organization,
        *,
        created_by_id: int | None,
        slack_destination: WorkflowSlackDestination | None,
    ) -> SeerWorkflow:
        data = self.validated_data
        return SeerWorkflow.create(
            organization_id=organization.id,
            strategy=SeerWorkflowStrategy.BREACHED_METRIC_INVESTIGATION,
            enabled=data["enabled"],
            scope=SelectedMonitors(tuple(data.get("monitorIds") or [])),
            environments=data["environments"],
            name=data.get("name"),
            created_by_id=created_by_id,
            extras=SeerWorkflowConfigExtras(slack_destination=slack_destination),
            action_settings=data.get("actionSettings"),
            service_account_grant=data["serviceAccount"],
        )


CREATE_SERIALIZERS: dict[str, type[WorkflowConfigCreateSerializer]] = {
    SeerWorkflowStrategy.SCHEDULED_INVESTIGATION.value: ScheduledCreateSerializer,
    SeerWorkflowStrategy.TRIGGERED_INVESTIGATION.value: TriggeredCreateSerializer,
    SeerWorkflowStrategy.BREACHED_METRIC_INVESTIGATION.value: MetricCreateSerializer,
}


class StrategySerializer(serializers.Serializer):
    strategy = serializers.ChoiceField(choices=sorted(CREATE_SERIALIZERS))


class WorkflowConfigUpdateSerializer(RejectUnknownFieldsSerializer):
    slackChannel = SlackChannelSerializer(required=False, allow_null=True)
    enabled = serializers.BooleanField(required=False)
    serviceAccount = ServiceAccountGrantSerializer(required=False)
    name = serializers.CharField(required=False, max_length=64)

    def validate(self, data: dict[str, Any]) -> dict[str, Any]:
        if not data:
            raise serializers.ValidationError("Send fields to update.")
        return data

    def scope(self, config: SeerWorkflowConfig) -> ScopeSelection | None:
        """The scope this update selects, or None when it leaves the scope alone."""
        raise NotImplementedError


class ScheduledUpdateSerializer(
    LimitsCronSchedules, ProjectScopeFields, WorkflowConfigUpdateSerializer
):
    cronSchedules = CronScheduleSerializer(many=True, required=False, allow_empty=False)
    actionSettings = ActionSettingsSerializer(required=False)
    # [] selects all environments.
    environments = serializers.ListField(
        child=serializers.CharField(max_length=64), required=False, allow_empty=True
    )


class TriggeredUpdateSerializer(TriggeredScopeFields, WorkflowConfigUpdateSerializer):
    triggers = serializers.ListField(
        child=serializers.ChoiceField(choices=[trigger.value for trigger in IssueTrigger]),
        required=False,
        allow_empty=False,
    )
    environments = serializers.ListField(
        child=serializers.CharField(max_length=64),
        required=False,
        allow_empty=True,
        max_length=1,
        help_text="The environment to run in, at most one. `[]` means all environments.",
    )
    actionSettings = PromptSettingsSerializer(required=False)


class MetricUpdateSerializer(WorkflowConfigUpdateSerializer):
    monitorIds = serializers.ListField(
        child=serializers.IntegerField(min_value=1), required=False, allow_empty=True
    )
    environments = serializers.ListField(
        child=serializers.CharField(max_length=64),
        required=False,
        allow_empty=True,
        max_length=1,
        help_text="The environment to run in, at most one. `[]` means all environments.",
    )

    def scope(self, config: SeerWorkflowConfig) -> ScopeSelection | None:
        monitor_ids = self.validated_data.get("monitorIds")
        return None if monitor_ids is None else SelectedMonitors(tuple(monitor_ids))


UPDATE_SERIALIZERS: dict[str, type[WorkflowConfigUpdateSerializer]] = {
    SeerWorkflowStrategy.SCHEDULED_INVESTIGATION.value: ScheduledUpdateSerializer,
    SeerWorkflowStrategy.TRIGGERED_INVESTIGATION.value: TriggeredUpdateSerializer,
    SeerWorkflowStrategy.BREACHED_METRIC_INVESTIGATION.value: MetricUpdateSerializer,
}


@dataclass(frozen=True)
class WorkflowConfigLastRun:
    config_id: int
    last_run_at: datetime | None
    last_run_status: str | None


def _check_project_access(
    project_ids: Sequence[int],
    *,
    request: Request,
    organization: Organization,
    endpoint: OrganizationEndpoint,
) -> str | None:
    """
    Check the caller can read every project in a list. Returns a user-facing denial
    detail, or None when access is allowed.

    - Every explicit project in ``projectIds`` must be active in the organization,
      and the caller must have read access to it.
    - Requesting all projects with ``[-1]`` requires global access.
    """
    if set(project_ids) == ALL_ACCESS_PROJECTS:
        if not request.access.has_global_access:
            return "Requesting all projects requires global access"
    elif project_ids:
        # Raises PermissionDenied unless every project is active and accessible.
        requested = endpoint.get_projects(request, organization, project_ids=set(project_ids))
        for project in requested:
            if not request.access.has_project_scope(project, "project:read"):
                # TODO(aliu): unreachable unless the endpoint permission class is looser
                return f"You do not have access to project {project.id}"

    return None


def _readable_project_ids(
    request: Request, organization: Organization, endpoint: OrganizationEndpoint
) -> set[int]:
    return {
        project.id
        for project in endpoint.get_projects(request, organization, include_all_accessible=True)
        if request.access.has_project_scope(project, "project:read")
    }


def _with_no_access_project_ids(
    project_ids: Sequence[int],
    curr_project_ids: Sequence[int],
    *,
    request: Request,
    organization: Organization,
    endpoint: OrganizationEndpoint,
) -> list[int]:
    """
    Return the requested projects plus the current ones the caller can't read, so a
    replace keeps projects outside the caller's access. Inputs must be pre-validated
    as active projects in the organization.
    """
    if not curr_project_ids:
        return sorted(set(project_ids))
    readable = _readable_project_ids(request, organization, endpoint)
    return sorted(set(project_ids) | (set(curr_project_ids) - readable))


def _with_no_access_monitor_ids(
    monitor_ids: Sequence[int],
    curr_monitors: Sequence[ConnectedMonitor],
    *,
    request: Request,
    organization: Organization,
    endpoint: OrganizationEndpoint,
) -> list[int]:
    """
    Return the requested monitors plus the current ones in projects the caller can't
    read. ``curr_monitors`` are the active monitors currently connected.
    """
    if not curr_monitors:
        return sorted(set(monitor_ids))
    readable = _readable_project_ids(request, organization, endpoint)
    return sorted(
        set(monitor_ids) | {m.monitor_id for m in curr_monitors if m.project_id not in readable}
    )


MAX_LAST_RUN_PERIOD = timedelta(days=365)


class WorkflowConfigListQuerySerializer(serializers.Serializer):
    strategy = serializers.ListField(
        child=serializers.ChoiceField(choices=sorted(SEER_CONFIGURABLE_WORKFLOW_STRATEGIES)),
        required=False,
        help_text="Only automations of these types.",
    )
    createdBy = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        required=False,
        help_text="Only automations created by these user IDs.",
    )
    query = serializers.CharField(
        required=False,
        allow_blank=True,
        help_text="Only automations whose name contains this text, ignoring case.",
    )
    lastRun = serializers.CharField(
        required=False,
        help_text="Only automations that last ran within this period, in the same format as `statsPeriod` (for example `24h` or `7d`), or that have `never` run.",
    )

    def validate_lastRun(self, value: str) -> timedelta | Literal["never"]:
        if value == "never":
            return "never"
        period = parse_stats_period(value)
        if period is None or period > MAX_LAST_RUN_PERIOD:
            raise serializers.ValidationError("Use a period such as `24h` or `7d`, or `never`.")
        return period


@cell_silo_endpoint
@extend_schema(tags=["Seer"])
class OrganizationSeerWorkflowConfigsEndpoint(OrganizationEndpoint):
    owner = ApiOwner.ML_AI
    publish_status = {"GET": ApiPublishStatus.PRIVATE, "POST": ApiPublishStatus.PRIVATE}
    permission_classes = (SeerWorkflowConfigEditPermission,)
    enforce_rate_limit = True
    rate_limits = RateLimitConfig(
        limit_overrides={
            "POST": {
                RateLimitCategory.USER: RateLimit(limit=5, window=60),
                RateLimitCategory.ORGANIZATION: RateLimit(limit=20, window=60 * 60),
            },
        }
    )

    @extend_schema(
        operation_id="List Seer automation workflows",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            CursorQueryParam,
            OpenApiParameter(
                name="id",
                type=int,
                location=OpenApiParameter.QUERY,
                many=True,
                explode=True,
                description="Filter by config IDs. Repeat the parameter for multiple IDs.",
            ),
            OrganizationParams.PROJECT,
            WorkflowConfigListQuerySerializer,
        ],
        responses={
            200: inline_sentry_response_serializer(
                "SeerWorkflowConfigs", SeerWorkflowConfigsResponse
            ),
            400: inline_sentry_response_serializer(
                "SeerWorkflowConfigListError", WorkflowConfigListErrorResponse
            ),
        },
    )
    def get(self, request: Request, organization: Organization) -> Response:
        """List saved Seer automation workflows.

        The ``configs`` list contains the current page; pagination links are in headers.
        Filter by config IDs with ``?id=123&id=456``; omit ``id`` to list all configs.
        ``project``, ``strategy``, ``createdBy``, ``query`` and ``lastRun`` narrow the
        list further; an automation must match every filter given. ``project`` keeps
        automations set up for any of those projects or for all projects.
        Invalid IDs return 400; no visible matches return ``{"configs": []}``.
        ``projects`` is ``[-1]`` for all projects, ``[]`` for no projects, or a list
        of selected active project IDs accessible to the caller. An empty
        ``environments`` list means all environments; otherwise it contains names.
        ``filters`` contains strategy-specific filters. ``seededDefault`` records
        the seeded strategy even after edits.
        ``outputPolicy`` is the saved, opaque policy document.
        ``slackChannel`` contains the integration ID, the saved destination ID, and
        the saved label. It is null when no destination is configured.
        ``name`` is the user-supplied name, omitted if unset.
        ``createdBy`` is the ID of the user who created the config, omitted if unset.
        ``updatedBy`` is the ID of the user who last changed it, omitted if unset.
        ``nextFireAt`` is when the automation next starts a run on its schedule, or null
        if it isn't scheduled to run.
        ``dateLastRun`` is the latest visible run's creation time and ``lastRunStatus``
        is its status (null for older runs that predate status tracking). Both are
        omitted if no runs are visible under the runs endpoint's project-scope rules.
        """
        if not features.has("organizations:seer-automations", organization, actor=request.user):
            raise NotFound

        try:
            config_ids = to_valid_int_id_list("id", request.query_params.getlist("id"))
        except ValidationError as error:
            return Response({"detail": error.detail}, status=400)
        query = WorkflowConfigListQuerySerializer(data=request.GET)
        query.is_valid(raise_exception=True)

        projects = self.get_projects(request, organization, project_ids={ALL_ACCESS_PROJECT_ID})
        configs = SeerWorkflowConfig.objects.filter(
            organization=organization, strategy__in=SEER_CONFIGURABLE_WORKFLOW_STRATEGIES
        )
        if config_ids:
            configs = configs.filter(id__in=config_ids)
        requested_projects = self.get_requested_project_params_unchecked(request)
        if requested_projects.has_values and not requested_projects.has_all_projects_sentinel:
            project_ids = [project.id for project in self.get_projects(request, organization)]
            in_projects = Q(filters__all_projects=True)
            for strategy, definition in DEFINITIONS.items():
                in_projects |= Q(strategy=strategy) & definition.scoped_to(project_ids)
            configs = configs.filter(in_projects)
        if strategies := query.validated_data.get("strategy"):
            configs = configs.filter(strategy__in=strategies)
        if creator_ids := query.validated_data.get("createdBy"):
            configs = configs.filter(backing_workflow__created_by_id__in=creator_ids)
        if name := query.validated_data.get("query"):
            configs = configs.filter(backing_workflow__name__icontains=name)
        if last_run := query.validated_data.get("lastRun"):
            runs = SeerWorkflowRun.objects.filter(
                organization=organization, workflow_config__isnull=False
            )
            if not request.access.has_global_access:
                runs = runs.filter(
                    extras__snapshot__project_ids__contained_by=[p.id for p in projects]
                )
            if last_run == "never":
                configs = configs.exclude(id__in=runs.values("workflow_config_id"))
            else:
                recent_runs = runs.filter(date_added__gte=timezone.now() - last_run)
                configs = configs.filter(id__in=recent_runs.values("workflow_config_id"))
        return self.paginate(
            request=request,
            queryset=configs,
            order_by="id",
            paginator_cls=OffsetPaginator,
            on_results=partial(
                serialize_workflow_configs,
                accessible_project_ids=[p.id for p in projects],
                has_global_access=request.access.has_global_access,
            ),
        )

    @extend_schema(
        operation_id="Create a Seer automation workflow",
        parameters=[GlobalParams.ORG_ID_OR_SLUG],
        request=PolymorphicProxySerializer(
            component_name="SeerWorkflowConfigCreate",
            serializers=dict(CREATE_SERIALIZERS),
            resource_type_field_name="strategy",
        ),
        responses={
            201: inline_sentry_response_serializer(
                "SeerWorkflowConfig", SeerWorkflowConfigResponse
            ),
            400: RESPONSE_BAD_REQUEST,
        },
    )
    def post(self, request: Request, organization: Organization) -> Response:
        """Create a Seer automation workflow.

        ``strategy`` and ``serviceAccount`` are required, and ``strategy`` decides which
        other fields the body takes; a field the strategy doesn't take is rejected.
        ``enabled`` defaults to true and ``environments`` to all. ``name`` is optional. Omitting ``projectIds`` selects
        no projects. Use ``[-1]`` for all projects.

        Metric automations (``breached_metric_investigation``) take ``monitorIds``
        instead of ``projectIds``; their projects come from the connected monitors, and
        the caller needs read access to each monitor's project.

        ``serviceAccount`` sets the scopes and projects investigations run with, on a
        service account created for the automation. ``scopes`` must include
        ``seer:write``, which starting an investigation needs. An optional ``slackChannel``
        announces each run in a channel or a direct message to a user. Provide an
        ``integrationId`` and a ``channelId`` or ``channelName``. Both fields accept
        channels and users. Name lookup strips leading ``#`` or ``@`` and checks channels
        before users, as Slack alerts do. When both ID and name are supplied, they must match.
        The saved label follows Slack alerts. Name-only entry adds ``#`` or ``@`` to
        the submitted name. When an ID is supplied, the label is the submitted or
        resolved name with the prefix removed.

        Scheduled investigations (``scheduled_investigation``) take ``actionSettings``
        (a ``prompt`` or a ``skill``) and require ``cronSchedules``: a non-empty list of
        ``crontab`` and the IANA ``timezone`` it is evaluated in, which defaults to UTC.
        Only the first schedule runs for now.

        Triggered automations (``triggered_investigation``) run a ``prompt`` from
        ``actionSettings`` when one of their ``triggers`` (such as ``issue.created`` or
        ``issue.resolved``) happens to any issue in ``projectIds``, or to an issue from one of
        ``monitorIds``.

        The number of automations per organization is capped, and creation is rate
        limited. A create the caller isn't allowed to make returns a 403. One that is
        rejected, such as reaching the cap, returns a 400 whose detail says why. Returns
        the new config in the same shape as an item in ``configs``.
        """
        if not features.has("organizations:seer-automations", organization, actor=request.user):
            raise NotFound

        strategy_choice = StrategySerializer(data=request.data)
        if not strategy_choice.is_valid():
            return Response(strategy_choice.errors, status=400)
        serializer = CREATE_SERIALIZERS[strategy_choice.validated_data["strategy"]](
            data=request.data
        )
        if not serializer.is_valid():
            return Response(serializer.errors, status=400)
        data = serializer.validated_data

        denied = _check_project_access(
            serializer.scope_project_ids(organization),
            request=request,
            organization=organization,
            endpoint=self,
        )
        if denied is not None:
            raise PermissionDenied(detail=denied)

        check_can_grant_service_account(data["serviceAccount"], request, organization, self)
        slack_destination = SlackChannelSerializer.resolve_slack_destination(data, organization)
        try:
            workflow = serializer.create_workflow(
                organization,
                created_by_id=acting_user_id(request.user),
                slack_destination=slack_destination,
            )
        except (WorkflowUpdateError, PydanticValidationError) as e:
            logger.info(
                "seer.workflow_config.create_rejected",
                extra={
                    "organization_id": organization.id,
                    "strategy": data["strategy"],
                    "reason": str(e),
                },
            )
            return Response({"detail": _rejection_detail(e)}, status=400)

        account = workflow.get_service_account()
        if account is not None:
            audit_service_account(self, request, organization, account, "SERVICE_ACCOUNT_ADD")

        projects = self.get_projects(request, organization, include_all_accessible=True)
        result = serialize_workflow_configs(
            [workflow.get_config()],
            accessible_project_ids=[p.id for p in projects],
            has_global_access=request.access.has_global_access,
            accounts=[account] if account else (),
        )
        return Response(result["configs"][0], status=201)


@cell_silo_endpoint
@extend_schema(tags=["Seer"])
class OrganizationSeerWorkflowConfigDetailsEndpoint(OrganizationEndpoint):
    owner = ApiOwner.ML_AI
    publish_status = {
        "GET": ApiPublishStatus.PRIVATE,
        "PUT": ApiPublishStatus.PRIVATE,
        "DELETE": ApiPublishStatus.PRIVATE,
    }
    permission_classes = (SeerWorkflowConfigEditPermission,)

    def serialize(
        self,
        request: Request,
        organization: Organization,
        config: SeerWorkflowConfig,
        account: RpcServiceAccount | None = None,
    ) -> SeerWorkflowConfigResponse:
        projects = self.get_projects(request, organization, include_all_accessible=True)
        return serialize_workflow_configs(
            [config],
            accessible_project_ids=[p.id for p in projects],
            has_global_access=request.access.has_global_access,
            accounts=[account] if account else (),
        )["configs"][0]

    @extend_schema(
        operation_id="Retrieve a Seer automation workflow",
        parameters=[GlobalParams.ORG_ID_OR_SLUG],
        responses={
            200: inline_sentry_response_serializer(
                "SeerWorkflowConfig", SeerWorkflowConfigResponse
            ),
        },
    )
    def get(self, request: Request, organization: Organization, config_id: str) -> Response:
        """Retrieve a saved Seer automation workflow by ID.

        The response has the same shape as an item in the list endpoint's ``configs``.
        """
        if not features.has("organizations:seer-automations", organization, actor=request.user):
            raise NotFound

        try:
            config = SeerWorkflowConfig.objects.get(
                id=to_valid_int_id("config_id", config_id),
                organization=organization,
                strategy__in=SEER_CONFIGURABLE_WORKFLOW_STRATEGIES,
            )
        except (ValueError, SeerWorkflowConfig.DoesNotExist) as e:
            raise NotFound from e

        return Response(self.serialize(request, organization, config))

    @extend_schema(
        operation_id="Update a Seer automation workflow",
        parameters=[GlobalParams.ORG_ID_OR_SLUG],
        request=PolymorphicProxySerializer(
            component_name="SeerWorkflowConfigUpdate",
            serializers=list(UPDATE_SERIALIZERS.values()),
            resource_type_field_name=None,
        ),
        responses={
            200: inline_sentry_response_serializer(
                "SeerWorkflowConfig", SeerWorkflowConfigResponse
            ),
            400: RESPONSE_BAD_REQUEST,
        },
    )
    def put(self, request: Request, organization: Organization, config_id: str) -> Response:
        """Update a saved Seer automation workflow.

        Only the fields sent are changed. The automation's strategy decides which
        fields the body takes; a field it doesn't take is rejected. ``projectIds`` replaces the projects the
        caller can access; selected projects the caller can't access are kept.

        - The same project-access rules apply here AND to the associated projects of ``monitorIds``.
        - Changing the projects of a config that covers all projects requires global
          access.
        - ``monitorIds`` replaces the monitors of a metric or triggered automation and is
          rejected for other strategies.
        - For a triggered automation, ``projectIds`` and ``monitorIds`` each leave the other
          unchanged, except that ``[-1]`` also disconnects its monitors.
        - ``triggers`` replaces the triggers that start a triggered automation and
          is rejected for other strategies.
        - Enabling or pausing requires access to every project the config covers.
        - ``environments`` replaces the environments the automation covers; ``[]``
          selects all environments. Like enabling, changing them requires access to
          every project the config covers; sending the current value is a no-op.
        - ``serviceAccount`` replaces the scopes and projects of the automation's service
          account. Like ``projectIds``, the account's projects the caller can't access are
          kept, and scopes can't be added while any are.
        - ``slackChannel`` replaces the destination for future runs. Send null to clear it.
          Provide an ``integrationId`` and a ``channelId`` or ``channelName``. When both
          are supplied, the name must match the channel or user at that ID.
          Editing it requires access to every project covered by the automation.
        - ``name`` renames the config. It is trimmed and must be non-empty.
        - ``actionSettings`` replaces the settings the strategy's action takes, such as a
          scheduled investigation's ``prompt`` or ``skill``. Like enabling, changing them
          requires access to every project the config covers; sending the current value
          is a no-op.
        - ``cronSchedules`` replaces the schedules of a scheduled investigation and is
          rejected for other strategies. It can't be empty, and only the first schedule
          runs for now. Each has a ``crontab`` and the IANA ``timezone`` it is evaluated
          in, which defaults to UTC. Like enabling, changing the schedules requires access
          to every project the config covers; sending the current value is a no-op.

        An update the caller isn't allowed to make returns a 403. One the automation
        rejects returns a 400 whose detail says why. Returns the updated config in the
        same shape as an item in the list endpoint's ``configs``.
        """
        if not features.has("organizations:seer-automations", organization, actor=request.user):
            raise NotFound

        try:
            config = SeerWorkflowConfig.objects.get(
                id=to_valid_int_id("config_id", config_id),
                organization=organization,
                strategy__in=SEER_CONFIGURABLE_WORKFLOW_STRATEGIES,
            )
        except (ValueError, SeerWorkflowConfig.DoesNotExist) as e:
            raise NotFound from e

        serializer = UPDATE_SERIALIZERS[config.strategy](data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=400)
        workflow = SeerWorkflow(config_id=config.id, organization_id=organization.id)

        enabled: bool | None = serializer.validated_data.get("enabled")
        project_ids: list[int] | None = serializer.validated_data.get("projectIds")
        monitor_ids: list[int] | None = serializer.validated_data.get("monitorIds")
        name: str | None = serializer.validated_data.get("name")
        # None means not sent; an empty list selects all environments.
        environments: list[str] | None = serializer.validated_data.get("environments")
        action_settings: dict[str, Any] | None = serializer.validated_data.get("actionSettings")
        # None means not sent.
        cron_schedules: list[dict[str, str]] | None = serializer.validated_data.get("cronSchedules")
        triggers: list[str] | None = serializer.validated_data.get("triggers")

        denied = _check_project_access(
            [
                *(project_ids or []),
                *get_monitor_project_ids(monitor_ids or [], organization),
            ],
            request=request,
            organization=organization,
            endpoint=self,
        )
        if denied is not None:
            raise PermissionDenied(detail=denied)

        grant: SeerServiceAccountGrant | None = serializer.validated_data.get("serviceAccount")
        if grant is not None:
            check_can_grant_service_account(grant, request, organization, self)
        edit_destination = "slackChannel" in serializer.validated_data
        destination = SlackChannelSerializer.resolve_slack_destination(
            serializer.validated_data, organization
        )
        applied_grant: SeerServiceAccountGrant | None = None

        # Updates are done in one txn. Error cases must raise instead of early return,
        # so the transaction can rollback.
        try:
            with workflow.update_config() as update:
                config_filters = SeerWorkflowFilters.parse_obj(update.config.filters)
                config_all_projects = config_filters.all_projects
                # Clients may resend the stored environments on every save; that is not a change.
                environments_changed = (
                    environments is not None
                    and environments != update.definition.environments(update.config)
                )
                # Nor is resending the stored cron schedules or triggers.
                trigger_settings: dict[str, Any] | None = None
                if cron_schedules is not None:
                    trigger_settings = ScheduleSettings(cron_schedules=cron_schedules).dict()
                trigger_settings_changed = (
                    trigger_settings is not None
                    and trigger_settings
                    != SeerWorkflowConfigExtras.parse_obj(update.config.extras).trigger_settings
                )
                triggers_changed = (
                    triggers is not None
                    and update.config.backing_workflow is not None
                    and set(triggers)
                    != set(TriggeredDefinition().triggers(update.config.backing_workflow))
                )
                # Nor is resending the stored prompt or skill.
                action_settings_changed = (
                    action_settings is not None and action_settings != workflow.action_settings
                )

                if (
                    enabled is not None
                    or environments_changed
                    or action_settings_changed
                    or trigger_settings_changed
                    or triggers_changed
                    or edit_destination
                ):
                    denied = _check_project_access(
                        (
                            [ALL_ACCESS_PROJECT_ID]
                            if config_all_projects
                            else workflow.get_project_ids()
                        ),
                        request=request,
                        organization=organization,
                        endpoint=self,
                    )
                    if denied is not None:
                        raise PermissionDenied(detail=denied)

                if enabled is not None:
                    update.set_enabled(enabled)

                if environments is not None:
                    update.set_environments(environments)

                scope = serializer.scope(update.config)
                if scope is not None:
                    if isinstance(scope, SelectedProjects):
                        # Replace only what the caller can see; keep current projects they can't.
                        scope = SelectedProjects(
                            project_ids=tuple(
                                _with_no_access_project_ids(
                                    scope.project_ids,
                                    workflow.get_project_ids(),
                                    request=request,
                                    organization=organization,
                                    endpoint=self,
                                )
                            )
                        )
                    elif isinstance(scope, SelectedMonitors):
                        # Replace only what the caller can see; keep monitors in projects they can't.
                        scope = SelectedMonitors(
                            tuple(
                                _with_no_access_monitor_ids(
                                    scope.monitor_ids,
                                    get_definition(config.strategy)
                                    .connected_monitors([update.config])
                                    .get(config.id, []),
                                    request=request,
                                    organization=organization,
                                    endpoint=self,
                                )
                            )
                        )
                    update.set_scope(scope)
                    # Narrowing an all-projects config drops future projects the caller may
                    # not see, so it needs the same global access as selecting all projects.
                    if (
                        config_all_projects
                        and not SeerWorkflowFilters.parse_obj(update.config.filters).all_projects
                        and not request.access.has_global_access
                    ):
                        raise PermissionDenied(
                            detail="You do not have permission to narrow this config's project scope"
                        )

                if grant is not None:
                    current_grant = update.current_service_account_grant()
                    no_access_project_ids = _no_access_service_account_project_ids(
                        current_grant, request=request, organization=organization, endpoint=self
                    )
                    _check_can_replace_service_account_grant(
                        grant, current_grant, no_access_project_ids, request
                    )
                    grant = replace(grant, project_ids=[*grant.project_ids, *no_access_project_ids])
                    if update.set_service_account_grant(grant):
                        applied_grant = grant

                if name is not None:
                    update.set_name(name)

                if action_settings is not None:
                    update.set_action_settings(action_settings)

                if trigger_settings is not None and trigger_settings_changed:
                    update.set_trigger_settings(trigger_settings)

                if triggers is not None:
                    update.set_triggers([IssueTrigger(trigger) for trigger in triggers])

                if edit_destination:
                    extras = SeerWorkflowConfigExtras.parse_obj(update.config.extras)
                    extras.slack_destination = destination
                    update.set_extras(extras)

                if update.changed:
                    user_id = acting_user_id(request.user)
                    extras = SeerWorkflowConfigExtras.parse_obj(update.config.extras)
                    extras.updated_by = "bot" if user_id is None else user_id
                    update.set_extras(extras)

        except (WorkflowUpdateError, PydanticValidationError) as e:
            logger.info(
                "seer.workflow_config.update_rejected",
                extra={
                    "organization_id": organization.id,
                    "config_id": workflow.config_id,
                    "reason": str(e),
                },
            )
            return Response({"detail": _rejection_detail(e)}, status=400)

        account: RpcServiceAccount | None = None
        if grant is not None:
            account = workflow.get_service_account()
            if applied_grant is not None and account is None:
                logger.warning(
                    "seer.workflow_config.service_account_missing_after_update",
                    extra={"organization_id": organization.id, "config_id": workflow.config_id},
                )
            elif applied_grant is not None and account is not None:
                # The saved grant, since control may not have applied it yet.
                account = account.copy(
                    update={
                        "scope_list": list(applied_grant.scopes),
                        "project_ids": list(applied_grant.project_ids),
                        "all_projects": applied_grant.all_projects,
                    }
                )
                audit_service_account(self, request, organization, account, "SERVICE_ACCOUNT_EDIT")

        config = workflow.get_config()
        return Response(self.serialize(request, organization, config, account))

    @extend_schema(
        operation_id="Delete a Seer automation workflow",
        parameters=[GlobalParams.ORG_ID_OR_SLUG],
        responses={204: None},
    )
    def delete(self, request: Request, organization: Organization, config_id: str) -> Response:
        """Delete a saved Seer automation workflow.

        Requires global access. The config's runs and service account are deleted too.
        """
        if not features.has("organizations:seer-automations", organization, actor=request.user):
            raise NotFound

        if not request.access.has_global_access:
            raise PermissionDenied(detail="Deleting an automation requires global access")

        try:
            config = SeerWorkflowConfig.objects.get(
                id=to_valid_int_id("config_id", config_id),
                organization=organization,
                strategy__in=SEER_CONFIGURABLE_WORKFLOW_STRATEGIES,
            )
        except (ValueError, SeerWorkflowConfig.DoesNotExist) as e:
            raise NotFound from e

        workflow = SeerWorkflow(config_id=config.id, organization_id=organization.id)
        account = workflow.get_service_account()
        workflow.delete()
        if account is not None:
            audit_service_account(self, request, organization, account, "SERVICE_ACCOUNT_REMOVE")
        return Response(status=204)


class ManualRunSerializer(serializers.Serializer):
    configId = serializers.IntegerField(min_value=1, max_value=I64_MAX)


class ManualRunResponse(TypedDict):
    runId: str


@cell_silo_endpoint
@extend_schema(tags=["Seer"])
class OrganizationSeerWorkflowManualRunEndpoint(OrganizationEndpoint):
    owner = ApiOwner.ML_AI
    publish_status = {"POST": ApiPublishStatus.PRIVATE}
    permission_classes = (SeerWorkflowConfigPermission,)
    enforce_rate_limit = True
    rate_limits = RateLimitConfig(
        limit_overrides={"POST": {RateLimitCategory.USER: RateLimit(limit=5, window=60)}}
    )

    @extend_schema(
        operation_id="Run a Seer automation workflow now",
        parameters=[GlobalParams.ORG_ID_OR_SLUG],
        request=ManualRunSerializer,
        responses={
            201: inline_sentry_response_serializer("SeerWorkflowManualRun", ManualRunResponse),
            400: RESPONSE_BAD_REQUEST,
        },
    )
    def post(self, request: Request, organization: Organization) -> Response:
        """Run a scheduled investigation now, on behalf of the caller, even while it is paused.

        Like enabling, it requires access to every project the automation covers.
        """
        if not features.has("organizations:seer-automations", organization, actor=request.user):
            raise NotFound

        serializer = ManualRunSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=400)

        try:
            config = SeerWorkflowConfig.objects.get(
                id=serializer.validated_data["configId"],
                organization=organization,
                strategy=SeerWorkflowStrategy.SCHEDULED_INVESTIGATION,
            )
        except SeerWorkflowConfig.DoesNotExist as e:
            raise NotFound from e

        workflow = SeerWorkflow(config_id=config.id, organization_id=organization.id)
        try:
            with lock_config(organization.id, config.id) as locked:
                denied = _check_project_access(
                    [ALL_ACCESS_PROJECT_ID]
                    if workflow.filters.all_projects
                    else workflow.get_project_ids(),
                    request=request,
                    organization=organization,
                    endpoint=self,
                )
                if denied is not None:
                    raise PermissionDenied(detail=denied)
                result = ScheduleDefinition().admit_manual_run(locked, acting_user_id(request.user))
        except SeerWorkflowConfig.DoesNotExist as e:
            raise NotFound from e
        metrics.incr(
            "seer.workflow.manual_run",
            tags={"outcome": result.outcome, "reason": result.reason or "none"},
            sample_rate=1.0,
        )
        logger.info(
            "seer.workflow.manual_run",
            extra={
                "organization_id": organization.id,
                "config_id": config.id,
                "user_id": acting_user_id(request.user),
                "outcome": result.outcome,
                "reason": result.reason,
                "run_id": result.run.id if result.run else None,
            },
        )
        if result.outcome != "accepted" or result.run is None:
            return Response({"detail": "Couldn't run the automation."}, status=400)
        return Response(ManualRunResponse(runId=str(result.run.id)), status=201)


def serialize_workflow_configs(
    configs: Sequence[SeerWorkflowConfig],
    *,
    accessible_project_ids: Sequence[int],
    has_global_access: bool,
    accounts: Sequence[RpcServiceAccount] = (),
) -> SeerWorkflowConfigsResponse:
    """``accounts`` override the cell replicas, which may lag a write in this request."""
    prefetch_related_objects(configs, "backing_workflow")
    accessible = set(accessible_project_ids)
    service_accounts = get_config_service_accounts(configs, accessible_project_ids=accessible) | {
        account.id: SeerServiceAccountResponse(
            serviceAccountId=str(account.id),
            scopes=sorted(account.scope_list),
            projectIds=[
                project_id for project_id in account.project_ids if project_id in accessible
            ],
            allProjects=account.all_projects,
        )
        for account in accounts
    }
    selected_projects = get_selected_project_ids(
        configs, accessible_project_ids=accessible_project_ids
    )
    connected_monitors = {
        config_id: monitors
        for definition in DEFINITIONS.values()
        for config_id, monitors in definition.connected_monitors(
            configs, project_filter=accessible_project_ids
        ).items()
    }
    last_runs = get_config_last_runs(
        configs,
        accessible_project_ids=accessible_project_ids,
        has_global_access=has_global_access,
    )
    last_runs_by_config_id = {run.config_id: run for run in last_runs}
    triggers = get_scheduled_triggers(configs)
    action_settings = SeerWorkflow.action_settings_bulk(configs)
    return {
        "configs": [
            serialize_workflow_config(
                config,
                selected_project_ids=selected_projects[config.id],
                connected_monitors=connected_monitors.get(config.id, []),
                last_run=last_runs_by_config_id.get(config.id),
                service_account=(
                    service_accounts.get(config.service_account_id)
                    if config.service_account_id
                    else None
                ),
                trigger=triggers.get(config.id),
                action_settings=action_settings.get(config.id, SeerInvestigationActionData()),
            )
            for config in configs
        ]
    }


def get_selected_project_ids(
    configs: Sequence[SeerWorkflowConfig], *, accessible_project_ids: Sequence[int]
) -> defaultdict[int, list[int]]:
    selected_projects: defaultdict[int, list[int]] = defaultdict(list)
    links = SeerWorkflowConfigProject.objects.filter(
        config__in=configs, project_id__in=accessible_project_ids
    ).order_by("project_id")
    for config_id, project_id in links.values_list("config_id", "project_id"):
        selected_projects[config_id].append(project_id)
    return selected_projects


def get_config_last_runs(
    configs: Sequence[SeerWorkflowConfig],
    *,
    accessible_project_ids: Sequence[int],
    has_global_access: bool,
) -> list[WorkflowConfigLastRun]:
    runs = SeerWorkflowRun.objects.filter(
        workflow_config_id=OuterRef("id"), organization_id=OuterRef("organization_id")
    )
    if not has_global_access:
        runs = runs.filter(extras__snapshot__project_ids__contained_by=list(accessible_project_ids))
    latest_run = runs.order_by("-date_added", "-id")
    last_runs = (
        SeerWorkflowConfig.objects.filter(id__in=[config.id for config in configs])
        .annotate(
            last_run_at=Subquery(latest_run.values("date_added")[:1]),
            last_run_status=Subquery(latest_run.values("status")[:1]),
        )
        .values_list("id", "last_run_at", "last_run_status")
    )
    return [
        WorkflowConfigLastRun(
            config_id=config_id, last_run_at=last_run_at, last_run_status=last_run_status
        )
        for config_id, last_run_at, last_run_status in last_runs
    ]


def get_scheduled_triggers(
    configs: Sequence[SeerWorkflowConfig],
) -> dict[int, ScheduledTriggerInfo]:
    """Each config's Cadence trigger, keyed by config id. Configs without one are left out."""
    by_organization: defaultdict[int, list[int]] = defaultdict(list)
    for config in configs:
        by_organization[config.organization_id].append(config.id)
    return {
        config_id: info
        for organization_id, config_ids in by_organization.items()
        for config_id, info in get_schedules(
            organization_id=organization_id,
            trigger_type=ScheduledTriggerType.SEER_WORKFLOW,
            target_ids=config_ids,
        ).items()
    }


def serialize_workflow_config(
    config: SeerWorkflowConfig,
    *,
    selected_project_ids: list[int],
    connected_monitors: list[ConnectedMonitor],
    last_run: WorkflowConfigLastRun | None,
    service_account: SeerServiceAccountResponse | None,
    trigger: ScheduledTriggerInfo | None,
    action_settings: SeerInvestigationActionData,
) -> SeerWorkflowConfigResponse:
    filters = SeerWorkflowFilters.parse_obj(config.filters)
    extras = SeerWorkflowConfigExtras.parse_obj(config.extras)
    cron_schedules = (extras.trigger_settings or {}).get("cron_schedules")
    triggers = (
        TriggeredDefinition().triggers(config.backing_workflow)
        if config.strategy == SeerWorkflowStrategy.TRIGGERED_INVESTIGATION
        and config.backing_workflow is not None
        else None
    )
    if not is_scheduled(config.strategy):
        trigger = None
    monitor_ids = [m.monitor_id for m in connected_monitors if not m.all_issues]
    if filters.all_projects:
        project_ids = covered_project_ids = [ALL_ACCESS_PROJECT_ID]
    elif get_definition(config.strategy).scoped_by == "monitors":
        project_ids = sorted(m.project_id for m in connected_monitors if m.all_issues)
        covered_project_ids = sorted({m.project_id for m in connected_monitors})
    else:
        project_ids = covered_project_ids = selected_project_ids
    destination = extras.slack_destination
    result: SeerWorkflowConfigResponse = {
        "slackChannel": SlackChannelResponse(
            integrationId=str(destination.integration_id),
            channelId=destination.channel_id,
            channelName=destination.channel_name,
        )
        if destination
        else None,
        "id": str(config.id),
        "strategy": config.strategy,
        "enabled": AutomationDefinition.is_enabled(config),
        "version": config.version,
        "projects": covered_project_ids,
        "projectIds": project_ids,
        "monitorIds": monitor_ids,
        "serviceAccount": service_account,
        "environments": get_definition(config.strategy).environments(config),
        "filters": convert_dict_key_case(
            {
                key: value
                for key, value in config.filters.items()
                if key not in {"all_projects", "environments"}
            },
            snake_to_camel_case,
        ),
        "outputPolicy": config.output_policy,
        "seededDefault": extras.seeded_default,
        "actionSettings": action_settings,
        "cronSchedules": (
            None
            if cron_schedules is None
            else [
                CronScheduleResponse(
                    crontab=schedule["crontab"], timezone=schedule.get("timezone") or "UTC"
                )
                for schedule in cron_schedules
            ]
        ),
        "triggers": triggers,
        "nextFireAt": trigger.next_fire_at if trigger else None,
        "dateAdded": config.date_added,
        "dateUpdated": config.date_updated,
    }
    if last_run is not None and last_run.last_run_at is not None:
        result["dateLastRun"] = last_run.last_run_at
        result["lastRunStatus"] = last_run.last_run_status
    workflow = config.backing_workflow
    if workflow is not None:
        result["name"] = workflow.name
        if workflow.created_by_id is not None:
            result["createdBy"] = str(workflow.created_by_id)
    if extras.updated_by is not None:
        result["updatedBy"] = str(extras.updated_by)
    return result


def get_config_service_accounts(
    configs: Sequence[SeerWorkflowConfig], *, accessible_project_ids: Collection[int]
) -> dict[int, SeerServiceAccountResponse]:
    account_ids = {config.service_account_id for config in configs if config.service_account_id}
    if not account_ids:
        return {}
    project_ids: defaultdict[int, list[int]] = defaultdict(list)
    for account_id, project_id in ServiceAccountProjectReplica.objects.filter(
        service_account__service_account_id__in=account_ids,
        project_id__in=accessible_project_ids,
    ).values_list("service_account__service_account_id", "project_id"):
        project_ids[account_id].append(project_id)
    return {
        replica.service_account_id: {
            "serviceAccountId": str(replica.service_account_id),
            "scopes": sorted(replica.scope_list),
            "projectIds": sorted(project_ids[replica.service_account_id]),
            "allProjects": replica.all_projects,
        }
        for replica in ServiceAccountReplica.objects.filter(
            service_account_id__in=account_ids,
            organization_id__in={config.organization_id for config in configs},
        )
    }


def check_can_grant_service_account(
    grant: SeerServiceAccountGrant,
    request: Request,
    organization: Organization,
    endpoint: OrganizationEndpoint,
) -> None:
    # No service_account:write check: the automation owns the account, and requiring it
    # would stop Members from creating automations.
    if set(grant.scopes) - request.access.scopes:
        raise PermissionDenied("You can't give a service account scopes you don't have.")
    if grant.all_projects:
        _require_global_role(
            request,
            "Only a role with access to all projects can give a service account all projects.",
        )
    else:
        denied = _check_project_access(
            grant.project_ids, request=request, organization=organization, endpoint=endpoint
        )
        if denied is not None:
            raise PermissionDenied(denied)


def _require_global_role(request: Request, detail: str) -> None:
    role = request.access.role
    if role is None or not roles.get(role).is_global:
        raise PermissionDenied(detail)


def _no_access_service_account_project_ids(
    current: SeerServiceAccountGrant,
    *,
    request: Request,
    organization: Organization,
    endpoint: OrganizationEndpoint,
) -> list[int]:
    """The account's active projects the caller can't read."""
    if not current.project_ids:
        return []
    return list(
        Project.objects.filter(
            organization_id=organization.id,
            id__in=current.project_ids,
            status=ObjectStatus.ACTIVE,
        )
        .exclude(id__in=_readable_project_ids(request, organization, endpoint))
        .values_list("id", flat=True)
    )


def _check_can_replace_service_account_grant(
    grant: SeerServiceAccountGrant,
    current: SeerServiceAccountGrant,
    no_access_project_ids: Collection[int],
    request: Request,
) -> None:
    if current.all_projects and not grant.all_projects:
        _require_global_role(
            request,
            "Only a role with access to all projects can narrow a service account's projects.",
        )
    added_scopes = set(grant.scopes) - set(current.scopes) - REQUIRED_SERVICE_ACCOUNT_SCOPES
    if no_access_project_ids and added_scopes:
        raise PermissionDenied(
            "You can't add scopes to a service account that has projects you can't access."
        )


def audit_service_account(
    endpoint: OrganizationEndpoint,
    request: Request,
    organization: Organization,
    account: RpcServiceAccount,
    event: ServiceAccountAuditEvent,
) -> None:
    endpoint.create_audit_entry(
        request,
        organization=organization,
        target_object=account.id,
        event=audit_log.get_event_id(event),
        data={
            "name": account.name,
            "scopes": sorted(account.scope_list),
            "project_ids": [str(project_id) for project_id in account.project_ids],
            "all_projects": account.all_projects,
            "is_active": account.is_active,
        },
    )
