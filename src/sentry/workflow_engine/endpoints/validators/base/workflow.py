import builtins
from collections import Counter
from functools import cached_property
from typing import Any, NotRequired, TypedDict, TypeVar

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import router, transaction
from django.db.models import Exists
from rest_framework import serializers

from sentry import audit_log
from sentry.api.fields.actor import OwnerActorField
from sentry.api.helpers.creator import get_creator_reference
from sentry.api.serializers.rest_framework import CamelSnakeSerializer
from sentry.api.serializers.rest_framework.environment import EnvironmentField
from sentry.auth.principal import has_user
from sentry.db import models
from sentry.models.organization import Organization
from sentry.utils.audit import create_audit_entry
from sentry.workflow_engine.endpoints.utils.workflow_creation_limit import (
    get_workflow_creation_limit,
)
from sentry.workflow_engine.endpoints.utils.workflow_filters import get_excluded_workflow_types
from sentry.workflow_engine.endpoints.validators.api_docs_help_text import (
    ACTION_FILTERS_HELP_TEXT,
    OWNER_HELP_TEXT,
    WORKFLOW_CONFIG_HELP_TEXT,
    WORKFLOW_TRIGGERS_HELP_TEXT,
)
from sentry.workflow_engine.endpoints.validators.base.action import ActionInput, BaseActionValidator
from sentry.workflow_engine.endpoints.validators.base.data_condition_group import (
    BaseDataConditionGroupValidator,
    DataConditionGroupInput,
)
from sentry.workflow_engine.endpoints.validators.utils import (
    connect_workflows_to_detectors,
    log_alerting_quota_hit,
    remove_items_by_api_input,
    update_owner,
    validate_json_schema,
)
from sentry.workflow_engine.models import (
    Action,
    DataCondition,
    DataConditionGroup,
    DataConditionGroupAction,
    Workflow,
    WorkflowDataConditionGroup,
)
from sentry.workflow_engine.models.data_condition import (
    LEGACY_FREQUENCY_TRIGGERS,
    Condition,
    get_internal_condition_types,
)
from sentry.workflow_engine.registry import workflow_settings_registry
from sentry.workflow_engine.types import (
    DataConditionHandler,
    NoWorkflowCreationLimit,
    WorkflowEngineAPIOperation,
    WorkflowType,
)

InputData = dict[str, Any]
ListInputData = list[InputData]
ModelType = TypeVar("ModelType", bound=models.Model)


class ActionFilterInput(DataConditionGroupInput):
    actions: list[ActionInput]


class WorkflowTriggerValidator(BaseDataConditionGroupValidator):
    handler_group = DataConditionHandler.Group.WORKFLOW_TRIGGER

    @cached_property
    def _remaining_frequency_triggers(self) -> Counter[str]:
        workflow: Workflow | None = self.context.get("workflow")
        if (
            workflow is None
            or workflow.type != WorkflowType.ALERT
            or not workflow.when_condition_group_id
            or workflow.organization_id != self.context["organization"].id
        ):
            return Counter()

        # A workflow can have multiple legacy mappings. Count each WHEN condition once.
        issue_rules = workflow.alertruleworkflow_set.filter(rule_id__isnull=False)
        triggers = DataCondition.objects.filter(
            Exists(issue_rules),
            condition_group_id=workflow.when_condition_group_id,
            type__in=LEGACY_FREQUENCY_TRIGGERS,
        )
        return Counter(triggers.values_list("type", flat=True))

    def _validate_handler_group(self, condition_type: str) -> None:
        # The editor strips IDs and users can edit thresholds. Each stored trigger
        # permits one incoming trigger of the same type, regardless of comparison.
        if (
            condition_type in LEGACY_FREQUENCY_TRIGGERS
            and self._remaining_frequency_triggers[condition_type]
        ):
            self._remaining_frequency_triggers[condition_type] -= 1
            return
        super()._validate_handler_group(condition_type)


class ActionFilterValidator(BaseDataConditionGroupValidator):
    handler_group = DataConditionHandler.Group.ACTION_FILTER
    actions = serializers.ListField(child=serializers.DictField())

    def validate_actions(self, value: ListInputData) -> ListInputData:
        id_field = serializers.IntegerField()
        for action in value:
            if "id" in action:
                action["id"] = id_field.run_validation(action["id"])
        return value


class WorkflowInput(TypedDict):
    id: NotRequired[str]
    name: str
    enabled: NotRequired[bool]
    config: NotRequired[dict[str, Any]]
    environment: NotRequired[str | None]
    triggers: NotRequired[DataConditionGroupInput]
    actionFilters: NotRequired[list[ActionFilterInput]]
    owner: NotRequired[str | int | None]
    detectorIds: NotRequired[list[int]]
    type: NotRequired[str]


class WorkflowTypeField(serializers.CharField):
    """
    If a type is omitted on create, we MUST default to `alert` or it will break
    callers prior to this field being supported

    If a type is omitted on update, the workflow keeps its existing type
    """

    def get_default(self) -> str:
        workflow: Workflow | None = self.context.get("workflow")

        if workflow is None:
            return WorkflowType.ALERT

        return workflow.type


class WorkflowValidator(CamelSnakeSerializer[Any]):
    id = serializers.CharField(required=False, help_text="The ID of the existing alert")
    name = serializers.CharField(required=True, max_length=256, help_text="The name of the alert")
    enabled = serializers.BooleanField(
        required=False, default=True, help_text="Whether the alert is enabled or disabled"
    )
    detector_ids = serializers.ListField(
        child=serializers.IntegerField(),
        required=False,
        help_text="The IDs of the monitors to connect this alert to. Use 'Fetch an Organization's Monitors' to find the IDs.",
    )
    config = serializers.JSONField(
        required=False,
        help_text=WORKFLOW_CONFIG_HELP_TEXT,
    )
    environment = EnvironmentField(
        required=False,
        allow_null=True,
        help_text="The name of the environment for the alert to evaluate in",
    )

    triggers = WorkflowTriggerValidator(
        required=False,
        help_text=WORKFLOW_TRIGGERS_HELP_TEXT,
    )
    action_filters = ActionFilterValidator(
        many=True,
        required=False,
        help_text=ACTION_FILTERS_HELP_TEXT,
    )
    owner = OwnerActorField(
        required=False,
        allow_null=True,
        help_text=OWNER_HELP_TEXT,
    )
    type = WorkflowTypeField(
        required=False,
        help_text="The type of the alert. It cannot be changed after the workflow is created.",
    )

    def _split_action_and_condition_group(
        self, action_filter: dict[str, Any]
    ) -> tuple[ListInputData, InputData]:
        try:
            actions = action_filter.pop("actions")
        except KeyError:
            raise serializers.ValidationError("Missing actions key in action filter")

        return actions, action_filter

    def _validate_config(self, attrs: InputData) -> None:
        workflow: Workflow | None = self.context.get("workflow")
        if workflow is not None and "config" not in attrs:
            return

        config = attrs.get("config", {})
        if isinstance(config, dict):
            # Only the server can assign a managed workflow's identity.
            if "default_key" in config:
                raise serializers.ValidationError({"config": "defaultKey is read-only."})
            if workflow is not None and "default_key" in workflow.config:
                config = {**config, "default_key": workflow.config["default_key"]}

        settings = (
            workflow.settings
            if workflow is not None
            else workflow_settings_registry.get(attrs["type"])
        )
        try:
            attrs["config"] = validate_json_schema(config, settings.config_schema)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"config": exc.messages}) from exc

    def validate_type(self, value: str) -> str:
        workflow: Workflow | None = self.context.get("workflow")

        if workflow is None:
            self._validate_type_can_be_created(value)
        else:
            self._validate_type_is_unchanged(value, workflow)

        return value

    def _validate_type_can_be_created(self, workflow_type: str) -> None:
        excluded_types = get_excluded_workflow_types(
            WorkflowEngineAPIOperation.POST,
            self.context["organization"],
            actor=self.context["request"].user,
        )

        if workflow_type not in WorkflowType or workflow_type in excluded_types:
            raise serializers.ValidationError(f"Invalid workflow type: {workflow_type}")

    def _validate_type_is_unchanged(self, workflow_type: str, workflow: Workflow) -> None:
        if workflow_type != workflow.type:
            raise serializers.ValidationError("Workflow type cannot be changed")

    def validate_triggers(self, value: InputData) -> InputData:
        if "workflow" in self.context:
            self._validate_trigger_ownership(value)

        return value

    def validate_action_filters(self, value: ListInputData) -> ListInputData:
        if "workflow" in self.context:
            self._validate_action_filter_ownership(value)

        for action_filter in value:
            for index, action in enumerate(action_filter["actions"]):
                action_id = action.get("id")
                if "workflow" not in self.context and action_id is not None:
                    raise serializers.ValidationError(
                        "Action IDs cannot be specified when creating an alert."
                    )

                action_validator = BaseActionValidator(data=action, context=self.context)
                action_validator.is_valid(raise_exception=True)

                validated_action = action_validator.validated_data
                # Preserve existing action IDs for updates.
                if action_id is not None:
                    validated_action["id"] = action_id
                action_filter["actions"][index] = validated_action

        return value

    def has_seer_activity_trigger(self, triggers: InputData | None) -> bool:
        # If this mutation affects triggers, check the incoming payload for activity triggers...
        if triggers:
            return any(
                c.get("type") == Condition.SEER_ACTIVITY_TRIGGER
                for c in triggers.get("conditions", [])
            )
        # ...otherwise, check if the existing workflow being modified has activity triggers
        workflow: Workflow | None = self.context.get("workflow")
        if workflow is None or workflow.when_condition_group_id is None:
            return False
        return DataCondition.objects.filter(
            condition_group_id=workflow.when_condition_group_id,
            type=Condition.SEER_ACTIVITY_TRIGGER,
        ).exists()

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        from sentry.notifications.notification_action.activity_registry.base import (
            get_supported_action_types,
        )

        self._validate_config(attrs)

        has_activity_trigger = self.has_seer_activity_trigger(triggers=attrs.get("triggers"))
        if not has_activity_trigger:
            return attrs

        supported_action_types = get_supported_action_types()
        for action_filter in attrs.get("action_filters", []):
            for action in action_filter.get("actions", []):
                action_type = action.get("type")
                if action_type and Action.Type(action_type) not in supported_action_types:
                    raise serializers.ValidationError(
                        f"Action type '{action_type}' is not supported for activity triggers"
                    )

        return attrs

    def _update_or_create(
        self,
        input_data: dict[str, Any],
        validator: serializers.Serializer[Any],
        Model: builtins.type[ModelType],
    ) -> ModelType:
        input_id = input_data.get("id")
        instance = None
        partial = False

        # Determine if this is an update or create operation
        if input_id:
            instance = Model.objects.get(id=input_id)
            # partial update since we are updating an existing instance
            # https://www.django-rest-framework.org/api-guide/serializers/#partial-updates
            partial = True

        serializer = validator.__class__(
            instance=instance, data=input_data, context=self.context, partial=partial
        )

        if not serializer.is_valid():
            raise serializers.ValidationError(serializer.errors)

        return serializer.save()

    def _update_or_create_action(
        self,
        input_data: dict[str, Any],
    ) -> Action:
        # Validating actions hits external APIs. We already validated the data with WorkflowValidator.is_valid().
        # Avoid re-validating the data by saving the Action directly.

        input_id = input_data.get("id")
        instance = None

        # Determine if this is an update or create operation
        if input_id is not None:
            instance = Action.objects.get(id=input_id)
            instance.update(**input_data)
            return instance

        return BaseActionValidator(context=self.context).create(input_data)

    def update_or_create_actions(
        self,
        actions_data: ListInputData,
        condition_group: DataConditionGroup,
    ) -> None:
        remove_items_by_api_input(
            actions_data, condition_group.dataconditiongroupaction_set, "action__id"
        )

        for action in actions_data:
            action_instance = self._update_or_create_action(action)

            # If this is a new action, associate it to the condition group
            if action.get("id") is None:
                DataConditionGroupAction.objects.create(
                    action=action_instance,
                    condition_group=condition_group,
                )

    def update_or_create_data_condition_group(
        self,
        condition_group_data: InputData,
        instance: DataConditionGroup | None = None,
    ) -> DataConditionGroup:
        validator = BaseDataConditionGroupValidator(context=self.context)

        condition_group_id = condition_group_data.get("id")
        if instance and condition_group_id and condition_group_id != instance.id:
            raise serializers.ValidationError(
                f"Invalid Condition Group ID {condition_group_data.get('id')}"
            )

        # If an instance is provided but no id in the data, use the instance's id to ensure we update the existing condition group
        if instance and not condition_group_id:
            condition_group_data["id"] = instance.id

        actions = condition_group_data.pop("actions", None)
        condition_group = self._update_or_create(
            condition_group_data, validator, DataConditionGroup
        )

        if actions is not None:
            self.update_or_create_actions(actions, condition_group)

        return condition_group

    def _validate_trigger_ownership(self, triggers: InputData) -> None:
        """
        If a data_condition_group id is passed in, it must belong to the workflow being updated
        to prevent claiming another workflow's group
        """
        workflow = self.context["workflow"]

        condition_group_id = triggers.get("id")

        if (
            condition_group_id is not None
            and int(condition_group_id) != workflow.when_condition_group_id
        ):
            raise serializers.ValidationError(f"Invalid Condition Group ID {condition_group_id}")

    def _validate_action_filter_ownership(self, action_filters: ListInputData) -> None:
        workflow = self.context["workflow"]

        valid_dcg_ids: set[int] = set(
            workflow.workflowdataconditiongroup_set.values_list("condition_group_id", flat=True)
        )
        valid_action_ids: set[int] = set(
            DataConditionGroupAction.objects.filter(
                condition_group_id__in=valid_dcg_ids
            ).values_list("action_id", flat=True)
        )

        for action_filter in action_filters:
            dcg_id = action_filter.get("id")
            if dcg_id is not None and int(dcg_id) not in valid_dcg_ids:
                raise serializers.ValidationError(
                    f"Action filter ID {dcg_id} does not belong to this workflow"
                )

            for action in action_filter.get("actions", []):
                action_id = action.get("id")
                if action_id is not None and int(action_id) not in valid_action_ids:
                    raise serializers.ValidationError(
                        f"Action ID {action_id} does not belong to this workflow"
                    )

        # Omitted groups are detached without passing through the group validator.
        omitted_ids = valid_dcg_ids - {
            int(action_filter["id"])
            for action_filter in action_filters
            if action_filter.get("id") is not None
        }
        internal_types = get_internal_condition_types()
        if (
            omitted_ids
            and internal_types
            and DataConditionGroup.objects.filter(
                id__in=omitted_ids,
                organization_id=workflow.organization_id,
                conditions__type__in=internal_types,
            ).exists()
        ):
            raise serializers.ValidationError(
                "Internal condition groups cannot be configured through the API."
            )

    def update_action_filters(self, action_filters: ListInputData) -> list[DataConditionGroup]:
        instance = self.context["workflow"]
        filters: list[DataConditionGroup] = []

        remove_items_by_api_input(
            action_filters, instance.workflowdataconditiongroup_set, "condition_group__id"
        )

        for action_filter in action_filters:
            condition_group = self.update_or_create_data_condition_group(action_filter)
            filters.append(condition_group)

            if action_filter.get("id") is None:
                # If it's a new action filter, associate the condition group to the workflow
                WorkflowDataConditionGroup.objects.create(
                    condition_group=condition_group,
                    workflow=instance,
                )

        return filters

    def update(self, instance: Workflow, validated_data: InputData) -> Workflow:
        organization = self.context["organization"]
        request = self.context["request"]

        # The workflow's primary key comes from the URL and must never be written from the payload.
        validated_data.pop("id", None)

        # A workflow keeps the type it was created with.
        validated_data.pop("type", None)

        detector_ids = None
        if "detector_ids" in validated_data:
            detector_ids = validated_data.pop("detector_ids")

        with transaction.atomic(router.db_for_write(Workflow)):
            # Update the Workflow.when_condition_group
            triggers = validated_data.pop("triggers", None)

            if triggers is not None:
                when_condition_group = self.update_or_create_data_condition_group(
                    triggers, instance.when_condition_group
                )

                # Bind new condition group to workflow if it didn't have one before
                if instance.when_condition_group_id is None:
                    instance.when_condition_group = when_condition_group

            # Update the Action Filters and Actions
            action_filters = validated_data.pop("action_filters", None)
            if action_filters is not None:
                self.update_action_filters(action_filters)

            # Handle owner field update
            if "owner" in validated_data:
                instance.owner_user_id, instance.owner_team_id = update_owner(
                    validated_data.pop("owner")
                )

            # Update the workflow
            instance.update(**validated_data)

            # Update detector connections
            connect_workflows_to_detectors(
                request, organization, instance.id, detector_ids, update=True
            )

            instance.save()
            return instance

    def _validate_workflow_limits(self, workflow_type: str) -> None:
        """
        Validate that the organization has not exceeded the limit for this type of workflow.
        Raise a validation error if the limit is exceeded.
        """
        organization = self.context["organization"]

        assert isinstance(organization, Organization)

        workflow_creation_limit = get_workflow_creation_limit(workflow_type, organization)

        if isinstance(workflow_creation_limit, NoWorkflowCreationLimit):
            return

        workflow_count = Workflow.objects.filter(
            organization_id=organization.id, type=workflow_type
        ).count()

        if workflow_count >= workflow_creation_limit:
            request = self.context["request"]

            log_alerting_quota_hit(
                object_type="workflow",
                organization=organization,
                actor=request.user if has_user(request.user) else None,
            )

            raise serializers.ValidationError(
                f"You may not exceed {workflow_creation_limit} {workflow_type} workflows per organization."
            )

    def create(self, validated_value: InputData) -> Workflow:
        condition_group_validator = BaseDataConditionGroupValidator(context=self.context)
        action_validator = BaseActionValidator(context=self.context)
        organization = self.context["organization"]
        request = self.context["request"]

        self._validate_workflow_limits(validated_value["type"])

        with transaction.atomic(router.db_for_write(Workflow)):
            when_condition_group = condition_group_validator.create(
                validated_value.get("triggers", {"logic_type": DataConditionGroup.Type.ANY.value})
            )

            environment = validated_value.get("environment")

            owner = validated_value.get("owner")
            owner_user_id = None
            owner_team_id = None
            if owner:
                if owner.is_user:
                    owner_user_id = owner.id
                elif owner.is_team:
                    owner_team_id = owner.id

            owner_user_id, owner_team_id = update_owner(validated_value.get("owner"))

            workflow = Workflow.objects.create(
                name=validated_value["name"],
                type=validated_value["type"],
                enabled=validated_value["enabled"],
                config=validated_value.get("config", {}),
                organization_id=organization.id,
                environment_id=environment.id if environment else None,
                when_condition_group=when_condition_group,
                **get_creator_reference(request),
                owner_user_id=owner_user_id,
                owner_team_id=owner_team_id,
            )
            # connect detectors
            detector_ids = validated_value.get("detector_ids")
            connect_workflows_to_detectors(request, organization, workflow.id, detector_ids)

            # TODO -- can we bulk create: actions, dcga's and the workflow dcg?
            # Create actions and action filters, then associate them to the workflow
            for action_filter in validated_value.get("action_filters", []):
                actions, condition_group = self._split_action_and_condition_group(action_filter)
                new_condition_group = condition_group_validator.create(condition_group)

                # Connect the condition group to the workflow
                WorkflowDataConditionGroup.objects.create(
                    condition_group=new_condition_group,
                    workflow=workflow,
                )

                for action in actions:
                    new_action = action_validator.create(action)
                    DataConditionGroupAction.objects.create(
                        action=new_action,
                        condition_group=new_condition_group,
                    )

            create_audit_entry(
                request=request,
                organization=organization,
                target_object=workflow.id,
                event=audit_log.get_event_id("WORKFLOW_ADD"),
                data=workflow.get_audit_log_data(),
            )

            return workflow
