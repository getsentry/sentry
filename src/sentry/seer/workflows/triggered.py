from __future__ import annotations

from collections.abc import Sequence
from functools import partial
from typing import Annotated, Literal, assert_never
from uuid import uuid4

from django.db import router, transaction
from django.db.models import QuerySet
from pydantic import BaseModel, Field, validator

from sentry import features
from sentry.constants import ObjectStatus
from sentry.models.activity import Activity
from sentry.models.group import Group
from sentry.models.project import Project
from sentry.options.rollout import in_rollout_group
from sentry.seer.models.workflow import (
    SeerWorkflowConfig,
    SeerWorkflowConfigExtras,
    SeerWorkflowExecutionExtras,
    SeerWorkflowFilters,
    SeerWorkflowRunExecution,
    SeerWorkflowStrategy,
    WorkflowRunError,
)
from sentry.seer.workflows.base import (
    ACTION_WORKFLOW_ID,
    ActionAdmission,
    AllProjects,
    ConfigUpdate,
    IgnoredRun,
    IssueTrigger,
    IssueTriggeredDefinition,
    ScopeSelection,
    SelectedMonitors,
    SelectedProjects,
    WorkflowUpdateError,
    validate_project_ids,
)
from sentry.seer.workflows.runs import SeerWorkflowRunLifecycle
from sentry.seer.workflows.scheduled import start_prompt_workflow
from sentry.services.eventstore.models import GroupEvent
from sentry.types.activity import ActivityType
from sentry.workflow_engine.defaults.detectors import ensure_default_all_projects_detector
from sentry.workflow_engine.models import (
    Action,
    Detector,
    DetectorWorkflow,
    Workflow,
)
from sentry.workflow_engine.types import ActionInvocation, WorkflowEventData
from sentry.workflow_engine.typings.grouptype import IssueStreamGroupType

ALL_PROJECTS_DETECTOR_ROLLOUT = "workflow_engine.all_projects_detectors.rollout-rate"

RESOLVED_ACTIVITIES = frozenset(
    {
        ActivityType.SET_RESOLVED.value,
        ActivityType.SET_RESOLVED_IN_RELEASE.value,
        ActivityType.SET_RESOLVED_BY_AGE.value,
        ActivityType.SET_RESOLVED_IN_COMMIT.value,
    }
)


class TriggerSettings(BaseModel):
    triggers: list[IssueTrigger]

    class Config:
        extra = "forbid"

    @validator("triggers")
    def triggers_are_unique_and_not_empty(cls, value: list[IssueTrigger]) -> list[IssueTrigger]:
        if not value:
            raise ValueError("Choose at least one trigger")
        return sorted(set(value))


class EventSource(BaseModel):
    type: Literal["event"] = "event"
    event_id: str


class ActivitySource(BaseModel):
    type: Literal["activity"] = "activity"
    activity_id: int


class IssueTriggerInputs(BaseModel):
    trigger: IssueTrigger
    source: Annotated[EventSource | ActivitySource, Field(discriminator="type")]
    group_id: int
    group_short_id: str | None = None
    project_id: int
    invocation_source: Literal["wfe"] = "wfe"
    workflow_id: int
    action_id: int

    @property
    def trigger_key(self) -> str:
        key = f"{self.trigger}:{self.group_id}"
        # An issue is created once, but anything else can happen to it again.
        if self.trigger == IssueTrigger.ISSUE_CREATED:
            return key
        source = self.source
        return f"{key}:{source.event_id if isinstance(source, EventSource) else source.activity_id}"


class TriggeredDefinition(IssueTriggeredDefinition[IssueTriggerInputs]):
    """Runs the config's prompt when one of its triggers happens to an issue in its projects."""

    strategy = SeerWorkflowStrategy.TRIGGERED_INVESTIGATION
    inputs_type = IssueTriggerInputs
    settings_type = TriggerSettings
    takes_action_settings = True
    scoped_by: Literal["projects", "monitors"] = "monitors"

    def setup(self, update: ConfigUpdate, workflow: Workflow) -> None:
        self.add_investigation_action(workflow)

    def projects(self, config: SeerWorkflowConfig) -> QuerySet[Project]:
        projects = Project.objects.filter(
            organization_id=config.organization_id, status=ObjectStatus.ACTIVE
        )
        if SeerWorkflowFilters.parse_obj(config.filters).all_projects:
            return projects
        return projects.filter(
            id__in=DetectorWorkflow.objects.filter(
                workflow_id=config.backing_workflow_id, detector__status=ObjectStatus.ACTIVE
            ).values("detector__project_id")
        )

    def connected_project_ids(
        self, configs: Sequence[SeerWorkflowConfig], project_ids: Sequence[int]
    ) -> list[tuple[int, int]]:
        """Return (config id, project id) for each of ``project_ids`` the configs are connected to."""
        return list(
            DetectorWorkflow.objects.filter(
                workflow__seer_workflow_config__in=[
                    config for config in configs if config.strategy == self.strategy
                ],
                detector__status=ObjectStatus.ACTIVE,
                detector__project_id__in=project_ids,
            )
            .order_by("detector__project_id")
            .values_list("workflow__seer_workflow_config", "detector__project_id")
            .distinct()
        )

    def set_scope(self, update: ConfigUpdate, selection: ScopeSelection) -> None:
        """Connect the backing workflow to the issue stream monitors of the selected projects."""
        config = update.config
        match selection:
            case AllProjects():
                # Only the all-projects detector covers every project, including later ones.
                if not in_rollout_group(ALL_PROJECTS_DETECTOR_ROLLOUT, config.organization_id):
                    raise WorkflowUpdateError("Triggered automations must select their projects.")
                wanted = {ensure_default_all_projects_detector(config.organization_id).id}
            case SelectedProjects(project_ids=selected):
                validate_project_ids(config.organization_id, set(selected))
                detectors = list(
                    Detector.objects.filter(
                        project_id__in=selected, type=IssueStreamGroupType.slug
                    ).values_list("project_id", "id")
                )
                if {project_id for project_id, _ in detectors} != set(selected):
                    raise WorkflowUpdateError(
                        "Selected projects must have an issue stream monitor."
                    )
                wanted = {detector_id for _, detector_id in detectors}
            case SelectedMonitors(monitor_ids=selected):
                wanted = set(
                    Detector.objects.filter(
                        id__in=selected,
                        project__organization_id=config.organization_id,
                        project__status=ObjectStatus.ACTIVE,
                        status=ObjectStatus.ACTIVE,
                    ).values_list("id", flat=True)
                )
                if wanted != set(selected):
                    raise WorkflowUpdateError(
                        "Selected monitors must be active monitors in this organization."
                    )
            case _:
                assert_never(selection)

        if config.backing_workflow_id is None:
            raise WorkflowUpdateError("The automation's workflow was deleted.")
        if self.connect_monitors(config.backing_workflow_id, wanted) != wanted:
            update.mark_related_changed()

        filters = SeerWorkflowFilters.parse_obj(config.filters)
        all_projects = isinstance(selection, AllProjects)
        if filters.all_projects != all_projects:
            filters.all_projects = all_projects
            config.filters = config.filters | filters.dict()
            update.mark("filters")

    def triggers(self, config: SeerWorkflowConfig) -> list[IssueTrigger]:
        extras = SeerWorkflowConfigExtras.parse_obj(config.extras)
        return TriggerSettings.parse_obj(extras.trigger_settings or {}).triggers

    def sync(self, config: SeerWorkflowConfig) -> None:
        if config.backing_workflow is not None:
            self.set_triggers(config.backing_workflow, self.triggers(config))

    def fired_trigger(self, event_data: WorkflowEventData) -> IssueTrigger | None:
        """Which trigger happened; workflow engine only says that one of the conditions passed."""
        event = event_data.event
        state = event_data.group_state
        match event:
            case Activity() if event.type in RESOLVED_ACTIVITIES:
                return IssueTrigger.ISSUE_RESOLVED
            case GroupEvent() if state and state["is_new"]:
                return IssueTrigger.ISSUE_CREATED
            case GroupEvent() if (state and state["is_regression"]) or event_data.has_escalated:
                return IssueTrigger.ISSUE_UNRESOLVED
        return None

    def admit_action(self, invocation: ActionInvocation, *, config_id: int) -> ActionAdmission:
        group = invocation.event_data.require_group()
        if not features.has("organizations:seer-automations", group.organization):
            return IgnoredRun("feature_disabled")
        event = invocation.event_data.event
        trigger = self.fired_trigger(invocation.event_data)
        source: EventSource | ActivitySource
        if trigger is None:
            return IgnoredRun("unsupported_trigger")
        elif isinstance(event, GroupEvent):
            source, environment = EventSource(event_id=event.event_id), event.get_tag("environment")
        elif isinstance(event, Activity):
            source, environment = ActivitySource(activity_id=event.id), None
        else:
            return IgnoredRun("unsupported_trigger")
        inputs = IssueTriggerInputs(
            trigger=trigger,
            source=source,
            group_id=group.id,
            group_short_id=group.qualified_short_id,
            project_id=group.project_id,
            workflow_id=invocation.workflow_id,
            action_id=invocation.action.id,
        )
        return self.admit_issue_run(
            group.organization.id,
            config_id,
            project_id=group.project_id,
            environment=environment,
            trigger_key=inputs.trigger_key,
            inputs=inputs,
        )

    def accepts(self, config: SeerWorkflowConfig, inputs: IssueTriggerInputs) -> bool:
        # A trigger condition can also pass for an event that is another trigger.
        return inputs.trigger in self.triggers(config)

    def prompt_with_trigger(self, prompt: str, trigger: IssueTrigger, group: Group) -> str:
        """The user's prompt, followed by which trigger fired and the issue it fired for."""
        return (
            f"{prompt}\n\n"
            "<trigger>\n"
            f"type: {trigger.value}\n"
            f"issue: {group.qualified_short_id} (id {group.id})\n"
            f"title: {group.title}\n"
            f"project: {group.project.slug}\n"
            f"url: {group.get_absolute_url()}\n"
            "</trigger>"
        )

    def dispatch(
        self, config: SeerWorkflowConfig, run: SeerWorkflowRunLifecycle, inputs: IssueTriggerInputs
    ) -> None:
        settings = Action.objects.values_list("data", flat=True).get_or_none(
            type=Action.Type.SEER_INVESTIGATION,
            **{ACTION_WORKFLOW_ID: config.backing_workflow_id},
        )
        (execution,) = run.create_executions([SeerWorkflowExecutionExtras()])
        execution = run.start_execution(execution.id)
        prompt = (settings or {}).get("prompt")
        if not prompt:
            run.complete_execution(
                execution.id,
                error=WorkflowRunError(
                    code="dispatch_failed", message="The automation has no prompt."
                ),
            )
            return
        group = Group.objects.select_related("project").get(id=inputs.group_id)
        name = config.backing_workflow.name if config.backing_workflow else "Seer automation"
        transaction.on_commit(
            partial(
                start_prompt_workflow,
                config,
                run,
                execution,
                uuid4(),
                self.prompt_with_trigger(prompt, inputs.trigger, group),
                title=f"{name}: {group.qualified_short_id}",
                project_ids=[group.project_id],
            ),
            using=router.db_for_write(SeerWorkflowRunExecution),
        )
