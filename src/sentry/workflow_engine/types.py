from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import IntEnum, StrEnum
from types import MappingProxyType
from typing import (
    TYPE_CHECKING,
    Any,
    ClassVar,
    Generic,
    Protocol,
    TypeAlias,
    TypedDict,
    TypeVar,
    final,
)
from uuid import UUID

from django.db.models import Q

from sentry.types.group import PriorityLevel

if TYPE_CHECKING:
    from sentry.anomaly_detection.evaluation.organization import AnomalyDecision
    from sentry.deletions.base import ModelRelation
    from sentry.eventstream.base import GroupState
    from sentry.issues.issue_occurrence import IssueOccurrence
    from sentry.issues.status_change_message import StatusChangeMessage
    from sentry.models.activity import Activity
    from sentry.models.environment import Environment
    from sentry.models.group import Group
    from sentry.models.groupassignee import GroupAssignee
    from sentry.models.organization import Organization
    from sentry.services.eventstore.models import GroupEvent
    from sentry.snuba.dataset import Dataset
    from sentry.snuba.models import ExtrapolationMode, SnubaQuery, SnubaQueryEventType
    from sentry.workflow_engine.endpoints.validators.base import BaseDetectorTypeValidator
    from sentry.workflow_engine.handlers.detector import BaseDetectorHandler
    from sentry.workflow_engine.models import Action, Detector
    from sentry.workflow_engine.models.data_condition import Condition
    from sentry.workflow_engine.models.data_source import DataSource
    from sentry.workflow_engine.preview import (
        ActionFilterPreviewBehavior,
        UnsupportedPreviewBehavior,
        WorkflowTriggerPreviewBehavior,
    )

T = TypeVar("T")

ERROR_DETECTOR_NAME = "Error Monitor"
ISSUE_STREAM_DETECTOR_NAME = "Issue Stream"
ALL_PROJECTS_DETECTOR_NAME = "Issue Stream: All Projects"

ActionId: TypeAlias = int
DataConditionGroupId: TypeAlias = int
DetectorId: TypeAlias = int
GroupId: TypeAlias = int
WorkflowId: TypeAlias = int


class AlertRuleNotDualWritten(Exception):
    pass


class DetectorException(Exception):
    pass


class ActionTargetNotFoundError(ValueError):
    """
    The action's target no longer exists, for example a Sentry App that was uninstalled.
    Retrying can't succeed until someone updates the action.
    """


class DetectorType(StrEnum):
    """Detector implementation identities. Values are persisted and used by the API."""

    ERROR = "error"
    ISSUE_STREAM = "issue_stream"
    ORGANIZATION_ACTIVITY = "organization_activity"
    METRIC_ISSUE = "metric_issue"
    MONITOR_CHECK_IN_FAILURE = "monitor_check_in_failure"
    UPTIME_DOMAIN_FAILURE = "uptime_domain_failure"
    PREPROD_SIZE_ANALYSIS = "preprod_size_analysis"
    SOURCEMAP_CONFIGURATION = "sourcemap_configuration"
    PERFORMANCE_SLOW_DB_QUERY = "performance_slow_db_query"
    PERFORMANCE_LARGE_HTTP_PAYLOAD = "performance_large_http_payload"
    QUERY_INJECTION_VULNERABILITY = "query_injection_vulnerability"
    ANOMALY_DETECTION = "anomaly_detection"


class WorkflowType(StrEnum):
    # A user-configured alert
    ALERT = "alert"

    # A workflow to support inbox notifications
    INBOX = "inbox"

    # A Seer automation's workflow, managed through the Seer automations API instead of Alerts
    SEER_INVESTIGATION = "seer_investigation"


class DetectorPriorityLevel(IntEnum):
    OK = 0
    LOW = PriorityLevel.LOW
    MEDIUM = PriorityLevel.MEDIUM
    HIGH = PriorityLevel.HIGH


# The unique key used to identify a group within a DataPacket result.
# For DataPackets that don't contain multiple values the key is just None.
# This is stored in 'DetectorState.detector_group_key'
DetectorGroupKey = str | None

DataConditionResult = DetectorPriorityLevel | int | float | bool | None


@dataclass(frozen=True)
class ConditionError:
    """
    Represents the failed evaluation of a data condition.
    Not intended to be detailed or comprehensive; code returning this
    is assumed to have already reported the error.

    A message is provided for clarity and to aid in debugging; a singleton placeholder
    value would also work, but would be less clear.
    """

    msg: str


@dataclass(frozen=True, kw_only=True)
class DetectorInvestigation:
    """A detector finding keyed by the trigger's occurrence UUID."""

    id: str
    decision: AnomalyDecision


type DetectorResult = IssueOccurrence | StatusChangeMessage | DetectorInvestigation | None


class _WorkflowEventLocalCache(TypedDict, total=False):
    group_assignees: Sequence[GroupAssignee]
    activity_environment: Environment | None


class OrganizationWorkflowEvent(Protocol):
    """Source identity for organization events, independent of issue/project models."""

    @property
    def organization_id(self) -> int: ...

    @property
    def event_id(self) -> UUID: ...


@dataclass(frozen=True)
class WorkflowEventData:
    event: GroupEvent | Activity | OrganizationWorkflowEvent
    group: Group | None = None
    group_state: GroupState | None = None
    # True when an issue transitions to the ESCALATING substatus for any reason.
    has_escalated: bool | None = None
    workflow_env: Environment | None = None
    organization: Organization | None = field(default=None, kw_only=True)

    # The cache field is used to deduplicate repeated work within the context
    # of a single event. This field violates the "frozen" requirement of the
    # "WorkflowEventData" type but it enables tightly scoped caching which does
    # not leak across workflow events.
    _cache: _WorkflowEventLocalCache = field(
        default_factory=lambda: _WorkflowEventLocalCache(), repr=False, compare=False, hash=False
    )

    def get_organization(self) -> Organization:
        from sentry.models.activity import Activity
        from sentry.services.eventstore.models import GroupEvent

        if isinstance(self.event, (GroupEvent, Activity)):
            source_organization_id = self.event.project.organization_id
            organization = self.organization or self.event.project.organization
        else:
            if self.organization is None:
                raise ValueError(
                    "Organization workflow events require explicit organization context"
                )
            source_organization_id = self.event.organization_id
            organization = self.organization
        if source_organization_id != organization.id:
            raise ValueError("Workflow event and organization must belong to the same organization")
        if self.group is not None and self.group.project_id != self.project_id:
            if self.group.project.organization_id != organization.id:
                raise ValueError("Workflow group and event must belong to the same organization")
        return organization

    @property
    def event_id(self) -> str:
        from sentry.models.activity import Activity
        from sentry.services.eventstore.models import GroupEvent

        if isinstance(self.event, GroupEvent):
            return self.event.event_id
        if isinstance(self.event, Activity):
            return str(self.event.id)
        return self.event.event_id.hex

    @property
    def project_id(self) -> int | None:
        from sentry.models.activity import Activity
        from sentry.services.eventstore.models import GroupEvent

        if isinstance(self.event, (GroupEvent, Activity)):
            return self.event.project_id
        return None

    @property
    def group_id(self) -> int | None:
        return self.group.id if self.group is not None else None

    def require_group(self) -> Group:
        if self.group is None:
            from sentry.workflow_engine.processors.evaluations import (
                DataConditionEvaluationException,
            )

            raise DataConditionEvaluationException("This operation requires an issue group")
        return self.group


@dataclass(frozen=True)
class ActionInvocation:
    """
    Represents a single invocation of a workflow action, containing all the information
    needed to route and execute the action through the appropriate handler.
    """

    event_data: WorkflowEventData
    action: Action
    detector: Detector
    notification_uuid: str
    # The workflow that triggered this action. An action may be associated
    # with multiple workflows; this is an arbitrary choice among them.
    workflow_id: WorkflowId


class ConfigTransformer(ABC):
    """
    A ConfigTransformer is used to transform the config between API and internal representations.
    """

    api_schema: dict[str, Any]

    @abstractmethod
    def from_api(self, config: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def to_api(self, config: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError


class UnsupportedActionEvent(ValueError):
    """The action handler cannot execute with the supplied event context."""


class ActionHandler:
    config_schema: ClassVar[dict[str, Any]]
    data_schema: ClassVar[dict[str, Any]]
    required_features: ClassVar[tuple[FeatureGate, ...]] = ()
    # Subclasses adding checks should extend their parent's validator tuples.
    event_validators: ClassVar[tuple[Callable[[WorkflowEventData], None], ...]] = ()
    invocation_validators: ClassVar[tuple[Callable[[ActionInvocation], None], ...]] = ()

    class Group(StrEnum):
        NOTIFICATION = "notification"
        TICKET_CREATION = "ticket_creation"
        OTHER = "other"

    group: ClassVar[Group]

    @classmethod
    def get_dedup_key(cls, action: Action) -> str:
        key_parts = [action.type]
        if action.integration_id:
            key_parts.append(str(action.integration_id))

        if action.config:
            config = action.config.copy()
            config.pop("target_display", None)
            key_parts.append(str(config))

        if action.data:
            data = action.data.copy()
            if "dynamic_form_fields" in data:
                data = data["dynamic_form_fields"]

            key_parts.append(str(data))

        return ":".join(key_parts)

    @classmethod
    def get_config_transformer(cls) -> ConfigTransformer | None:
        return None

    @classmethod
    def serialize_data(cls, data: dict[str, Any]) -> dict[str, Any]:
        from sentry.api.serializers.rest_framework.base import (
            convert_dict_key_case,
            snake_to_camel_case,
        )

        return convert_dict_key_case(data, snake_to_camel_case)

    @final
    @classmethod
    def validate_event_data(cls, event_data: WorkflowEventData) -> None:
        """Raise UnsupportedActionEvent for missing context, before dispatch or execution."""
        for validate in cls.event_validators:
            validate(event_data)

    @final
    @classmethod
    def validate_invocation(cls, invocation: ActionInvocation) -> None:
        """Validate context available only after detector resolution, before execution."""
        for validate in cls.invocation_validators:
            validate(invocation)

    @staticmethod
    def execute(invocation: ActionInvocation) -> None:
        # TODO - do we need to pass all of this data to an action?
        raise NotImplementedError


class DataSourceTypeHandler(ABC, Generic[T]):
    @staticmethod
    @abstractmethod
    def bulk_get_query_object(data_sources: list[DataSource]) -> dict[int, T | None]:
        """
        Bulk fetch related data-source models returning a dict of the
        `DataSource.id -> T`.
        """
        raise NotImplementedError

    @staticmethod
    @abstractmethod
    def related_model(instance: DataSource) -> list[ModelRelation]:
        """
        A list of deletion ModelRelations. The model relation query should map
        the source_id field within the related model to the
        `instance.source_id`.
        """
        raise NotImplementedError

    @staticmethod
    @abstractmethod
    def get_instance_limit(org: Organization) -> int | None:
        """
        Returns the maximum number of instances of this data source type for the organization.
        If None, there is no limit.
        """
        raise NotImplementedError

    @staticmethod
    @abstractmethod
    def get_current_instance_count(org: Organization) -> int:
        """
        Returns the current number of instances of this data source type for the organization.
        Only called if `get_instance_limit` returns a number >0
        """
        raise NotImplementedError

    @staticmethod
    @abstractmethod
    def get_relocation_model_name() -> str:
        """
        Returns the normalized model name (e.g., "sentry.querysubscription") for the model that
        source_id references. This is used during backup/relocation to map old PKs to new PKs.
        The format is "app_label.model_name" in lowercase.
        """
        raise NotImplementedError


class DataConditionHandler(Generic[T]):
    class Group(StrEnum):
        DETECTOR_TRIGGER = "detector_trigger"
        WORKFLOW_TRIGGER = "workflow_trigger"
        ACTION_FILTER = "action_filter"

    class Subgroup(StrEnum):
        ISSUE_ATTRIBUTES = "issue_attributes"
        FREQUENCY = "frequency"
        EVENT_ATTRIBUTES = "event_attributes"

    group: ClassVar[Group]
    subgroup: ClassVar[Subgroup]
    comparison_json_schema: ClassVar[dict[str, Any]]
    condition_result_schema: ClassVar[dict[str, Any]] = {}
    label_template = ""
    # Internal conditions can be provisioned by code, but not configured through APIs.
    is_internal: ClassVar[bool] = False

    @staticmethod
    def evaluate_value(value: T, comparison: Any) -> DataConditionResult:
        """
        Evaluate the value of a data condition.
        Any error that results in a failure to provide a correct result should
        raise a DataConditionEvaluationException.
        """
        raise NotImplementedError

    @classmethod
    def render_label(cls, condition_data: dict[str, Any], organization_id: int) -> str:
        return cls.label_template.format(**condition_data)

    @classmethod
    def validate_comparison(
        cls, comparison: dict[str, Any], organization: Organization
    ) -> dict[str, Any]:
        """
        Validate a comparison value beyond what `comparison_json_schema` can express.
        Runs at save time after schema validation.
        Raise `rest_framework.serializers.ValidationError` to reject.
        """
        return comparison


class WorkflowTriggerDataConditionHandler(DataConditionHandler[WorkflowEventData]):
    group = DataConditionHandler.Group.WORKFLOW_TRIGGER
    # DataCondition.get_condition_result() only evaluates booleans for workflow conditions.
    condition_result_schema = {"type": "boolean"}
    preview_behavior: ClassVar[WorkflowTriggerPreviewBehavior | UnsupportedPreviewBehavior]


class ActionFilterDataConditionHandler(DataConditionHandler[T]):
    group = DataConditionHandler.Group.ACTION_FILTER
    condition_result_schema = {"type": "boolean"}
    preview_behavior: ClassVar[ActionFilterPreviewBehavior | UnsupportedPreviewBehavior]


class DataConditionType(TypedDict):
    id: int | None
    comparison: int
    type: Condition
    condition_result: DetectorPriorityLevel
    condition_group_id: int


# TODO - Move this to snuba module
class SnubaQueryDataSourceType(TypedDict, total=False):
    query_type: SnubaQuery.Type
    dataset: Dataset
    query: str
    aggregate: str
    time_window: float
    resolution: float
    extrapolation_mode: ExtrapolationMode | None
    environment: Environment | None
    event_types: list[SnubaQueryEventType.EventType]


class WorkflowEngineAPIOperation(StrEnum):
    LIST = "list"
    DISCOVER = "discover"
    GET = "GET"
    POST = "POST"
    PUT = "PUT"
    DELETE = "DELETE"


@dataclass(frozen=True)
class FeatureGate:
    name: str


APIGate: TypeAlias = bool | FeatureGate


ALL_API_OPERATIONS_AVAILABLE: Mapping[WorkflowEngineAPIOperation, APIGate] = MappingProxyType(
    {operation: True for operation in WorkflowEngineAPIOperation}
)

NO_API_OPERATIONS_AVAILABLE: Mapping[WorkflowEngineAPIOperation, APIGate] = MappingProxyType(
    {operation: False for operation in WorkflowEngineAPIOperation}
)


class BaseWorkflowEngineSettings:
    DEFAULT_API_AVAILABILITY: ClassVar[Mapping[WorkflowEngineAPIOperation, APIGate]] = (
        ALL_API_OPERATIONS_AVAILABLE
    )

    api_availability: ClassVar[Mapping[WorkflowEngineAPIOperation, APIGate]] = (
        DEFAULT_API_AVAILABILITY
    )


class DetectorSettings(BaseWorkflowEngineSettings):
    handler: ClassVar[type[BaseDetectorHandler[Any, Any]] | None] = None
    validator: ClassVar[type[BaseDetectorTypeValidator] | None] = None
    # None preserves legacy detectors whose configuration is validated outside this model.
    config_schema: ClassVar[dict[str, Any] | None] = {}
    filter: ClassVar[Q | None] = None


DEFAULT_WORKFLOW_TYPE_LIMIT = 100


class NoWorkflowCreationLimit:
    pass


WorkflowCreationLimit: TypeAlias = int | NoWorkflowCreationLimit


class WorkflowSettings(BaseWorkflowEngineSettings):
    config_schema: ClassVar[dict[str, Any]] = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "Workflow Schema",
        "type": "object",
        "properties": {
            "frequency": {
                "description": "How often the workflow should fire for a Group (minutes)",
                "type": "integer",
                "minimum": 0,
            },
        },
        "additionalProperties": False,
    }

    @classmethod
    def get_creation_limit(cls, organization: Organization) -> WorkflowCreationLimit:
        return DEFAULT_WORKFLOW_TYPE_LIMIT


WorkflowActivityHandler: TypeAlias = Callable[["Group", "Activity", DetectorId | None], None]
