"""
The scheduled automation: its trigger and action, and the sentry.cadence task that runs it.

Each firing records one run per scheduled time. The run's single execution starts an
investigation workflow and completes when that workflow finishes. No run history is created
while the execution flag is off.
"""

from __future__ import annotations

import logging
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any, ClassVar, Literal, assert_never
from uuid import UUID, uuid4

import sentry_sdk
from django.contrib.auth.models import AnonymousUser
from django.db import OperationalError, router, transaction
from django.db.models import QuerySet
from django.utils import timezone
from pydantic import BaseModel, root_validator, validator
from rest_framework.exceptions import PermissionDenied
from taskbroker_client.retry import Retry
from taskbroker_client.state import current_task

from sentry import features, search
from sentry.api.client import client
from sentry.api.event_search import SearchFilter
from sentry.api.helpers.group_index.index import parse_and_convert_issue_search_query
from sentry.auth.access import ServiceAccountAccess, from_service_account_auth
from sentry.cadence.api import (
    Schedule,
    ScheduledTriggerType,
    TriggerFiring,
    TriggerHandler,
    TriggerTarget,
    clear_schedule,
    cron,
    missing_targets,
    register_trigger_type,
    set_schedule,
)
from sentry.constants import ObjectStatus
from sentry.hybridcloud.rpc.service import RpcRemoteException
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.notebooks.models import Notebook
from sentry.notebooks.services.notebooks import NotebookValidationError
from sentry.seer.models.seer_api_models import SeerApiError
from sentry.seer.models.workflow import (
    SeerSkill,
    SeerWorkflowConfig,
    SeerWorkflowConfigExtras,
    SeerWorkflowConfigProject,
    SeerWorkflowExecutionExtras,
    SeerWorkflowFilters,
    SeerWorkflowRun,
    SeerWorkflowRunExecution,
    SeerWorkflowRunSource,
    SeerWorkflowStrategy,
    WorkflowRunError,
)
from sentry.seer.workflows.base import (
    ACTION_WORKFLOW_ID,
    AllProjects,
    AutomationDefinition,
    ConfigUpdate,
    LockedConfig,
    ScopeSelection,
    SelectedMonitors,
    SelectedProjects,
    WorkflowUpdateError,
    lock_config,
    validate_project_ids,
)
from sentry.seer.workflows.prompt import (
    create_automation_investigation,
    start_automation_prompt_workflow,
)
from sentry.seer.workflows.prompt_sections import PROMPT_SECTIONS_FEATURE, get_report_schema
from sentry.seer.workflows.runs import SeerWorkflowRunLifecycle
from sentry.service_accounts.auth import resolve_service_account
from sentry.silo.base import SiloMode
from sentry.snuba.referrer import Referrer
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import seer_tasks
from sentry.utils import metrics
from sentry.viewer_context import Actor, ActorType, ViewerContext, viewer_context_scope
from sentry.workflow_engine.models import (
    Action,
    Workflow,
)

logger = logging.getLogger(__name__)

SCHEDULED_EXECUTION_FEATURE = "organizations:seer-scheduled-automations"


class CronScheduleSettings(BaseModel):
    # Five-field cron expression, evaluated in ``timezone``.
    crontab: str
    # IANA timezone name, like ``America/New_York``.
    timezone: str = "UTC"

    class Config:
        extra = "forbid"

    @root_validator(skip_on_failure=True)
    def crontab_is_valid_in_timezone(cls, settings: dict[str, Any]) -> dict[str, Any]:
        cron(settings["crontab"], settings["timezone"])
        return settings


class ScheduleSettings(BaseModel):
    # Unset for backwards compatibility.
    # TODO(aliu): Only the first schedule is used for now. The rest are stored and ignored.
    cron_schedules: list[CronScheduleSettings] | None = None

    class Config:
        extra = "forbid"

    @validator("cron_schedules")
    def cron_schedules_are_not_empty(
        cls, value: list[CronScheduleSettings] | None
    ) -> list[CronScheduleSettings] | None:
        if value is not None and not value:
            raise ValueError("Set at least one cron schedule")
        return value


class ScheduledRunInputs(BaseModel):
    """The inputs of a scheduled run, recorded in its snapshot."""

    source: Literal["cron"] = "cron"
    scheduled_for: datetime


class ManualRunInputs(BaseModel):
    """The inputs of a manual run, recorded in its snapshot."""

    source: Literal["manual"] = "manual"
    user_id: int | None = None


def schedule_for(config: SeerWorkflowConfig) -> Schedule | None:
    """
    The schedule a scheduled `config` should run on, or None while it is disabled or has no
    cron schedules.
    """
    if not AutomationDefinition.is_enabled(config):
        return None
    extras = SeerWorkflowConfigExtras.parse_obj(config.extras)
    settings = ScheduleSettings.parse_obj(extras.trigger_settings or {})
    if settings.cron_schedules is None:
        return None
    return cron(settings.cron_schedules[0].crontab, settings.cron_schedules[0].timezone)


def sync_schedule(config: SeerWorkflowConfig) -> None:
    """
    Make a scheduled config's cadence schedule match `schedule_for`. Safe to call
    repeatedly, so call it after any change to a config's `enabled` or `schedule`.
    """
    schedule = schedule_for(config)
    if schedule is None:
        clear_schedule(
            organization_id=config.organization_id,
            trigger_type=ScheduledTriggerType.SEER_WORKFLOW,
            target_id=config.id,
        )
    else:
        set_schedule(
            organization_id=config.organization_id,
            trigger_type=ScheduledTriggerType.SEER_WORKFLOW,
            target_id=config.id,
            schedule=schedule,
        )


class ScheduleDefinition(AutomationDefinition[ScheduledRunInputs | ManualRunInputs]):
    """Runs on the config's schedule, over the projects the config selects."""

    strategy = SeerWorkflowStrategy.SCHEDULED_INVESTIGATION
    inputs_type = ScheduledRunInputs
    settings_type = ScheduleSettings
    takes_action_settings = True
    seeded_action_settings: ClassVar[Mapping[str, Any]] = {"skill": SeerSkill.AGENTIC_TRIAGE.value}
    scoped_by: Literal["projects", "monitors"] = "projects"

    def setup(self, update: ConfigUpdate, workflow: Workflow) -> None:
        self.add_investigation_action(workflow)

    def projects(self, config: SeerWorkflowConfig) -> QuerySet[Project]:
        projects = Project.objects.filter(
            organization_id=config.organization_id, status=ObjectStatus.ACTIVE
        )
        if not SeerWorkflowFilters.parse_obj(config.filters).all_projects:
            projects = projects.filter(
                id__in=SeerWorkflowConfigProject.objects.filter(config=config).values("project_id")
            )
        return projects

    def set_scope(self, update: ConfigUpdate, selection: ScopeSelection) -> None:
        match selection:
            case AllProjects():
                all_projects = True
                project_ids: set[int] = set()
            case SelectedProjects(project_ids=selected):
                all_projects = False
                project_ids = set(selected)
            case SelectedMonitors():
                raise WorkflowUpdateError(
                    "This automation type does not support monitor selection."
                )
            case _:
                assert_never(selection)

        config = update.config
        validate_project_ids(config.organization_id, project_ids)

        links = SeerWorkflowConfigProject.objects.filter(config=config)
        existing = set(links.values_list("project_id", flat=True))
        removed = existing - project_ids
        added = project_ids - existing
        if removed or added:
            links.filter(project_id__in=removed).delete()
            SeerWorkflowConfigProject.objects.bulk_create(
                [
                    SeerWorkflowConfigProject(config=config, project_id=project_id)
                    for project_id in sorted(added)
                ]
            )
            update.mark_related_changed()

        filters = SeerWorkflowFilters.parse_obj(config.filters)
        if filters.all_projects != all_projects:
            filters.all_projects = all_projects
            config.filters = config.filters | filters.dict()
            update.mark("filters")

    def sync(self, config: SeerWorkflowConfig) -> None:
        sync_schedule(config)

    def teardown(self, config: SeerWorkflowConfig) -> None:
        clear_schedule(
            organization_id=config.organization_id,
            trigger_type=ScheduledTriggerType.SEER_WORKFLOW,
            target_id=config.id,
        )

    def admit_firing(self, config: LockedConfig, scheduled_for: datetime) -> ScheduledRunOutcome:
        """Record one run per scheduled time, and dispatch it when it is new."""
        if not self.is_enabled(config):
            return ScheduledRunOutcome("ignored", reason="config_disabled")
        admitted = self.admit_run(
            config,
            trigger_key=trigger_key_for(scheduled_for),
            source=SeerWorkflowRunSource.CRON,
            inputs=ScheduledRunInputs(scheduled_for=scheduled_for),
        )
        if admitted.rejection is not None:
            return ScheduledRunOutcome(
                "rejected", reason=admitted.rejection, run=admitted.lifecycle.get_run()
            )
        if not admitted.created:
            return ScheduledRunOutcome("duplicate", run=admitted.lifecycle.get_run())
        admitted.lifecycle.start()
        self.dispatch(config, admitted.lifecycle)
        return ScheduledRunOutcome("accepted", run=admitted.lifecycle.get_run())

    def admit_manual_run(self, config: LockedConfig, user_id: int | None) -> ScheduledRunOutcome:
        if not self.is_enabled(config):
            return ScheduledRunOutcome("ignored", reason="config_disabled")
        admitted = self.admit_run(
            config,
            trigger_key=f"manual:{uuid4().hex}",
            source=SeerWorkflowRunSource.MANUAL,
            inputs=ManualRunInputs(user_id=user_id),
        )
        if admitted.rejection is not None:
            return ScheduledRunOutcome(
                "rejected", reason=admitted.rejection, run=admitted.lifecycle.get_run()
            )
        admitted.lifecycle.start()
        self.dispatch(config, admitted.lifecycle)
        return ScheduledRunOutcome("accepted", run=admitted.lifecycle.get_run())

    def dispatch(self, config: LockedConfig, run: SeerWorkflowRunLifecycle) -> None:
        """Start the configured investigation workflow and leave the execution running.

        The workflow run's terminal checkpoint completes the execution, and
        a periodic expiry task fails it if that never arrives.
        """
        settings = Action.objects.values_list("data", flat=True).get_or_none(
            type=Action.Type.SEER_INVESTIGATION,
            **{ACTION_WORKFLOW_ID: config.backing_workflow_id},
        )
        (execution,) = run.create_executions([SeerWorkflowExecutionExtras()])
        execution = run.start_execution(execution.id)
        request_id = uuid4()
        match settings or None:
            case {"prompt": str(prompt)}:
                start = partial(start_prompt_workflow, config, run, execution, request_id, prompt)
            case {"skill": SeerSkill.AGENTIC_TRIAGE} | None:
                start = partial(_start_agentic_triage, run, execution, request_id)
            case _:
                run.complete_execution(
                    execution.id,
                    error=WorkflowRunError(
                        code="dispatch_failed", message="Unsupported scheduled automation action."
                    ),
                )
                return

        # The caller holds the config's lock in a transaction, so the workflow starts once the
        # execution has committed.
        transaction.on_commit(start, using=router.db_for_write(SeerWorkflowRunExecution))


def start_prompt_workflow(
    config: SeerWorkflowConfig,
    run: SeerWorkflowRunLifecycle,
    execution: SeerWorkflowRunExecution,
    request_id: UUID,
    prompt: str,
    *,
    saved_prompt: str | None = None,
    title: str | None = None,
    project_ids: list[int] | None = None,
) -> None:
    """Pass `saved_prompt` when `prompt` adds details about this run to what the user saved."""

    def fail(code: str, message: str) -> None:
        error = WorkflowRunError(code=code, message=message)
        _record_prompt_start_outcome(
            error,
            organization_id=run.organization_id,
            run_id=run.run_id,
            execution_id=execution.id,
            request_id=str(request_id),
        )
        run.complete_execution(execution.id, error=error)

    if config.service_account_id is None:
        fail("service_account_unavailable", "The automation has no service account.")
        return
    if project_ids is None:
        snapshot = run.extras.snapshot
        # An investigation reads an empty project list as every project, never as no projects.
        if not snapshot.filters.all_projects and not snapshot.project_ids:
            fail("no_projects", "The automation has no active projects selected.")
            return
        project_ids = [] if snapshot.filters.all_projects else list(snapshot.project_ids)
    title = title or (
        config.backing_workflow.name if config.backing_workflow else "Scheduled investigation"
    )
    if features.has(PROMPT_SECTIONS_FEATURE, config.organization):
        add_prompt_sections.delay(
            organization_id=run.organization_id,
            run_id=run.run_id,
            execution_id=execution.id,
            automation_id=config.id,
            service_account_id=config.service_account_id,
            request_id=str(request_id),
            title=title,
            prompt=prompt,
            saved_prompt=saved_prompt or prompt,
            project_ids=project_ids,
        )
        return
    start_automation_prompt.delay(
        organization_id=run.organization_id,
        run_id=run.run_id,
        execution_id=execution.id,
        automation_id=config.id,
        service_account_id=config.service_account_id,
        request_id=str(request_id),
        title=title,
        prompt=prompt,
        project_ids=project_ids,
    )


def _record_prompt_start_outcome(error: WorkflowRunError | None, **log_extra: object) -> None:
    metrics.incr(
        "seer.workflow.prompt_start",
        tags={"outcome": error.code if error else "started"},
        sample_rate=1.0,
    )
    if error is None:
        logger.info("scheduled_automation.prompt.started", extra=log_extra)
    else:
        logger.warning(
            "scheduled_automation.prompt.failed",
            extra={**log_extra, "error_code": error.code, "error_message": error.message},
        )


# Seer requires identical input on retries. Resolve the report once before queuing the
# retryable start task, including the decision to fall back to the original workflow.
@instrumented_task(
    name="sentry.seer.workflows.scheduled.add_prompt_sections",
    namespace=seer_tasks,
    # Longer than four connection attempts at the one-shot's timeout. Killing this task would
    # leave the run waiting until it expires.
    processing_deadline_duration=180,
    silo_mode=SiloMode.CELL,
)
def add_prompt_sections(
    *,
    organization_id: int,
    run_id: int,
    execution_id: int,
    automation_id: int,
    service_account_id: int,
    request_id: str,
    title: str,
    prompt: str,
    saved_prompt: str,
    project_ids: list[int],
    **kwargs: Any,
) -> None:
    """Resolve the saved prompt's report separately from any per-run trigger details."""
    start_automation_prompt.delay(
        organization_id=organization_id,
        run_id=run_id,
        execution_id=execution_id,
        automation_id=automation_id,
        service_account_id=service_account_id,
        request_id=request_id,
        title=title,
        prompt=prompt,
        report_schema=get_report_schema(
            organization_id=organization_id,
            config_id=automation_id,
            saved_prompt=saved_prompt,
            service_account_id=service_account_id,
        ),
        project_ids=project_ids,
    )


@instrumented_task(
    name="sentry.seer.workflows.scheduled.start_automation_prompt",
    namespace=seer_tasks,
    processing_deadline_duration=60,
    retry=Retry(times=3, delay=2, on=(SeerApiError, RpcRemoteException, OperationalError)),
    silo_mode=SiloMode.CELL,
)
def start_automation_prompt(
    *,
    organization_id: int,
    run_id: int,
    execution_id: int,
    automation_id: int,
    service_account_id: int,
    request_id: str,
    title: str,
    prompt: str,
    project_ids: list[int],
    report_schema: dict[str, object] | None = None,
    **kwargs: Any,
) -> None:
    error: WorkflowRunError | None = None
    try:
        # TODO: Create the notebook with the run in create_run, as anomaly investigations do.
        # Until then a failed start leaves this notebook behind, empty.
        with transaction.atomic(using=router.db_for_write(Notebook)):
            notebook = create_automation_investigation(
                organization=Organization.objects.get_from_cache(id=organization_id),
                service_account_id=service_account_id,
                automation_id=automation_id,
                request_id=UUID(request_id),
                title=title,
                project_ids=project_ids,
            )
            # The finished workflow run finds the execution through this link.
            SeerWorkflowRunLifecycle(run_id=run_id, organization_id=organization_id).link_output(
                execution_id=execution_id, notebook_id=notebook.id
            )
        if not start_automation_prompt_workflow(
            notebook=notebook,
            prompt=prompt,
            request_id=UUID(request_id),
            report_schema=report_schema,
        ):
            error = WorkflowRunError(
                code="dispatch_failed", message="Seer rejected the automation prompt."
            )
    except (PermissionDenied, NotebookValidationError):
        error = WorkflowRunError(
            code="service_account_access_denied",
            message="The automation's service account lacks the scopes or project access "
            "to investigate.",
        )
    except (SeerApiError, RpcRemoteException, OperationalError) as e:
        task = current_task()
        if task is None or task.retries_remaining:
            raise
        sentry_sdk.capture_exception(e)
        error = WorkflowRunError(
            code="dispatch_failed", message="Could not reach Seer to start the automation prompt."
        )
    _record_prompt_start_outcome(
        error,
        organization_id=organization_id,
        run_id=run_id,
        execution_id=execution_id,
        request_id=request_id,
    )
    if error is None:
        return
    SeerWorkflowRunLifecycle(run_id=run_id, organization_id=organization_id).complete_execution(
        execution_id, error=error
    )


def _start_agentic_triage(
    run: SeerWorkflowRunLifecycle, execution: SeerWorkflowRunExecution, request_id: UUID
) -> None:
    """Ask Seer to start the workflow and link its notebook as the execution's output.

    The finished workflow run finds the execution through that link. The execution fails if
    the request is refused or the run has no notebook.
    """
    log_extra: dict[str, Any] = {
        "organization_id": run.organization_id,
        "run_id": run.run_id,
        "execution_id": execution.id,
        "request_id": str(request_id),
    }
    try:
        # The workflow runs as the automation's service account, which also owns the workflow run.
        config = run.get_run().workflow_config
        service_account = (
            resolve_service_account(config.service_account_id, run.organization_id)
            if config is not None and config.service_account_id is not None
            else None
        )
        if service_account is None:
            logger.warning("scheduled_automation.autofix.no_service_account", extra=log_extra)
            run.complete_execution(
                execution.id,
                error=WorkflowRunError(
                    code="service_account_unavailable",
                    message="The automation has no service account.",
                ),
            )
            return

        assert config is not None  # A config is needed to resolve the service account.
        principal, credential = service_account
        config_scope_projects = list(ScheduleDefinition().projects(config).order_by("id"))
        # Every scheduled automation's service account is expected to reach all the projects in
        # the automation's scope.
        access = from_service_account_auth(credential, run.organization_id)
        assert isinstance(access, ServiceAccountAccess)
        assert set(access.accessible_project_ids) >= {p.id for p in config_scope_projects}
        # TODO: The top issue by volume is a temporary input for the scheduled investigation proof
        # of concept. Future versions will delegate issue triage and discovery to Seer.
        issue = top_issue_by_volume(run.organization_id, config_scope_projects)
        if issue is None:
            logger.info("scheduled_automation.autofix.no_issue", extra=log_extra)
            run.complete_execution(
                execution.id,
                error=WorkflowRunError(
                    code="no_issue",
                    message="Cancelled - No unresolved issue had events in the last 6 hours.",
                ),
            )
            return

        # A cron run has no viewer context, and the request to Seer needs one to be signed.
        viewer_context = ViewerContext(
            organization_id=run.organization_id,
            actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=principal.service_account_id),
        )
        with viewer_context_scope(viewer_context):
            # TODO: make this request in an outbox handler after notebook/output commit, using a util rather than api client
            response = client.post(
                path=f"/organizations/{run.organization_id}/investigation-workflows/runs/",
                data={"workflow": "agentic_triage", "requestId": str(request_id), "input": issue},
                user=principal,
                auth=credential,
            )
        log_extra["workflow_run_id"] = response.data.get("id")
        notebook_id = response.data.get("notebookId")
        if notebook_id is None:
            logger.warning("scheduled_automation.autofix.no_notebook", extra=log_extra)
            run.complete_execution(
                execution.id,
                error=WorkflowRunError(
                    code="output_unavailable", message="Failed to link notebook output"
                ),
            )
            return
        run.link_output(execution_id=execution.id, notebook_id=int(notebook_id))
        logger.info(
            "scheduled_automation.autofix.started",
            extra={**log_extra, "notebook_id": notebook_id},
        )
    except Exception:
        logger.exception("scheduled_automation.autofix.failed", extra=log_extra)
        run.complete_execution(
            execution.id,
            error=WorkflowRunError(
                code="dispatch_failed", message="Could not start the investigation workflow."
            ),
        )


def top_issue_by_volume(organization_id: int, projects: list[Project]) -> dict[str, Any] | None:
    """The unresolved issue with the most events in the last 6 hours in `projects`."""
    if not projects:
        return None
    organization = Organization.objects.get_from_cache(id=organization_id)
    search_filters = parse_and_convert_issue_search_query(
        "is:unresolved", organization, projects, [], AnonymousUser()
    )
    now = timezone.now()
    groups = list(
        search.backend.query(
            projects=projects,
            date_from=now - timedelta(hours=6),
            date_to=now,
            search_filters=[f for f in search_filters if isinstance(f, SearchFilter)],
            sort_by="freq",
            limit=1,
            referrer=Referrer.SEER_SCHEDULED_AUTOMATION_TOP_ISSUE,
        )
    )
    if not groups:
        return None
    (group,) = groups
    return {
        "group_id": group.id,
        "short_id": group.qualified_short_id,
        "title": group.title,
        "culprit": group.culprit or None,
        "project_id": group.project_id,
    }


def trigger_key_for(scheduled_for: datetime) -> str:
    """Identifies a scheduled run, so the same run delivered twice is only created once."""
    return f"cron:{scheduled_for.astimezone(UTC):%Y-%m-%dT%H:%M}"


@register_trigger_type(ScheduledTriggerType.SEER_WORKFLOW)
class SeerWorkflowTriggerHandler(TriggerHandler):
    def dispatch(self, firings: Sequence[TriggerFiring]) -> None:
        for firing in firings:
            record_scheduled_automation_run.apply_async(
                kwargs={
                    "organization_id": firing.organization_id,
                    "config_id": firing.target_id,
                    "scheduled_for": firing.scheduled_for.isoformat(),
                },
                headers={"sentry-propagate-traces": False},
            )

    def find_missing(self, targets: Sequence[TriggerTarget]) -> Collection[TriggerTarget]:
        return missing_targets(SeerWorkflowConfig, targets)


@dataclass(frozen=True)
class ScheduledRunOutcome:
    outcome: Literal["accepted", "duplicate", "rejected", "ignored"]
    reason: str | None = None
    run: SeerWorkflowRun | None = None


@instrumented_task(
    name="sentry.seer.workflows.scheduled.record_scheduled_automation_run",
    namespace=seer_tasks,
    processing_deadline_duration=60,
    silo_mode=SiloMode.CELL,
)
def record_scheduled_automation_run(
    organization_id: int, config_id: int, scheduled_for: str, **kwargs: Any
) -> None:
    """Record the cron-sourced run of an automation config that Cadence says is due."""
    result = _run(organization_id, config_id, datetime.fromisoformat(scheduled_for))
    metrics.incr(
        "seer.workflow.scheduled_run",
        tags={"outcome": result.outcome, "reason": result.reason or "none"},
        sample_rate=1.0,
    )
    logger.info(
        "seer.workflow.scheduled_run",
        extra={
            "organization_id": organization_id,
            "config_id": config_id,
            "scheduled_for": scheduled_for,
            "outcome": result.outcome,
            "reason": result.reason,
            "run_id": result.run.id if result.run else None,
        },
    )


def _run(organization_id: int, config_id: int, scheduled_for: datetime) -> ScheduledRunOutcome:
    config = SeerWorkflowConfig.objects.get_or_none(id=config_id, organization_id=organization_id)
    if (
        config is None
        or config.strategy != ScheduleDefinition.strategy
        or schedule_for(config) is None
    ):
        # The config was deleted, disabled, or no longer runs on a schedule, but its
        # schedule wasn't cleared. Clear it now so it stops firing.
        clear_schedule(
            organization_id=organization_id,
            trigger_type=ScheduledTriggerType.SEER_WORKFLOW,
            target_id=config_id,
        )
        return ScheduledRunOutcome("ignored", reason="unscheduled")
    # Entitlement can come back, so keep the schedule and do nothing this time.
    if not features.has("organizations:seer-automations", config.organization):
        return ScheduledRunOutcome("ignored", reason="feature_disabled")
    # Scheduling and stale-registration cleanup stay active while execution is disabled.
    # Firings consumed during this stage are not replayed when execution is enabled later.
    if not features.has(SCHEDULED_EXECUTION_FEATURE, config.organization):
        return ScheduledRunOutcome("ignored", reason="execution_disabled")
    try:
        with lock_config(organization_id, config_id) as locked:
            return ScheduleDefinition().admit_firing(locked, scheduled_for)
    except SeerWorkflowConfig.DoesNotExist:
        return ScheduledRunOutcome("ignored", reason="unscheduled")
