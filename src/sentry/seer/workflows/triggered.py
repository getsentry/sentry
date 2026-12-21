from __future__ import annotations

from collections.abc import Sequence
from functools import partial
from typing import Annotated, Literal, assert_never
from uuid import uuid4

from django.db import router, transaction
from django.db.models import Q, QuerySet
from pydantic import BaseModel, Field

from sentry import features
from sentry.constants import ALL_ACCESS_PROJECT_ID, ObjectStatus
from sentry.models.activity import Activity
from sentry.models.group import Group
from sentry.models.project import Project
from sentry.options.rollout import in_rollout_group
from sentry.seer.models.workflow import (
    SeerWorkflowConfig,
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
    NoSettings,
    ScopeSelection,
    SelectedMonitors,
    SelectedProjects,
    WorkflowUpdateError,
    validate_project_ids,
)
from sentry.seer.workflows.breached_metrics import get_config_monitors_bulk
from sentry.seer.workflows.runs import SeerWorkflowRunLifecycle
from sentry.seer.workflows.scheduled import start_prompt_workflow
from sentry.services.eventstore.models import GroupEvent
from sentry.types.activity import ActivityType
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
    settings_type = NoSettings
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

    def scope(
        self,
        organization_id: int,
        *,
        monitor_ids: Sequence[int] | None,
        all_issues_monitor_project_ids: Sequence[int] | None,
        current: SeerWorkflowConfig | None = None,
    ) -> SelectedMonitors:
        """
        ``monitor_ids`` plus the all-issues monitor of each project in
        ``all_issues_monitor_project_ids``, where ``[-1]`` is the one monitor that covers
        every project. None keeps that part of ``current``'s scope.
        """
        # Its id would otherwise select every project without the all-projects access check.
        if monitor_ids and Detector.objects.filter(id__in=monitor_ids, project=None).exists():
            raise WorkflowUpdateError("The all-projects monitor is selected as all projects.")
        if all_issues_monitor_project_ids is None:
            covers_all_projects = (
                current is not None and SeerWorkflowFilters.parse_obj(current.filters).all_projects
            )
        else:
            covers_all_projects = list(all_issues_monitor_project_ids) == [ALL_ACCESS_PROJECT_ID]
        if covers_all_projects:
            if not in_rollout_group(ALL_PROJECTS_DETECTOR_ROLLOUT, organization_id):
                raise WorkflowUpdateError("Triggered automations must select their projects.")
            all_projects_monitor = Detector.objects.filter(
                type=IssueStreamGroupType.slug,
                project=None,
                config__organization_id=organization_id,
                status=ObjectStatus.ACTIVE,
            ).first()
            if all_projects_monitor is None:
                raise WorkflowUpdateError("This organization has no all-projects monitor.")
            return SelectedMonitors((*(monitor_ids or ()), all_projects_monitor.id))

        connected = get_config_monitors_bulk([current]).get(current.id, []) if current else []
        if monitor_ids is None:
            monitor_ids = [m.monitor_id for m in connected if not m.all_issues]
        if all_issues_monitor_project_ids is None:
            all_issues_monitor_ids = [m.monitor_id for m in connected if m.all_issues]
        else:
            all_issues_monitor_ids = self.all_issues_monitor_ids(
                organization_id, all_issues_monitor_project_ids
            )
        return SelectedMonitors((*monitor_ids, *all_issues_monitor_ids))

    def all_issues_monitor_ids(self, organization_id: int, project_ids: Sequence[int]) -> list[int]:
        """The monitor that covers every issue in a project, for each of ``project_ids``."""
        validate_project_ids(organization_id, set(project_ids))
        monitors = list(
            Detector.objects.filter(
                project_id__in=project_ids,
                type=IssueStreamGroupType.slug,
                status=ObjectStatus.ACTIVE,
            ).values_list("project_id", "id")
        )
        if {project_id for project_id, _ in monitors} != set(project_ids):
            raise WorkflowUpdateError("Selected projects must have an active all-issues monitor.")
        return [monitor_id for _, monitor_id in monitors]

    def set_scope(self, update: ConfigUpdate, selection: ScopeSelection) -> None:
        """Connect the backing workflow to the selected monitors."""
        config = update.config
        match selection:
            case SelectedMonitors(monitor_ids=selected):
                # The monitor that covers every project, including later ones, has no project.
                monitors = list(
                    Detector.objects.filter(id__in=selected, status=ObjectStatus.ACTIVE)
                    .filter(
                        Q(
                            project__organization_id=config.organization_id,
                            project__status=ObjectStatus.ACTIVE,
                        )
                        | Q(
                            project__isnull=True,
                            type=IssueStreamGroupType.slug,
                            config__organization_id=config.organization_id,
                        )
                    )
                    .values_list("id", "project_id")
                )
                wanted = {monitor_id for monitor_id, _ in monitors}
                if wanted != set(selected):
                    raise WorkflowUpdateError(
                        "Selected monitors must be active monitors in this organization."
                    )
                all_projects = any(project_id is None for _, project_id in monitors)
                if all_projects and len(wanted) > 1:
                    raise WorkflowUpdateError("All projects cannot be combined with monitors.")
            case AllProjects() | SelectedProjects():
                raise WorkflowUpdateError("Triggered automations select their scope by monitors.")
            case _:
                assert_never(selection)

        if config.backing_workflow_id is None:
            raise WorkflowUpdateError("The automation's workflow was deleted.")
        if self.connect_monitors(config.backing_workflow_id, wanted) != wanted:
            update.mark_related_changed()

        filters = SeerWorkflowFilters.parse_obj(config.filters)
        if filters.all_projects != all_projects:
            filters.all_projects = all_projects
            config.filters = config.filters | filters.dict()
            update.mark("filters")

    def fired_trigger(self, event_data: WorkflowEventData) -> IssueTrigger | None:
        """Which trigger happened; workflow engine only says that one of the conditions passed."""
        event = event_data.event
        state = event_data.group_state
        match event:
            case Activity() if event.type in RESOLVED_ACTIVITIES:
                return IssueTrigger.ISSUE_RESOLVED
            case GroupEvent() if state and state["is_new"]:
                return IssueTrigger.ISSUE_CREATED
            case GroupEvent() if state and state["is_regression"]:
                return IssueTrigger.ISSUE_UNRESOLVED
            case GroupEvent() if event_data.has_escalated:
                return IssueTrigger.ISSUE_ESCALATED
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
        workflow = config.backing_workflow
        return workflow is not None and inputs.trigger in self.triggers(workflow)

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
