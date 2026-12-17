from __future__ import annotations

from collections.abc import Collection
from enum import StrEnum
from functools import partial
from typing import Annotated, Any, Literal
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
    SeerWorkflowRunSource,
    SeerWorkflowStrategy,
    WorkflowRunError,
)
from sentry.seer.workflows.base import (
    ACTION_WORKFLOW_ID,
    AcceptedRun,
    ActionAdmission,
    AllProjects,
    AutomationDefinition,
    ConfigUpdate,
    IgnoredRun,
    RejectedRun,
    ScopeSelection,
    SelectedMonitors,
    WorkflowUpdateError,
    lock_config,
    selected_projects,
    set_project_selection,
)
from sentry.seer.workflows.runs import SeerWorkflowRunLifecycle
from sentry.seer.workflows.scheduled import start_automation_prompt
from sentry.services.eventstore.models import GroupEvent
from sentry.types.activity import ActivityType
from sentry.utils import json
from sentry.workflow_engine.defaults.detectors import ensure_default_all_projects_detector
from sentry.workflow_engine.handlers.condition.seer_activity_trigger_handler import (
    SeerActivityTriggerStage,
)
from sentry.workflow_engine.models import (
    Action,
    DataCondition,
    DataConditionGroup,
    DataConditionGroupAction,
    Detector,
    DetectorWorkflow,
    Workflow,
    WorkflowDataConditionGroup,
)
from sentry.workflow_engine.models.data_condition import Condition
from sentry.workflow_engine.types import ActionInvocation, WorkflowEventData
from sentry.workflow_engine.typings.grouptype import IssueStreamGroupType

ISSUE_EVENT_FEATURE = "organizations:seer-issue-event-automations"
ALL_PROJECTS_DETECTOR_ROLLOUT = "workflow_engine.all_projects_detectors.rollout-rate"


class IssueTrigger(StrEnum):
    """Something that happens to an issue, named as the matching webhook event is."""

    ISSUE_CREATED = "issue.created"
    ISSUE_RESOLVED = "issue.resolved"
    ISSUE_UNRESOLVED = "issue.unresolved"
    SEER_ROOT_CAUSE_COMPLETED = "seer.root_cause_completed"
    SEER_SOLUTION_COMPLETED = "seer.solution_completed"
    SEER_CODING_COMPLETED = "seer.coding_completed"
    SEER_PR_READY_FOR_REVIEW = "seer.pr_ready_for_review"


SEER_STAGES = {
    IssueTrigger.SEER_ROOT_CAUSE_COMPLETED: SeerActivityTriggerStage.RCA_COMPLETED,
    IssueTrigger.SEER_SOLUTION_COMPLETED: SeerActivityTriggerStage.SOLUTION_COMPLETED,
    IssueTrigger.SEER_CODING_COMPLETED: SeerActivityTriggerStage.CODING_COMPLETED,
    IssueTrigger.SEER_PR_READY_FOR_REVIEW: SeerActivityTriggerStage.PR_READY_FOR_REVIEW,
}

ACTIVITY_TRIGGERS = {
    ActivityType.SET_RESOLVED.value: IssueTrigger.ISSUE_RESOLVED,
    ActivityType.SET_RESOLVED_IN_RELEASE.value: IssueTrigger.ISSUE_RESOLVED,
    ActivityType.SET_RESOLVED_BY_AGE.value: IssueTrigger.ISSUE_RESOLVED,
    ActivityType.SET_RESOLVED_IN_COMMIT.value: IssueTrigger.ISSUE_RESOLVED,
    ActivityType.SEER_RCA_COMPLETED.value: IssueTrigger.SEER_ROOT_CAUSE_COMPLETED,
    ActivityType.SEER_SOLUTION_COMPLETED.value: IssueTrigger.SEER_SOLUTION_COMPLETED,
    ActivityType.SEER_CODING_COMPLETED.value: IssueTrigger.SEER_CODING_COMPLETED,
    ActivityType.SEER_PR_READY_FOR_REVIEW.value: IssueTrigger.SEER_PR_READY_FOR_REVIEW,
}


def trigger_conditions(triggers: Collection[IssueTrigger]) -> list[tuple[Condition, Any]]:
    """The workflow trigger conditions, as (type, comparison), that fire on any of `triggers`."""
    conditions: list[tuple[Condition, Any]] = []
    if IssueTrigger.ISSUE_CREATED in triggers:
        conditions.append((Condition.FIRST_SEEN_EVENT, True))
    if IssueTrigger.ISSUE_RESOLVED in triggers:
        conditions.append((Condition.ISSUE_RESOLVED_TRIGGER, True))
    if IssueTrigger.ISSUE_UNRESOLVED in triggers:
        conditions.append((Condition.REGRESSION_EVENT, True))
        conditions.append((Condition.REAPPEARED_EVENT, True))
    stages = sorted(stage.value for trigger, stage in SEER_STAGES.items() if trigger in triggers)
    if stages:
        conditions.append((Condition.SEER_ACTIVITY_TRIGGER, stages))
    return conditions


def set_trigger_conditions(workflow: Workflow, triggers: Collection[IssueTrigger]) -> None:
    """Make the workflow fire on exactly `triggers`."""
    group = workflow.when_condition_group
    if group is None:
        group = DataConditionGroup.objects.create(
            organization_id=workflow.organization_id,
            logic_type=DataConditionGroup.Type.ANY_SHORT_CIRCUIT,
        )
        workflow.when_condition_group = group
        workflow.save(update_fields=["when_condition_group", "date_updated"])

    def key(condition: tuple[str, Any]) -> str:
        return json.dumps(condition)

    wanted = trigger_conditions(triggers)
    existing = DataCondition.objects.filter(condition_group=group)
    if sorted(map(key, existing.values_list("type", "comparison"))) == sorted(map(key, wanted)):
        return
    existing.delete()
    for condition_type, comparison in wanted:
        DataCondition.objects.create(
            condition_group=group,
            type=condition_type,
            comparison=comparison,
            condition_result=True,
        )


class IssueEventSettings(BaseModel):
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


class IssueEventInputs(BaseModel):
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
    """Which trigger a workflow event is, if any."""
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


def trigger_key_for(inputs: IssueEventInputs) -> str:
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


class IssueEventDefinition(AutomationDefinition[IssueEventInputs]):
    """Runs the config's prompt when one of its triggers happens to an issue in its projects.

    The backing workflow holds the trigger conditions and is connected to the issue stream
    detectors of the config's projects. Both follow the config and are rebuilt by ``sync``.
    """

    strategy = SeerWorkflowStrategy.ISSUE_EVENT_INVESTIGATION
    inputs_type = IssueEventInputs
    settings_type = IssueEventSettings
    takes_action_settings = True
    scoped_by: Literal["projects", "monitors"] = "projects"

    def projects(self, config: SeerWorkflowConfig) -> QuerySet[Project]:
        return selected_projects(config)

    def setup(self, update: ConfigUpdate, workflow: Workflow) -> None:
        action = Action.objects.create(type=Action.Type.SEER_INVESTIGATION, config={}, data={})
        action_group = DataConditionGroup.objects.create(
            organization_id=update.config.organization_id, logic_type=DataConditionGroup.Type.ALL
        )
        WorkflowDataConditionGroup.objects.create(workflow=workflow, condition_group=action_group)
        DataConditionGroupAction.objects.create(condition_group=action_group, action=action)

    def set_scope(self, update: ConfigUpdate, selection: ScopeSelection) -> None:
        if isinstance(selection, SelectedMonitors):
            raise WorkflowUpdateError("This automation type does not support monitor selection.")
        # Only the all-projects detector covers every project, including ones created later.
        if isinstance(selection, AllProjects) and not in_rollout_group(
            ALL_PROJECTS_DETECTOR_ROLLOUT, update.config.organization_id
        ):
            raise WorkflowUpdateError("Issue event automations must select their projects.")
        set_project_selection(update, selection)

    def triggers(self, config: SeerWorkflowConfig) -> list[IssueTrigger]:
        extras = SeerWorkflowConfigExtras.parse_obj(config.extras)
        return IssueEventSettings.parse_obj(extras.trigger_settings or {}).triggers

    def sync(self, config: SeerWorkflowConfig) -> None:
        workflow = config.backing_workflow
        if workflow is None:
            return
        set_trigger_conditions(workflow, self.triggers(config))

        if SeerWorkflowFilters.parse_obj(config.filters).all_projects:
            wanted = {ensure_default_all_projects_detector(config.organization_id).id}
        else:
            wanted = set(
                Detector.objects.filter(
                    project_id__in=selected_projects(config).values("id"),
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
        organization = group.organization
        if not features.has("organizations:seer-automations", organization) or not features.has(
            ISSUE_EVENT_FEATURE, organization
        ):
            return IgnoredRun("feature_disabled")
        fired = fired_trigger(invocation.event_data)
        if fired is None:
            return IgnoredRun("unsupported_trigger")
        trigger, source = fired
        inputs = IssueEventInputs(
            trigger=trigger,
            source=source,
            group_id=group.id,
            group_short_id=group.qualified_short_id,
            project_id=group.project_id,
            workflow_id=invocation.workflow_id,
            action_id=invocation.action.id,
        )
        try:
            with lock_config(organization.id, config_id) as config:
                if not self.is_enabled(config):
                    return IgnoredRun("config_disabled")
                # A trigger condition can also pass for an event that is another trigger.
                if trigger not in self.triggers(config):
                    return IgnoredRun("unsupported_trigger")
                if not self.covers(config, group.project_id, None):
                    return IgnoredRun("out_of_scope")

                run = self.admit_run(
                    config,
                    trigger_key=trigger_key_for(inputs),
                    source=SeerWorkflowRunSource.EVENT,
                    inputs=inputs,
                )
                if run.rejection is not None:
                    return RejectedRun(
                        run=run.lifecycle.get_run(), reason=run.rejection, created=run.created
                    )
                if run.created:
                    run.lifecycle.start()
                    self.dispatch(config, run.lifecycle, trigger, group)
                return AcceptedRun(run=run.lifecycle.get_run(), created=run.created)
        except SeerWorkflowConfig.DoesNotExist:
            return IgnoredRun("configuration_unavailable")

    def dispatch(
        self,
        config: SeerWorkflowConfig,
        run: SeerWorkflowRunLifecycle,
        trigger: IssueTrigger,
        group: Group,
    ) -> None:
        """Start the prompt's investigation on the issue and leave the execution running."""
        settings = Action.objects.values_list("data", flat=True).get_or_none(
            type=Action.Type.SEER_INVESTIGATION,
            **{ACTION_WORKFLOW_ID: config.backing_workflow_id},
        )
        (execution,) = run.create_executions([SeerWorkflowExecutionExtras()])
        execution = run.start_execution(execution.id)
        prompt = (settings or {}).get("prompt")
        if not prompt:
            error = WorkflowRunError(
                code="dispatch_failed", message="The automation has no prompt."
            )
        elif config.service_account_id is None:
            error = WorkflowRunError(
                code="service_account_unavailable",
                message="The automation has no service account.",
            )
        else:
            name = config.backing_workflow.name if config.backing_workflow else "Seer automation"
            # The caller holds the config's lock, so the task starts once the execution commits.
            transaction.on_commit(
                partial(
                    start_automation_prompt.delay,
                    organization_id=run.organization_id,
                    run_id=run.run_id,
                    execution_id=execution.id,
                    automation_id=config.id,
                    service_account_id=config.service_account_id,
                    request_id=str(uuid4()),
                    title=f"{name}: {group.qualified_short_id}",
                    prompt=prompt_for_issue(prompt, trigger, group),
                    project_ids=[group.project_id],
                ),
                using=router.db_for_write(SeerWorkflowRunExecution),
            )
            return
        run.complete_execution(execution.id, error=error)
