from __future__ import annotations

import logging
from collections.abc import Callable
from collections.abc import Set as AbstractSet
from copy import deepcopy
from typing import Any, Literal

from django.db import router, transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from sentry.investigations.models import InvestigationOrchestrationRun
from sentry.investigations.services.actor_access import (
    resolve_investigation_service_account,
    user_can_investigate,
)
from sentry.investigations.services.breached_metrics import (
    BreachedMetricSource,
    resolve_breached_metric_sources,
    resolve_investigation_source,
)
from sentry.investigations.services.issue_links import record_investigation_started
from sentry.models.organization import Organization
from sentry.notebooks.models import (
    Notebook,
    NotebookBlockExecution,
    NotebookBlockExecutionStatus,
    NotebookSourceType,
    NotebookStatus,
)
from sentry.notebooks.services.notebooks import (
    NotebookConflictError,
    NotebookSourceNotFound,
    NotebookValidationError,
    _validate_project_ids,
    archive_notebook_row,
    create_notebook,
    default_notebook_title,
    get_or_create_source_notebook,
    update_notebook_row,
)
from sentry.users.services.user.service import user_service
from sentry.viewer_context import ActorId, ActorType

logger = logging.getLogger(__name__)

_CONTROL_KEY = "_sentryControl"


__all__ = [
    "agentic_breached_metric_source_key",
    "archive_investigation_with_orchestration",
    "breached_metric_orchestration_source",
    "create_agentic_breached_metric_investigation",
    "get_orchestration_projection",
    "report_revision",
    "start_investigation",
    "update_investigation_with_orchestration",
]


def report_revision(run: InvestigationOrchestrationRun) -> int:
    control = run.projection.get(_CONTROL_KEY)
    value = control.get("reportRevision", 0) if isinstance(control, dict) else 0
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


def _validate_creation_actor(
    *, organization: Organization, creator: ActorId, project_ids: list[int]
) -> None:
    if (
        creator.type not in (ActorType.USER, ActorType.SERVICE_ACCOUNT)
        or type(creator.id) is not int
        or creator.id <= 0
    ):
        raise NotebookValidationError(
            {"creator": "A user or service account with a positive integer ID is required."}
        )
    if creator.type == ActorType.USER:
        if not user_can_investigate(organization, user_service.get_user(user_id=creator.id)):
            raise PermissionDenied
        # Open membership grants authorized human members access to every active project.
        _validate_project_ids(organization.id, project_ids)
    else:
        resolve_investigation_service_account(
            organization=organization, account_id=creator.id, project_ids=project_ids
        )


def archive_investigation_with_orchestration(
    *, investigation: Notebook, expected_version: int, actor: ActorId
) -> Notebook:
    user_id = actor.id if actor.type == ActorType.USER else None
    service_account_id = actor.id if actor.type == ActorType.SERVICE_ACCOUNT else None
    database = router.db_for_write(InvestigationOrchestrationRun)
    with transaction.atomic(using=database):
        try:
            locked_investigation = Notebook.objects.select_for_update().get(id=investigation.id)
        except Notebook.DoesNotExist:
            raise NotebookSourceNotFound
        run = (
            InvestigationOrchestrationRun.objects.select_for_update()
            .filter(investigation=locked_investigation)
            .get_or_none()
        )
        if run is not None and user_id is None and service_account_id is None:
            raise PermissionDenied
        archive_version = expected_version
        if run is None:
            if locked_investigation.version != expected_version:
                raise NotebookConflictError("Investigation has changed.")
        else:
            if expected_version > locked_investigation.version:
                raise NotebookConflictError("Investigation has changed.")
            archive_version = locked_investigation.version
        if locked_investigation.status == NotebookStatus.ARCHIVED:
            return locked_investigation
        if run is not None:
            control = run.projection.setdefault(_CONTROL_KEY, {})
            assert isinstance(control, dict)
            control["notebookWriteFenceGeneration"] = run.generation
            run.date_updated = timezone.now()
            run.save(update_fields=["projection", "date_updated"])
            now = timezone.now()
            NotebookBlockExecution.objects.filter(
                block__notebook=locked_investigation,
                status__in=(
                    NotebookBlockExecutionStatus.PENDING,
                    NotebookBlockExecutionStatus.RUNNING,
                    NotebookBlockExecutionStatus.AWAITING_INPUT,
                    NotebookBlockExecutionStatus.STOPPING,
                ),
            ).update(
                status=NotebookBlockExecutionStatus.CANCELLED,
                error={
                    "code": "investigation_archived",
                    "message": "The investigation was archived.",
                },
                completed_at=now,
                date_updated=now,
            )
        return archive_notebook_row(
            notebook=locked_investigation,
            expected_version=archive_version,
        )


def update_investigation_with_orchestration(
    *,
    investigation: Notebook,
    expected_version: int,
    fields: dict[str, Any],
    project_ids: list[int] | None,
) -> Notebook:
    database = router.db_for_write(InvestigationOrchestrationRun)
    with transaction.atomic(using=database):
        try:
            locked_investigation = Notebook.objects.select_for_update().get(id=investigation.id)
        except Notebook.DoesNotExist:
            raise NotebookSourceNotFound
        run = (
            InvestigationOrchestrationRun.objects.select_for_update()
            .filter(investigation=locked_investigation)
            .get_or_none()
        )
        if (
            run is not None
            and locked_investigation.status == NotebookStatus.ACTIVE
            and set(fields) == {"title"}
            and project_ids is None
        ):
            control = run.projection.get(_CONTROL_KEY, {})
            assert isinstance(control, dict)
            if control.get("manualTitleOverride") is not True:
                expected_version = locked_investigation.version
        updated = update_notebook_row(
            notebook=locked_investigation,
            expected_version=expected_version,
            fields=fields,
            project_ids=project_ids,
        )
        if run is not None and "title" in fields:
            control = run.projection.setdefault(_CONTROL_KEY, {})
            assert isinstance(control, dict)
            control.update(
                {
                    "manualTitleOverride": True,
                    "titleBuffer": updated.title,
                    "titleStarted": True,
                }
            )
            run.date_updated = timezone.now()
            run.save(update_fields=["projection", "date_updated"])
        return updated


def _manual_orchestration_source(source: dict[str, Any]) -> dict[str, Any]:
    normalized: dict[str, Any] = {
        "type": "manual",
        "projectScope": {"type": "investigation"},
        "seed": deepcopy(source.get("seed", {})),
    }
    for key in ("prompt", "timeRange"):
        if key in source:
            normalized[key] = deepcopy(source[key])
    return normalized


def breached_metric_orchestration_source(source: dict[str, Any]) -> dict[str, Any]:
    """Build internal orchestration context from Sentry's canonical metric snapshot."""

    snapshot = source["snapshot"]
    monitor = snapshot["monitor"]
    project = snapshot["project"]
    window = snapshot["analysisWindow"]
    conditions = monitor["conditions"]
    threshold = next(
        (
            condition.get("comparison")
            for condition in conditions
            if isinstance(condition, dict)
            and isinstance(condition.get("comparison"), int | float)
            and not isinstance(condition.get("comparison"), bool)
        ),
        None,
    )
    project_id = int(project["id"])
    breach_start = window["breachStart"]
    baseline_start = window["baselineStart"]
    end = window["end"]
    return {
        "type": "breached_metric",
        "metricIssueId": snapshot["groupId"],
        "openPeriodId": snapshot["openPeriodId"],
        "detectorId": monitor["id"],
        "monitorId": monitor["id"],
        "monitorName": monitor["name"],
        "metricQuery": monitor["query"],
        "projectIds": [project_id],
        "monitor": deepcopy(monitor),
        "project": deepcopy(project),
        "analysisWindow": deepcopy(window),
        "environment": monitor["environment"],
        "threshold": threshold,
        "thresholdDirection": monitor["direction"],
        "openPeriod": {"start": breach_start, "end": end},
        "baselinePeriod": {"start": baseline_start, "end": breach_start},
        "seed": {
            "groupTitle": snapshot["groupTitle"],
            "sentrySource": deepcopy(source),
        },
    }


def rebuild_orchestration_source(investigation: Notebook) -> dict[str, Any] | None:
    """The source Seer gets when the run starts, built again from the monitor as it is now.
    None if Sentry can no longer read the monitor.
    """

    if investigation.source_type in (NotebookSourceType.MANUAL, NotebookSourceType.DETECTOR):
        return _manual_orchestration_source(investigation.source)
    source_ref = (
        int(investigation.source["ref"]["groupId"]),
        int(investigation.source["ref"]["openPeriodId"]),
    )
    # The access check ran when the investigation started, so allow the monitor's own project.
    project_id = int(investigation.source["snapshot"]["project"]["id"])
    resolved = resolve_breached_metric_sources(
        organization=investigation.organization,
        source_refs=[source_ref],
        accessible_project_ids={project_id},
    ).get(source_ref)
    if resolved is None:
        return None
    return breached_metric_orchestration_source(resolved.source)


def agentic_breached_metric_source_key(source: dict[str, Any]) -> str:
    ref = source["ref"]
    return f"metric_open_period:{ref['groupId']}:{ref['openPeriodId']}"


def get_or_create_metric_workflow_notebook(
    *,
    organization: Organization,
    creator: ActorId,
    title: str | None,
    resolved_source: BreachedMetricSource,
    project_ids: list[int],
    filters: dict[str, Any],
) -> tuple[Notebook, bool]:
    """Persist the canonical v2 notebook for an authorized actor and resolved breach."""
    source_key = f"v2:{agentic_breached_metric_source_key(resolved_source.source)}"
    return get_or_create_source_notebook(
        organization=organization,
        source_key=source_key,
        create=lambda revision: create_notebook(
            organization=organization,
            created_by_id=creator.id if creator.type == ActorType.USER else None,
            created_by_service_account_id=creator.id
            if creator.type == ActorType.SERVICE_ACCOUNT
            else None,
            title=title or default_notebook_title(NotebookSourceType.METRIC_OPEN_PERIOD),
            source_type=NotebookSourceType.METRIC_OPEN_PERIOD,
            source_key=source_key,
            source=resolved_source.source,
            source_revision=revision,
            project_ids=project_ids,
            filters=filters,
        ),
    )


def create_agentic_breached_metric_investigation(
    *,
    organization: Organization,
    creator: ActorId,
    title: str | None,
    resolved_source: BreachedMetricSource,
    project_ids: list[int],
    filters: dict[str, Any],
    workflow_launch: Literal["inline", "background"],
) -> tuple[Notebook, bool]:
    """The active investigation for the metric open period, or a new one. The bool is True
    when it was created. A new one is recorded on the metric issue's action log, attributed
    by the caller's action_context_scope.
    """
    _validate_creation_actor(organization=organization, creator=creator, project_ids=project_ids)
    if project_ids and resolved_source.project_id not in project_ids:
        raise NotebookValidationError({"projectIds": "The metric project must be selected."})
    from sentry.investigations.services.workflow_runtime import claim_workflow_launch

    notebook, created = get_or_create_metric_workflow_notebook(
        organization=organization,
        creator=creator,
        title=title,
        resolved_source=resolved_source,
        project_ids=project_ids,
        filters=filters,
    )
    if created:
        record_investigation_started(
            investigation=notebook,
            group_id=int(resolved_source.source["ref"]["groupId"]),
            project_id=resolved_source.project_id,
        )
    if workflow_launch == "background":
        with transaction.atomic(using=router.db_for_write(Notebook)):
            notebook = Notebook.objects.select_for_update().get(pk=notebook.pk)
            claim_workflow_launch(notebook, background=True)
    return notebook, created


def _require_accessible_projects(
    project_ids: list[int], accessible_project_ids: AbstractSet[int]
) -> None:
    if not set(project_ids).issubset(accessible_project_ids):
        raise NotebookValidationError({"detail": "One or more projects are inaccessible."})


def start_investigation(
    *,
    organization: Organization,
    creator: Callable[[], ActorId],
    title: str | None,
    source: dict[str, Any],
    project_ids: list[int],
    accessible_project_ids: AbstractSet[int],
    filters: dict[str, Any],
) -> tuple[Notebook, bool]:
    """Start the engine for a validated source. The bool is False when an active metric
    investigation is reused.
    """
    # creator is resolved last so a bad source or project gets its 400/404 before a 403.
    if source["type"] == "metric_open_period":
        resolved_source = resolve_investigation_source(
            organization=organization,
            source=source,
            accessible_project_ids=accessible_project_ids,
        )
        requested_project_ids = sorted(set(project_ids) | {resolved_source.project_id})
        _require_accessible_projects(requested_project_ids, accessible_project_ids)
        actor = creator()
        # Open-membership users can investigate across projects. Keep the monitor in the
        # workflow input, but leave an unspecified notebook scope open for related evidence.
        if not project_ids and actor.type == ActorType.USER:
            requested_project_ids = []
        return create_agentic_breached_metric_investigation(
            organization=organization,
            creator=actor,
            title=title,
            resolved_source=resolved_source,
            project_ids=requested_project_ids,
            filters=filters,
            workflow_launch="inline",
        )
    _require_accessible_projects(project_ids, accessible_project_ids)
    actor = creator()
    prompt = source.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        raise NotebookValidationError({"source": {"prompt": "Provide an investigation question."}})
    _validate_creation_actor(organization=organization, creator=actor, project_ids=project_ids)
    notebook = create_notebook(
        organization=organization,
        created_by_id=actor.id if actor.type == ActorType.USER else None,
        created_by_service_account_id=actor.id if actor.type == ActorType.SERVICE_ACCOUNT else None,
        title=title or default_notebook_title(NotebookSourceType.MANUAL),
        source_type=NotebookSourceType.MANUAL,
        source_key=None,
        source=source,
        source_revision=None,
        filters=filters,
        project_ids=project_ids,
    )
    return notebook, True


def _serialize_orchestration_run(run: InvestigationOrchestrationRun) -> dict[str, Any]:
    """Overlay projection JSON with the run's authoritative scalar fields."""

    projection = deepcopy(run.projection)
    projection.pop(_CONTROL_KEY, None)
    projection.update(
        {
            "runId": (
                str(run.seer_run.seer_run_state_id)
                if run.seer_run is not None and run.seer_run.seer_run_state_id is not None
                else None
            ),
            "investigationId": str(run.investigation_id),
            "workflowVersion": run.workflow_version,
            "generation": run.generation,
            "phase": run.phase,
            "status": run.status,
            "notebookRevision": run.notebook_revision,
            "heartbeatAt": run.heartbeat_at,
            "updatedAt": run.date_updated,
            # This must be fresh on every read, even when the stored projection has not changed.
            "serverTime": timezone.now(),
        }
    )
    report = projection["report"]
    assert isinstance(report, dict)
    report["notebookRevision"] = run.notebook_revision
    return projection


def get_orchestration_projection(investigation: Notebook) -> dict[str, Any]:
    try:
        run = InvestigationOrchestrationRun.objects.select_related("seer_run").get(
            investigation=investigation
        )
    except InvestigationOrchestrationRun.DoesNotExist:
        raise NotebookSourceNotFound
    return _serialize_orchestration_run(run)
