from __future__ import annotations

from functools import partial
from typing import Annotated, Literal
from uuid import uuid4

from django.db import router, transaction
from django.db.models import QuerySet
from pydantic import BaseModel, Field, validator

from sentry import features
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
    AutomationDefinition,
    ConfigUpdate,
    IgnoredRun,
    IssueTrigger,
    ScopeSelection,
    SelectedMonitors,
    WorkflowUpdateError,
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


ACTIVITY_TRIGGERS = {
    ActivityType.SET_RESOLVED.value: IssueTrigger.ISSUE_RESOLVED,
    ActivityType.SET_RESOLVED_IN_RELEASE.value: IssueTrigger.ISSUE_RESOLVED,
    ActivityType.SET_RESOLVED_BY_AGE.value: IssueTrigger.ISSUE_RESOLVED,
    ActivityType.SET_RESOLVED_IN_COMMIT.value: IssueTrigger.ISSUE_RESOLVED,
}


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


def fired_trigger(
    event_data: WorkflowEventData,
) -> tuple[IssueTrigger, EventSource | ActivitySource] | None:
    event = event_data.event
    if isinstance(event, Activity):
        trigger = ACTIVITY_TRIGGERS.get(event.type)
        return (trigger, ActivitySource(activity_id=event.id)) if trigger else None
    if not isinstance(event, GroupEvent):
        return None
    source = EventSource(event_id=event.event_id)
    state = event_data.group_state
    if state is not None and state["is_new"]:
        return IssueTrigger.ISSUE_CREATED, source
    if (state is not None and state["is_regression"]) or event_data.has_escalated:
        return IssueTrigger.ISSUE_UNRESOLVED, source
    return None


def trigger_key_for(inputs: IssueTriggerInputs) -> str:
    key = f"{inputs.trigger}:{inputs.group_id}"
    # An issue is created once, but anything else can happen to it again.
    if inputs.trigger == IssueTrigger.ISSUE_CREATED:
        return key
    source = inputs.source
    return f"{key}:{source.event_id if isinstance(source, EventSource) else source.activity_id}"


def prompt_for_issue(prompt: str, trigger: IssueTrigger, group: Group) -> str:
    return (
        f"{prompt}\n\n"
        "<trigger>\n"
        f"event: {trigger.value}\n"
        f"issue: {group.qualified_short_id} (id {group.id})\n"
        f"title: {group.title}\n"
        f"project: {group.project.slug}\n"
        f"url: {group.get_absolute_url()}\n"
        "</trigger>"
    )


class TriggeredDefinition(AutomationDefinition[IssueTriggerInputs]):
    """Runs the config's prompt when one of its triggers happens to an issue in its projects."""

    strategy = SeerWorkflowStrategy.TRIGGERED_INVESTIGATION
    inputs_type = IssueTriggerInputs
    settings_type = TriggerSettings
    takes_action_settings = True
    scoped_by: Literal["projects", "monitors"] = "projects"

    def projects(self, config: SeerWorkflowConfig) -> QuerySet[Project]:
        return self.selected_projects(config)

    def setup(self, update: ConfigUpdate, workflow: Workflow) -> None:
        self.add_investigation_action(workflow)

    def set_scope(self, update: ConfigUpdate, selection: ScopeSelection) -> None:
        if isinstance(selection, SelectedMonitors):
            raise WorkflowUpdateError("This automation type does not support monitor selection.")
        # Only the all-projects detector covers every project, including ones created later.
        if isinstance(selection, AllProjects) and not in_rollout_group(
            ALL_PROJECTS_DETECTOR_ROLLOUT, update.config.organization_id
        ):
            raise WorkflowUpdateError("Triggered automations must select their projects.")
        self.set_project_scope(update, selection)

    def triggers(self, config: SeerWorkflowConfig) -> list[IssueTrigger]:
        extras = SeerWorkflowConfigExtras.parse_obj(config.extras)
        return TriggerSettings.parse_obj(extras.trigger_settings or {}).triggers

    def sync(self, config: SeerWorkflowConfig) -> None:
        workflow = config.backing_workflow
        if workflow is None:
            return
        self.set_triggers(workflow, self.triggers(config))

        if SeerWorkflowFilters.parse_obj(config.filters).all_projects:
            wanted = {ensure_default_all_projects_detector(config.organization_id).id}
        else:
            wanted = set(
                Detector.objects.filter(
                    project_id__in=self.selected_projects(config).values("id"),
                    type=IssueStreamGroupType.slug,
                ).values_list("id", flat=True)
            )
        connections = DetectorWorkflow.objects.filter(workflow=workflow)
        existing = set(connections.values_list("detector_id", flat=True))
        connections.exclude(detector_id__in=wanted).delete()
        DetectorWorkflow.objects.bulk_create(
            [
                DetectorWorkflow(workflow=workflow, detector_id=detector_id)
                for detector_id in sorted(wanted - existing)
            ]
        )

    def admit_action(self, invocation: ActionInvocation, *, config_id: int) -> ActionAdmission:
        group = invocation.event_data.require_group()
        if not features.has("organizations:seer-automations", group.organization):
            return IgnoredRun("feature_disabled")
        fired = fired_trigger(invocation.event_data)
        if fired is None:
            return IgnoredRun("unsupported_trigger")
        trigger, source = fired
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
            environment=None,
            trigger_key=trigger_key_for(inputs),
            inputs=inputs,
            dispatch=lambda config, run: self.dispatch(config, run, trigger, group),
            # A trigger condition can also pass for an event that is another trigger.
            accepts=lambda config: trigger in self.triggers(config),
        )

    def dispatch(
        self,
        config: SeerWorkflowConfig,
        run: SeerWorkflowRunLifecycle,
        trigger: IssueTrigger,
        group: Group,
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
        name = config.backing_workflow.name if config.backing_workflow else "Seer automation"
        transaction.on_commit(
            partial(
                start_prompt_workflow,
                config,
                run,
                execution,
                uuid4(),
                prompt_for_issue(prompt, trigger, group),
                title=f"{name}: {group.qualified_short_id}",
                project_ids=[group.project_id],
            ),
            using=router.db_for_write(SeerWorkflowRunExecution),
        )
