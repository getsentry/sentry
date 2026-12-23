from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Collection, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, ClassVar, Literal, NamedTuple, NewType, Protocol, TypedDict

from django.db import router, transaction
from django.db.models import QuerySet
from django.utils import timezone
from jsonschema import ValidationError as JSONSchemaValidationError
from pydantic import BaseModel, Field, ValidationError

from sentry.constants import ObjectStatus
from sentry.models.project import Project
from sentry.seer.models.workflow import (
    SeerWorkflowConfig,
    SeerWorkflowConfigExtras,
    SeerWorkflowFilters,
    SeerWorkflowRun,
    SeerWorkflowRunExtras,
    SeerWorkflowRunSource,
    SeerWorkflowStrategy,
    WorkflowRunError,
    WorkflowRunSnapshot,
)
from sentry.seer.workflows.runs import SeerWorkflowRunLifecycle
from sentry.service_accounts.models import (
    GrantableScope,
    InvalidScopeError,
    ServiceAccountProjectReplica,
    ServiceAccountReplica,
    parse_grantable_scopes,
)
from sentry.service_accounts.outbox import service_account_grant_update_outbox
from sentry.utils import json
from sentry.workflow_engine.endpoints.validators.base.data_condition_group import (
    BaseDataConditionGroupValidator,
)
from sentry.workflow_engine.models import (
    Action,
    DataCondition,
    DataConditionGroup,
    DataConditionGroupAction,
    DetectorWorkflow,
    Workflow,
    WorkflowDataConditionGroup,
)
from sentry.workflow_engine.models.data_condition import Condition
from sentry.workflow_engine.registry import condition_handler_registry
from sentry.workflow_engine.types import ActionInvocation, DataConditionHandler, WorkflowType
from sentry.workflow_engine.typings.grouptype import IssueStreamGroupType

logger = logging.getLogger(__name__)

# How an action reaches its workflow: workflow -> action filter group -> action.
ACTION_WORKFLOW_ID = (
    "dataconditiongroupaction__condition_group__workflowdataconditiongroup__workflow_id"
)


class WorkflowUpdateError(ValueError):
    """
    A workflow create or update rejected for its input or the workflow's state. The
    message is returned to the API caller, so write it for them.
    """


@dataclass(frozen=True)
class AllProjects:
    pass


@dataclass(frozen=True)
class SelectedProjects:
    project_ids: tuple[int, ...]


@dataclass(frozen=True)
class SelectedMonitors:
    monitor_ids: tuple[int, ...]


type ProjectSelection = AllProjects | SelectedProjects
type ScopeSelection = ProjectSelection | SelectedMonitors


def validate_project_ids(organization_id: int, project_ids: set[int]) -> None:
    valid_project_ids = set(
        Project.objects.filter(organization_id=organization_id, id__in=project_ids).values_list(
            "id", flat=True
        )
    )
    if project_ids != valid_project_ids:
        raise WorkflowUpdateError("Selected projects must exist in the workflow's organization")


# Every investigation an automation starts creates a notebook, which needs seer:write.
REQUIRED_SERVICE_ACCOUNT_SCOPES = frozenset({"seer:write"})


@dataclass(frozen=True)
class SeerServiceAccountGrant:
    """The scopes and projects an automation's investigations run with."""

    scopes: Sequence[str]
    project_ids: Sequence[int] = ()
    all_projects: bool = False

    def __post_init__(self) -> None:
        # Sorted and deduplicated so grants with the same access compare equal.
        object.__setattr__(self, "scopes", tuple(sorted(set(self.scopes))))
        object.__setattr__(
            self,
            "project_ids",
            () if self.all_projects else tuple(sorted(set(self.project_ids))),
        )


def validate_service_account_grant(
    organization_id: int, grant: SeerServiceAccountGrant
) -> list[GrantableScope]:
    if not grant.all_projects:
        validate_project_ids(organization_id, set(grant.project_ids))
    try:
        return parse_grantable_scopes(grant.scopes)
    except InvalidScopeError as e:
        raise WorkflowUpdateError(" ".join(e.messages)) from e


# A config row read with ``select_for_update`` inside the current transaction.
LockedConfig = NewType("LockedConfig", SeerWorkflowConfig)


@contextmanager
def lock_config(organization_id: int, config_id: int) -> Iterator[LockedConfig]:
    """Hold the config's row lock for the block. Raises DoesNotExist for a missing config."""
    database = router.db_for_write(SeerWorkflowConfig)
    with transaction.atomic(database):
        yield LockedConfig(
            SeerWorkflowConfig.objects.using(database)
            .select_for_update()
            .get(id=config_id, organization_id=organization_id)
        )


class NoSettings(BaseModel):
    class Config:
        extra = "forbid"


RejectionReason = Literal["quota_exceeded"]


class AcceptedAdmission(BaseModel):
    status: Literal["accepted"] = "accepted"
    reason: None = None
    decided_at: datetime


class RejectedAdmission(BaseModel):
    status: Literal["rejected"] = "rejected"
    reason: RejectionReason
    decided_at: datetime


RunAdmission = Annotated[AcceptedAdmission | RejectedAdmission, Field(discriminator="status")]


class AdmittedRunExtras(SeerWorkflowRunExtras):
    admission: RunAdmission


@dataclass(frozen=True)
class AdmittedRun:
    lifecycle: SeerWorkflowRunLifecycle
    # False when the trigger key already had a run, which keeps its original decision.
    created: bool
    rejection: RejectionReason | None = None


@dataclass(frozen=True)
class AcceptedRun:
    run: SeerWorkflowRun
    created: bool


@dataclass(frozen=True)
class RejectedRun:
    run: SeerWorkflowRun
    reason: RejectionReason
    created: bool


@dataclass(frozen=True)
class IgnoredRun:
    reason: Literal[
        "unsupported_trigger",
        "invalid_source",
        "feature_disabled",
        "config_disabled",
        "configuration_unavailable",
        "out_of_scope",
    ]


type ActionAdmission = AcceptedRun | RejectedRun | IgnoredRun


class IssueTrigger(StrEnum):
    ISSUE_CREATED = "issue.created"
    ISSUE_RESOLVED = "issue.resolved"
    ISSUE_UNRESOLVED = "issue.unresolved"
    ISSUE_ESCALATED = "issue.escalated"


class IssueFilter(TypedDict):
    """A workflow engine action filter, in the shape its API takes."""

    type: str
    comparison: Any


TRIGGER_CONDITIONS = {
    IssueTrigger.ISSUE_CREATED: [Condition.FIRST_SEEN_EVENT],
    IssueTrigger.ISSUE_RESOLVED: [Condition.ISSUE_RESOLVED_TRIGGER],
    IssueTrigger.ISSUE_UNRESOLVED: [Condition.REGRESSION_EVENT],
    IssueTrigger.ISSUE_ESCALATED: [Condition.REAPPEARED_EVENT],
}


class ConnectedMonitor(NamedTuple):
    monitor_id: int
    project_id: int
    all_issues: bool = False


class AutomationDefinition[Inputs: BaseModel](Protocol):
    """An automation: how its runs start, and which projects those runs cover."""

    strategy: SeerWorkflowStrategy
    # What a firing hands to the automation's action; recorded in the run's snapshot.
    inputs_type: type[Inputs]
    settings_type: type[BaseModel]
    # Whether the automation's investigation action takes a prompt or a skill, which is then
    # required. Seeded defaults start with ``seeded_action_settings``.
    takes_action_settings: ClassVar[bool] = False
    seeded_action_settings: ClassVar[Mapping[str, Any] | None] = None
    scoped_by: Literal["projects", "monitors"]

    def projects(self, config: SeerWorkflowConfig) -> QuerySet[Project]:
        """Return the active projects in the config's scope."""
        ...

    def setup(self, update: ConfigUpdate, workflow: Workflow) -> None:
        """Attach anything the trigger needs to a new automation's backing workflow."""
        return None

    def admit_action(self, invocation: ActionInvocation, *, config_id: int) -> ActionAdmission:
        """Decide whether the automation's backing workflow firing this action starts a run."""
        return IgnoredRun("unsupported_trigger")

    def set_scope(self, update: ConfigUpdate, selection: ScopeSelection) -> None:
        """Replace the config's scope, marking ``update`` only when something changed."""
        ...

    def connected_monitors(
        self,
        configs: Sequence[SeerWorkflowConfig],
        *,
        project_filter: Sequence[int] | None = None,
    ) -> dict[int, list[ConnectedMonitor]]:
        """Return the monitors each of this type's ``configs`` is connected to, by config id."""
        return {}

    def sync(self, config: SeerWorkflowConfig) -> None:
        """Bring anything the trigger keeps outside the config in line with it."""
        return None

    def teardown(self, config: SeerWorkflowConfig) -> None:
        """Remove anything the trigger keeps outside the config, before it is deleted."""
        return None

    def add_investigation_action(self, workflow: Workflow) -> None:
        action = Action.objects.create(type=Action.Type.SEER_INVESTIGATION, config={}, data={})
        filters = DataConditionGroup.objects.create(
            organization_id=workflow.organization_id, logic_type=DataConditionGroup.Type.ALL
        )
        WorkflowDataConditionGroup.objects.create(workflow=workflow, condition_group=filters)
        DataConditionGroupAction.objects.create(condition_group=filters, action=action)

    def project_ids(self, config: SeerWorkflowConfig) -> list[int]:
        return list(self.projects(config).order_by("id").values_list("id", flat=True))

    @staticmethod
    def is_enabled(config: SeerWorkflowConfig) -> bool:
        workflow = config.backing_workflow
        # TODO(telkins): Cascade a deleted backing workflow to its automation.
        return workflow is not None and workflow.enabled and workflow.status == ObjectStatus.ACTIVE

    def covers(self, config: SeerWorkflowConfig, project_id: int, environment: str | None) -> bool:
        filters = SeerWorkflowFilters.parse_obj(config.filters)
        return (
            self.is_enabled(config)
            and (not filters.environments or environment in filters.environments)
            and self.projects(config).filter(id=project_id).exists()
        )

    def validate_settings(self, extras: SeerWorkflowConfigExtras) -> None:
        """Raise when the trigger or action settings don't fit the automation."""
        try:
            self.settings_type.parse_obj(extras.trigger_settings or {})
            NoSettings.parse_obj(extras.action_settings or {})
        except ValidationError as e:
            raise WorkflowUpdateError(
                "; ".join(
                    f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
                    for error in e.errors()
                )
            ) from e

    def has_quota_available(self, config: SeerWorkflowConfig) -> bool:
        """Allow runs until automation quota enforcement is implemented."""
        # TODO(telkins): Enforce automation quota before accepting a new run.
        return True

    def admit_run(
        self,
        config: LockedConfig,
        *,
        trigger_key: str,
        source: SeerWorkflowRunSource,
        inputs: Inputs,
    ) -> AdmittedRun:
        """Record one admission decision per trigger key, leaving an accepted run queued.

        Retries return the original run with its configuration, inputs and decision.
        """
        if not trigger_key or len(trigger_key) > 256:
            raise ValueError("Trigger keys must contain between 1 and 256 characters")

        runs = SeerWorkflowRun.objects.using(router.db_for_write(SeerWorkflowRun))
        existing = (
            runs.filter(
                organization_id=config.organization_id,
                workflow_config_id=config.id,
                trigger_key=trigger_key,
            )
            .order_by("-date_added", "-id")
            .first()
        )
        if existing is not None:
            lifecycle = SeerWorkflowRunLifecycle(
                run_id=existing.id, organization_id=existing.organization_id
            )
            return AdmittedRun(
                lifecycle=lifecycle,
                created=False,
                rejection=lifecycle.parse_extras(AdmittedRunExtras).admission.reason,
            )

        decided_at = timezone.now()
        admission: AcceptedAdmission | RejectedAdmission = (
            AcceptedAdmission(decided_at=decided_at)
            if self.has_quota_available(config)
            else RejectedAdmission(reason="quota_exceeded", decided_at=decided_at)
        )
        slack_destination = SeerWorkflowConfigExtras.parse_obj(config.extras).slack_destination
        extras = AdmittedRunExtras(
            snapshot=WorkflowRunSnapshot(
                config_version=config.version,
                slack_destination=slack_destination,
                automation_name=config.backing_workflow.name
                if slack_destination and config.backing_workflow
                else None,
                strategy=SeerWorkflowStrategy(config.strategy),
                filters=config.filters,
                project_ids=tuple(self.project_ids(config)),
                output_policy=config.output_policy,
                inputs=json.loads(inputs.json()),
            ),
            admission=admission,
        )
        lifecycle = SeerWorkflowRunLifecycle.create(
            config, trigger_key=trigger_key, source=source, extras=extras
        )
        # TODO(telkins): Decide whether an automation that stays over quota should keep
        # recording a rejected run for every trigger.
        if admission.status == "rejected":
            lifecycle.reject(
                error=WorkflowRunError(code=admission.reason, message="Automation quota exceeded.")
            )
            return AdmittedRun(lifecycle=lifecycle, created=True, rejection=admission.reason)
        return AdmittedRun(lifecycle=lifecycle, created=True)


class IssueTriggeredDefinition[Inputs: BaseModel](AutomationDefinition[Inputs]):
    """An automation that starts when a trigger happens to an issue."""

    monitor_statuses: ClassVar[tuple[int, ...]] = (ObjectStatus.ACTIVE, ObjectStatus.DISABLED)

    def triggers(self, workflow: Workflow) -> list[IssueTrigger]:
        conditions = set(
            DataCondition.objects.filter(
                condition_group_id=workflow.when_condition_group_id
            ).values_list("type", flat=True)
        )
        return [
            trigger
            for trigger in IssueTrigger
            if conditions.issuperset(TRIGGER_CONDITIONS[trigger])
        ]

    def set_triggers(self, workflow: Workflow, triggers: Collection[IssueTrigger]) -> bool:
        """Fire the backing workflow when a trigger happens to an issue."""
        if not triggers:
            raise WorkflowUpdateError("Choose at least one trigger")
        group = workflow.when_condition_group
        if group is None:
            group = DataConditionGroup.objects.create(
                organization_id=workflow.organization_id,
                logic_type=DataConditionGroup.Type.ANY_SHORT_CIRCUIT,
            )
            workflow.when_condition_group = group
            workflow.save(update_fields=["when_condition_group", "date_updated"])
        return self._set_conditions(
            group,
            [
                IssueFilter(type=condition, comparison=True)
                for trigger in triggers
                for condition in TRIGGER_CONDITIONS[trigger]
            ],
        )

    def filters(self, workflow: Workflow) -> list[IssueFilter]:
        return [
            IssueFilter(type=type, comparison=comparison)
            for type, comparison in DataCondition.objects.filter(
                condition_group__workflowdataconditiongroup__workflow=workflow
            )
            .order_by("id")
            .values_list("type", "comparison")
        ]

    def set_filters(self, workflow: Workflow, filters: Sequence[IssueFilter]) -> bool:
        """Run only for issues that match every filter. Workflow engine validates them."""
        validator = BaseDataConditionGroupValidator(
            data={"logicType": DataConditionGroup.Type.ALL, "conditions": list(filters)},
            handler_group=DataConditionHandler.Group.ACTION_FILTER,
        )
        if not validator.is_valid():
            raise WorkflowUpdateError(f"Invalid issueFilters: {validator.errors}")
        wanted = [
            IssueFilter(type=condition["type"], comparison=condition["comparison"])
            for condition in validator.validated_data.get("conditions", [])
        ]
        if any(
            condition_handler_registry.get(condition["type"]).subgroup
            == DataConditionHandler.Subgroup.FREQUENCY
            for condition in wanted
        ):
            raise WorkflowUpdateError("Frequency filters are not supported.")
        changed = False
        for group in DataConditionGroup.objects.filter(
            workflowdataconditiongroup__workflow=workflow
        ):
            changed |= self._set_conditions(group, wanted)
        return changed

    def check_resolved_trigger(self, config: SeerWorkflowConfig, workflow: Workflow) -> None:
        """An issue resolves without an event, so nothing that reads the event can match."""
        if IssueTrigger.ISSUE_RESOLVED not in self.triggers(workflow):
            return
        if SeerWorkflowFilters.parse_obj(config.filters).environments:
            raise WorkflowUpdateError(
                "The issue.resolved trigger cannot be limited to environments."
            )
        for condition in self.filters(workflow):
            if (
                condition_handler_registry.get(condition["type"]).subgroup
                == DataConditionHandler.Subgroup.EVENT_ATTRIBUTES
            ):
                raise WorkflowUpdateError(
                    f"The issue.resolved trigger cannot be combined with the {condition['type']} "
                    "filter, which reads the event."
                )

    def _set_conditions(self, group: DataConditionGroup, wanted: Sequence[IssueFilter]) -> bool:
        existing = DataCondition.objects.filter(condition_group=group)
        stored = list(existing.order_by("id").values_list("type", "comparison"))
        if stored == [(condition["type"], condition["comparison"]) for condition in wanted]:
            return False
        existing.delete()
        DataCondition.objects.bulk_create(
            [
                DataCondition(
                    condition_group=group,
                    type=condition["type"],
                    comparison=condition["comparison"],
                    condition_result=True,
                )
                for condition in wanted
            ]
        )
        return True

    def connected_monitors(
        self,
        configs: Sequence[SeerWorkflowConfig],
        *,
        project_filter: Sequence[int] | None = None,
    ) -> dict[int, list[ConnectedMonitor]]:
        config_ids_by_workflow_id = {
            config.backing_workflow_id: config.id
            for config in configs
            if config.strategy == self.strategy and config.backing_workflow_id is not None
        }
        connections = DetectorWorkflow.objects.filter(
            workflow_id__in=config_ids_by_workflow_id,
            workflow__status=ObjectStatus.ACTIVE,
            detector__status__in=self.monitor_statuses,
            detector__project__status=ObjectStatus.ACTIVE,
        )
        if project_filter is not None:
            connections = connections.filter(detector__project_id__in=project_filter)

        monitors: defaultdict[int, list[ConnectedMonitor]] = defaultdict(list)
        for workflow_id, monitor_id, project_id, monitor_type in connections.order_by(
            "detector_id"
        ).values_list("workflow_id", "detector_id", "detector__project_id", "detector__type"):
            monitors[config_ids_by_workflow_id[workflow_id]].append(
                ConnectedMonitor(monitor_id, project_id, monitor_type == IssueStreamGroupType.slug)
            )
        return dict(monitors)

    @staticmethod
    def connect_monitors(workflow_id: int, monitor_ids: set[int]) -> set[int]:
        """Replace the monitors the backing workflow listens to, returning the ones it had."""
        connections = DetectorWorkflow.objects.filter(workflow_id=workflow_id)
        existing = set(connections.values_list("detector_id", flat=True))
        connections.exclude(detector_id__in=monitor_ids).delete()
        DetectorWorkflow.objects.bulk_create(
            [
                DetectorWorkflow(workflow_id=workflow_id, detector_id=monitor_id)
                for monitor_id in sorted(monitor_ids - existing)
            ]
        )
        return existing

    def accepts(self, config: SeerWorkflowConfig, inputs: Inputs) -> bool:
        return True

    def dispatch(
        self, config: SeerWorkflowConfig, run: SeerWorkflowRunLifecycle, inputs: Inputs
    ) -> None:
        raise NotImplementedError

    def admit_issue_run(
        self,
        organization_id: int,
        config_id: int,
        *,
        project_id: int,
        environment: str | None,
        trigger_key: str,
        inputs: Inputs,
    ) -> ActionAdmission:
        """Start at most one run per ``trigger_key`` for an enabled config that covers the issue."""
        try:
            with lock_config(organization_id, config_id) as config:
                if not self.is_enabled(config):
                    return IgnoredRun("config_disabled")
                if not self.accepts(config, inputs):
                    return IgnoredRun("unsupported_trigger")
                if not self.covers(config, project_id, environment):
                    return IgnoredRun("out_of_scope")

                run = self.admit_run(
                    config,
                    trigger_key=trigger_key,
                    source=SeerWorkflowRunSource.EVENT,
                    inputs=inputs,
                )
                if run.rejection is not None:
                    return RejectedRun(
                        run=run.lifecycle.get_run(), reason=run.rejection, created=run.created
                    )
                if run.created:
                    run.lifecycle.start()
                    self.dispatch(config, run.lifecycle, inputs)
                return AcceptedRun(run=run.lifecycle.get_run(), created=run.created)
        except SeerWorkflowConfig.DoesNotExist:
            return IgnoredRun("configuration_unavailable")


@dataclass
class ConfigUpdate:
    """Pending changes to a locked config row.

    Only create one through ``SeerWorkflow``. Setters should mutate ``config`` then mark
    what they changed after their last step that can fail.
    """

    # Config DB row to update. DO NOT call save() on this directly - use ``update_config``
    config: LockedConfig
    definition: AutomationDefinition[Any]
    dirty_fields: set[str] = field(default_factory=set)
    workflow_dirty_fields: set[str] = field(default_factory=set)
    related_changed: bool = False

    @property
    def changed(self) -> bool:
        return bool(self.dirty_fields) or bool(self.workflow_dirty_fields) or self.related_changed

    def mark(self, *fields: str) -> None:
        """Record changed columns on the config row."""
        self.dirty_fields.update(fields)

    def mark_workflow(self, *fields: str) -> None:
        """Record changed columns on the backing workflow, saved once with the config."""
        self.workflow_dirty_fields.update(fields)

    def mark_related_changed(self) -> None:
        """Record changes outside the row, like project links, that still bump the version."""
        self.related_changed = True

    def setup_backing_workflow(
        self, *, name: str | None, created_by_id: int | None, enabled: bool
    ) -> None:
        """Give a new automation the backing workflow that holds its name and enabled state."""
        workflow = Workflow.objects.create(
            organization_id=self.config.organization_id,
            name=name or "Seer automation",
            type=WorkflowType.SEER_INVESTIGATION,
            enabled=enabled,
            created_by_id=created_by_id,
            config={"frequency": 0},
        )
        self.config.backing_workflow = workflow
        self.mark("backing_workflow")
        self.definition.setup(self, workflow)

    def set_enabled(self, enabled: bool) -> None:
        workflow = self._backing_workflow()
        if workflow.enabled != enabled:
            workflow.enabled = enabled
            self.mark_workflow("enabled")

    def set_name(self, name: str) -> None:
        workflow = self._backing_workflow()
        if workflow.name != name:
            workflow.name = name
            self.mark_workflow("name")

    def set_environments(self, environments: Sequence[str]) -> None:
        """Replace the environments the automation covers. An empty list means all."""
        filters = SeerWorkflowFilters.parse_obj(self.config.filters)
        if filters.environments != list(environments):
            filters.environments = list(environments)
            self.config.filters = filters.dict()
            self.mark("filters")
            if isinstance(self.definition, IssueTriggeredDefinition):
                self.definition.check_resolved_trigger(self.config, self._backing_workflow())

    def set_action_settings(self, action_settings: Mapping[str, Any]) -> None:
        """Replace the investigation action's prompt or skill, which the action's schema checks."""
        if not self.definition.takes_action_settings:
            raise WorkflowUpdateError(f"{self.definition.strategy} automations take no settings")
        if not action_settings:
            return
        action = self._investigation_action()
        data = dict(action_settings)
        if action.data != data:
            action.data = data
            try:
                action.save(update_fields=["data", "date_updated"])
            except JSONSchemaValidationError as e:
                raise WorkflowUpdateError(e.message) from e
            self.mark_related_changed()

    def set_triggers(self, triggers: Collection[IssueTrigger]) -> None:
        if not isinstance(self.definition, IssueTriggeredDefinition):
            raise WorkflowUpdateError(f"{self.definition.strategy} automations take no triggers")
        workflow = self._backing_workflow()
        if self.definition.set_triggers(workflow, triggers):
            self.mark_related_changed()
            self.definition.check_resolved_trigger(self.config, workflow)

    def set_issue_filters(self, filters: Sequence[IssueFilter]) -> None:
        if not isinstance(self.definition, IssueTriggeredDefinition):
            raise WorkflowUpdateError(f"{self.definition.strategy} automations take no filters")
        workflow = self._backing_workflow()
        if self.definition.set_filters(workflow, filters):
            self.mark_related_changed()
            self.definition.check_resolved_trigger(self.config, workflow)

    def set_trigger_settings(self, trigger_settings: Mapping[str, Any]) -> None:
        """Replace the settings the automation's trigger takes, which its settings type checks."""
        extras = SeerWorkflowConfigExtras.parse_obj(self.config.extras)
        extras.trigger_settings = dict(trigger_settings) or None
        self.set_extras(extras)

    def set_extras(self, extras: SeerWorkflowConfigExtras) -> None:
        self.definition.validate_settings(extras)
        new_extras = extras.dict(exclude_none=True)
        current_extras = {k: v for k, v in self.config.extras.items() if v is not None}
        if current_extras == new_extras:
            return
        self.config.extras = new_extras
        self.mark("extras")

    def current_service_account_grant(self) -> SeerServiceAccountGrant:
        """The grant of the automation's service account, as last replicated to the cell."""
        replica = self._service_account_replica()
        return SeerServiceAccountGrant(
            scopes=replica.scope_list,
            project_ids=list(
                ServiceAccountProjectReplica.objects.filter(service_account=replica).values_list(
                    "project_id", flat=True
                )
            ),
            all_projects=replica.all_projects,
        )

    def set_service_account_grant(self, grant: SeerServiceAccountGrant) -> bool:
        """Replace the scopes and projects of the automation's service account.

        Returns whether the grant differs from the replicated one. Callers must authorize
        the grant and audit a change.
        """
        scopes = validate_service_account_grant(self.config.organization_id, grant)
        replica = self._service_account_replica()
        # Sent even when the replica already matches: it can lag control, and applying the
        # same grant twice changes nothing.
        service_account_grant_update_outbox(
            organization_id=self.config.organization_id,
            service_account_id=replica.service_account_id,
            scope_list=scopes,
            project_ids=grant.project_ids,
            all_projects=grant.all_projects,
        ).save()
        if grant == self.current_service_account_grant():
            return False
        self.mark_related_changed()
        return True

    def set_scope(self, selection: ScopeSelection) -> None:
        """Replace which projects the automation covers, in the form its trigger takes.

        Callers must authorize the change; this only checks that the selection belongs to
        the workflow's organization.
        """
        self.definition.set_scope(self, selection)

    def _backing_workflow(self) -> Workflow:
        workflow = self.config.backing_workflow
        if workflow is None:
            raise WorkflowUpdateError("The automation has no backing workflow")
        return workflow

    def _service_account_replica(self) -> ServiceAccountReplica:
        if self.config.service_account_id is None:
            raise WorkflowUpdateError("The automation doesn't have a service account")
        replica = ServiceAccountReplica.objects.get_or_none(
            service_account_id=self.config.service_account_id,
            organization_id=self.config.organization_id,
            is_active=True,
        )
        if replica is None:
            logger.warning(
                "seer.workflow.service_account_missing",
                extra={
                    "organization_id": self.config.organization_id,
                    "config_id": self.config.id,
                    "service_account_id": self.config.service_account_id,
                },
            )
            raise WorkflowUpdateError("The automation's service account can't be found")
        return replica

    def _investigation_action(self) -> Action:
        try:
            return Action.objects.get(
                type=Action.Type.SEER_INVESTIGATION,
                **{ACTION_WORKFLOW_ID: self._backing_workflow().id},
            )
        except Action.DoesNotExist as e:
            raise WorkflowUpdateError("The automation has no investigation action") from e
