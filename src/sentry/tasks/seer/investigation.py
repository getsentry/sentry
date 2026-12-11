from __future__ import annotations

import logging
from contextlib import AbstractContextManager, nullcontext
from datetime import timedelta
from typing import Any, Literal

import meteorjson as orjson
from django.db import OperationalError, router, transaction
from django.db.models import Count, Min
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from taskbroker_client.retry import Retry
from taskbroker_client.state import current_task
from urllib3.exceptions import HTTPError

from sentry import features
from sentry.hybridcloud.rpc.service import RpcRemoteException
from sentry.investigations.models import (
    InvestigationOrchestrationCommand,
    InvestigationOrchestrationCommandStatus,
    InvestigationOrchestrationPhase,
    InvestigationOrchestrationRerun,
    InvestigationOrchestrationRun,
    InvestigationOrchestrationStatus,
    WorkflowNodeRun,
    WorkflowRun,
)
from sentry.investigations.seer_client import (
    CommandRejectionCode,
    SeerCommandRejected,
    create_investigation_orchestration_run,
    dispatch_investigation_orchestration_command,
    get_investigation_orchestration_run,
)
from sentry.investigations.services.action_kinds.connect_telemetry import (
    TELEMETRY_FEATURE,
    ConnectTelemetryAppliedDetails,
    TelemetryProvider,
    open_connect_requests,
    telemetry_available,
)
from sentry.investigations.services.actor_access import (
    actor_can_investigate,
    resolve_investigation_service_account,
)
from sentry.investigations.services.issue_links import link_investigation_issues
from sentry.investigations.services.orchestration import (
    FOLLOW_UP_COMMAND_TYPES,
    INTERNAL_COMMAND_TYPES,
    breached_metric_orchestration_source,
    clear_command_dispatch_error,
    requeue_commands_behind,
    schedule_orchestration_commands,
)
from sentry.investigations.services.orchestration_events import (
    InvestigationOrchestrationEventConflict,
    reconcile_orchestration_projection,
    synchronize_orchestration_projection,
)
from sentry.investigations.services.workflow_client import start_workflow_run
from sentry.investigations.services.workflow_runtime import (
    claim_due_nodes,
    fail_metric_workflow_launch,
)
from sentry.models.organization import Organization
from sentry.notebooks.models import Notebook
from sentry.notebooks.services.action_requests import complete_action_requests
from sentry.notebooks.services.notebooks import NotebookValidationError
from sentry.seer.entrypoints.operator import process_investigation_updates
from sentry.seer.models import SeerApiError
from sentry.seer.signed_seer_api import (
    SeerViewerContext,
    make_signed_seer_api_request,
    seer_autofix_default_connection_pool,
)
from sentry.seer_workflow_outputs.tasks import finish_investigation_executions
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import seer_tasks
from sentry.types.cell import get_local_cell
from sentry.utils import metrics
from sentry.utils.cache import cache
from sentry.viewer_context import (
    Actor,
    ActorType,
    ViewerContext,
    get_viewer_context,
    viewer_context_scope,
)

logger = logging.getLogger(__name__)

ORCHESTRATION_DISPATCH_RETRIES = 3
CREATE_DISPATCH_ERROR_MESSAGE = "Unable to start this investigation. Try again."
COMMAND_DISPATCH_ERROR_MESSAGE = "Unable to deliver this investigation command. Try again."
ACTOR_ACCESS_DENIED_MESSAGE = (
    "The investigation's user or service account no longer has access. "
    "Check permissions and try again."
)
COMMAND_VERSION_CONFLICT_MESSAGE = (
    "The investigation changed before this update could be applied. "
    "Progress was refreshed; try again."
)
INTERNAL_COMMAND_REJECTED_MESSAGE = "Seer turned down this update."
AUTO_CONNECT_MAX_AGE = timedelta(days=1)
RECOVERY_ORGS_PER_TICK = 32


def _is_last_dispatch_attempt() -> bool:
    task_state = current_task()
    return task_state is not None and not task_state.retries_remaining


def _lock_orchestration_run(run_id: int) -> InvestigationOrchestrationRun | None:
    investigation = (
        Notebook.objects.select_for_update(of=("self",))
        .filter(orchestration_run__id=run_id)
        .first()  # noqa: S035
    )
    if investigation is None:
        return None
    return (
        InvestigationOrchestrationRun.objects.select_for_update(of=("self",))
        .filter(id=run_id)
        .get_or_none()
    )


def _mark_create_dispatch_failed(
    run_id: int, *, reason: Literal["actor_access_denied"] | None = None
) -> None:
    database = router.db_for_write(InvestigationOrchestrationRun)
    with transaction.atomic(using=database):
        run = _lock_orchestration_run(run_id)
        if run is None or run.seer_run_id:
            return
        detail = {
            "code": "seer_dispatch_failed",
            "message": (
                ACTOR_ACCESS_DENIED_MESSAGE
                if reason == "actor_access_denied"
                else CREATE_DISPATCH_ERROR_MESSAGE
            ),
            "retryable": True,
        }
        if reason is not None:
            detail["dispatchReason"] = reason
        run.phase = InvestigationOrchestrationPhase.FAILED
        run.status = InvestigationOrchestrationStatus.FAILED
        run.error = detail
        run.projection.update({"phase": run.phase, "status": run.status})
        errors = run.projection.setdefault("errors", [])
        if isinstance(errors, list):
            errors.append(detail)
        run.save(update_fields=["phase", "status", "error", "projection", "date_updated"])
        investigation_id = run.investigation_id
        transaction.on_commit(
            lambda: process_investigation_updates.delay(investigation_id=investigation_id),
            using=database,
        )
        transaction.on_commit(
            lambda: finish_investigation_executions.delay(investigation_id=investigation_id),
            using=database,
        )


def _fail_commands_after(
    run: InvestigationOrchestrationRun,
    command: InvestigationOrchestrationCommand,
    error: dict[str, str],
) -> bool:
    """Fail the commands queued behind a failed one, and say whether a user command was among
    them. Internal commands still go out.
    """

    later = InvestigationOrchestrationCommand.objects.filter(
        orchestration_run=run, id__gt=command.id
    )
    blocked = later.filter(
        status__in=(
            InvestigationOrchestrationCommandStatus.ACCEPTED,
            InvestigationOrchestrationCommandStatus.DISPATCHED,
        )
    ).exclude(type__in=INTERNAL_COMMAND_TYPES)
    blocked_user_command = blocked.exclude(type__in=FOLLOW_UP_COMMAND_TYPES).exists()
    blocked.update(
        status=InvestigationOrchestrationCommandStatus.FAILED,
        error=error,
        date_updated=timezone.now(),
    )
    return blocked_user_command


def _mark_command_dispatch_failed(
    command_id: int, *, reason: Literal["actor_access_denied"] | None = None
) -> None:
    database = router.db_for_write(InvestigationOrchestrationCommand)
    with transaction.atomic(using=database):
        command_snapshot = InvestigationOrchestrationCommand.objects.get_or_none(id=command_id)
        if command_snapshot is None:
            return
        run = _lock_orchestration_run(command_snapshot.orchestration_run_id)
        if run is None:
            return
        # The dispatch task stops after this, so send whatever's still queued.
        schedule_orchestration_commands(run.id)
        command = (
            InvestigationOrchestrationCommand.objects.select_for_update()
            .filter(id=command_id)
            .get_or_none()
        )
        # A rerun_updated event means Seer has it, whatever happened to the response.
        if (
            command is None
            or command.status == InvestigationOrchestrationCommandStatus.ACKNOWLEDGED
            or command.rerun is not None
        ):
            return
        detail = {
            "code": "seer_command_dispatch_failed",
            "message": (
                ACTOR_ACCESS_DENIED_MESSAGE
                if reason == "actor_access_denied"
                else COMMAND_DISPATCH_ERROR_MESSAGE
            ),
            "requestId": str(command.request_id),
            "commandType": command.type,
            "retryable": True,
        }
        if reason is not None:
            detail["dispatchReason"] = reason
        command.status = InvestigationOrchestrationCommandStatus.FAILED
        command.error = detail
        command.save(update_fields=["status", "error", "date_updated"])
        if command.type in INTERNAL_COMMAND_TYPES:
            # Losing it isn't a run error, and no other command waits on it.
            return
        blocked_user_command = _fail_commands_after(
            run,
            command,
            {
                "code": "earlier_command_failed",
                "message": "An earlier workflow command could not be delivered.",
            },
        )
        # A follow-up's request shows how it went, unless user commands failed behind it.
        if command.type in FOLLOW_UP_COMMAND_TYPES and not blocked_user_command:
            return
        errors = run.projection.setdefault("errors", [])
        if isinstance(errors, list):
            errors.append(detail)
        run.error = detail
        run.save(update_fields=["error", "projection", "date_updated"])


def _mark_command_version_conflicted(command_id: int, reason: CommandRejectionCode) -> None:
    database = router.db_for_write(InvestigationOrchestrationCommand)
    with transaction.atomic(using=database):
        command_snapshot = InvestigationOrchestrationCommand.objects.get_or_none(id=command_id)
        if command_snapshot is None:
            return
        run = _lock_orchestration_run(command_snapshot.orchestration_run_id)
        if run is None:
            return
        # The dispatch task stops after this, so send whatever's still queued.
        schedule_orchestration_commands(run.id)
        command = (
            InvestigationOrchestrationCommand.objects.select_for_update()
            .filter(id=command_id)
            .get_or_none()
        )
        if (
            command is None
            or command.status == InvestigationOrchestrationCommandStatus.ACKNOWLEDGED
            or command.rerun is not None
        ):
            return
        detail = {
            "code": "seer_command_dispatch_failed",
            "message": COMMAND_VERSION_CONFLICT_MESSAGE,
            "requestId": str(command.request_id),
            "commandType": command.type,
            "reason": reason,
            "retryable": False,
        }
        command.status = InvestigationOrchestrationCommandStatus.FAILED
        command.error = detail
        command.save(update_fields=["status", "error", "date_updated"])
        blocked_user_command = _fail_commands_after(
            run,
            command,
            {
                "code": "earlier_command_conflicted",
                "message": "An earlier workflow update conflicted with Seer's current state.",
            },
        )
        # A follow-up's request shows how it went, unless user commands failed behind it.
        if command.type in FOLLOW_UP_COMMAND_TYPES and not blocked_user_command:
            return
        errors = run.projection.setdefault("errors", [])
        if isinstance(errors, list):
            run.projection["errors"] = [detail, *errors]
        if run.error is None:
            run.error = detail
        run.save(update_fields=["error", "projection", "date_updated"])


def _mark_internal_command_rejected(command_id: int, code: CommandRejectionCode | None) -> None:
    """Fail an internal command Seer turned down. It isn't a run error, and no other command
    waits on it.
    """

    database = router.db_for_write(InvestigationOrchestrationCommand)
    with transaction.atomic(using=database):
        command_snapshot = InvestigationOrchestrationCommand.objects.get_or_none(id=command_id)
        if command_snapshot is None:
            return
        run = _lock_orchestration_run(command_snapshot.orchestration_run_id)
        if run is None:
            return
        # The dispatch task stops after this, so send whatever's still queued.
        schedule_orchestration_commands(run.id)
        command = (
            InvestigationOrchestrationCommand.objects.select_for_update()
            .filter(id=command_id)
            .get_or_none()
        )
        if (
            command is None
            or command.status == InvestigationOrchestrationCommandStatus.ACKNOWLEDGED
        ):
            return
        command.status = InvestigationOrchestrationCommandStatus.FAILED
        command.error = {
            "code": "seer_command_rejected",
            "message": INTERNAL_COMMAND_REJECTED_MESSAGE,
            "requestId": str(command.request_id),
            "commandType": command.type,
            "reason": code,
            "retryable": False,
        }
        command.save(update_fields=["status", "error", "date_updated"])


def _dispatch_viewer_scope(
    investigation: Notebook, *, command: InvestigationOrchestrationCommand | None = None
) -> AbstractContextManager[None]:
    try:
        actor = command.requested_by_actor if command is not None else investigation.creator_actor
    except ValueError as error:
        raise PermissionDenied from error
    # Missing creators keep the caller's context, as do users unless a service account triggered it.
    # Actorless commands are already interpreted as system by requested_by_actor.
    viewer = get_viewer_context()
    if actor is None or (
        actor.type == ActorType.USER
        and (viewer is None or viewer.actor.type != ActorType.SERVICE_ACCOUNT)
    ):
        return nullcontext()
    if actor.type == ActorType.SERVICE_ACCOUNT:
        try:
            context = resolve_investigation_service_account(
                organization=investigation.organization,
                account_id=actor.id,
                project_ids=investigation.projects.values_list("id", flat=True),
            )
        except NotebookValidationError as error:
            raise PermissionDenied from error
    else:
        context = ViewerContext(
            organization_id=investigation.organization_id,
            actor=Actor(type=actor.type, actor_id=actor.id),
        )
    return viewer_context_scope(context)


def _reconcile_command_version_conflict(
    run: InvestigationOrchestrationRun,
    command: InvestigationOrchestrationCommand,
    viewer_context: SeerViewerContext,
    reason: CommandRejectionCode,
) -> None:
    run.refresh_from_db()
    if run.seer_run_id is None:
        raise SeerApiError("Investigation orchestration run is missing", 502)
    response = get_investigation_orchestration_run(
        run,
        viewer_context=viewer_context,
    )
    response_run_id = response["runId"]
    projection = response["projection"]
    try:
        with transaction.atomic(using=router.db_for_write(InvestigationOrchestrationRun)):
            reconcile_orchestration_projection(
                orchestration_run_id=run.id,
                seer_run_id=response_run_id,
                projection=projection,
                expected_last_event_sequence=run.last_event_sequence,
                expected_workflow_version=run.workflow_version,
            )
            _mark_command_version_conflicted(command.id, reason)
    except InvestigationOrchestrationEventConflict as error:
        raise SeerApiError("Investigation changed while reconciling", 502) from error


def _mark_command_dispatch_acknowledged(
    orchestration_run_id: int,
    command_id: int,
    rerun: InvestigationOrchestrationRerun | None,
) -> None:
    database = router.db_for_write(InvestigationOrchestrationCommand)
    with transaction.atomic(using=database):
        run = _lock_orchestration_run(orchestration_run_id)
        if run is None:
            return
        command = InvestigationOrchestrationCommand.objects.select_for_update().get(id=command_id)
        recovered_dispatch_failure = (
            command.status == InvestigationOrchestrationCommandStatus.FAILED
            and isinstance(command.error, dict)
            and command.error.get("code") == "seer_command_dispatch_failed"
            and command.error.get("retryable") is True
        )
        # Seer's rerun_updated event can arrive before its response, and it's newer.
        if command.rerun is None:
            command.rerun = rerun
        if command.rerun != InvestigationOrchestrationRerun.SKIPPED:
            command.status = InvestigationOrchestrationCommandStatus.ACKNOWLEDGED
            command.error = None
        command.save(update_fields=["status", "error", "rerun", "date_updated"])
        if recovered_dispatch_failure:
            requeue_commands_behind(run, command)
        clear_command_dispatch_error(run, request_id=command.request_id)
        run.save(update_fields=["error", "projection", "date_updated"])


@instrumented_task(
    name="sentry.tasks.seer.investigation.dispatch_metric_workflow",
    namespace=seer_tasks,
    wait_for_delivery=True,
    retry=Retry(
        times=ORCHESTRATION_DISPATCH_RETRIES,
        delay=2,
        on=(SeerApiError, RpcRemoteException, OperationalError),
    ),
)
def dispatch_metric_workflow(notebook_id: int, attempt_id: str) -> None:
    notebook = (
        Notebook.objects.select_related("organization")
        .filter(
            pk=notebook_id,
            status="active",
            workflow_launch__attempt=attempt_id,
            workflow_launch__status="starting",
        )
        .get_or_none()
    )
    if notebook is None or not (attempt := notebook.workflow_launch):
        return
    actor = notebook.creator_actor
    try:
        if actor is None or not actor_can_investigate(
            organization=notebook.organization,
            actor=actor,
            project_ids=notebook.projects.values_list("id", flat=True),
        ):
            raise PermissionDenied
        with viewer_context_scope(
            ViewerContext(
                organization_id=notebook.organization_id,
                actor=Actor(type=actor.type, actor_id=actor.id),
            )
        ):
            response = start_workflow_run(
                {
                    "workflow": "breached_metrics",
                    "requestId": attempt["requestId"],
                    "input": {
                        **breached_metric_orchestration_source(notebook.source),
                        "notebookId": str(notebook.id),
                    },
                },
            )
        if not Notebook.objects.filter(pk=notebook_id, workflow_launch=attempt).exists():
            return  # Seer committed its binding, or a newer attempt took over.
        if (
            response.status_code < 400
            or response.status_code >= 500
            or response.status_code in (408, 429)
        ):
            raise SeerApiError("Waiting for Seer to confirm the start.", response.status_code)
        detail = response.data.get("detail") if isinstance(response.data, dict) else None
        error = str(detail or "Seer rejected the investigation.")[:1000]
    except PermissionDenied:
        error = ACTOR_ACCESS_DENIED_MESSAGE
    except (SeerApiError, RpcRemoteException, OperationalError):
        if not _is_last_dispatch_attempt():
            raise
        error = CREATE_DISPATCH_ERROR_MESSAGE
    fail_metric_workflow_launch(notebook_id, attempt, error)


@instrumented_task(
    name="sentry.tasks.seer.investigation.dispatch_investigation_orchestration_create",
    namespace=seer_tasks,
    retry=Retry(
        times=ORCHESTRATION_DISPATCH_RETRIES,
        delay=2,
        on=(SeerApiError, HTTPError),
    ),
)
def dispatch_investigation_orchestration_create(orchestration_run_id: int) -> None:
    run = (
        InvestigationOrchestrationRun.objects.select_related("investigation__organization")
        .filter(id=orchestration_run_id)
        .get_or_none()
    )
    if run is None:
        return
    if run.seer_run_id:
        dispatch_investigation_orchestration_commands.delay(run.id)
        return
    viewer_context = SeerViewerContext(organization_id=run.investigation.organization_id)
    if run.investigation.created_by_id is not None:
        viewer_context["user_id"] = run.investigation.created_by_id
    try:
        with _dispatch_viewer_scope(run.investigation):
            response = create_investigation_orchestration_run(run, viewer_context=viewer_context)
        seer_run_id = response["runId"]
        projection = response["projection"]
        synchronize_orchestration_projection(
            orchestration_run_id=run.id,
            seer_run_id=seer_run_id,
            projection=projection,
        )
    except PermissionDenied:
        _mark_create_dispatch_failed(run.id, reason="actor_access_denied")
        return
    except (SeerApiError, HTTPError):
        if _is_last_dispatch_attempt():
            logger.exception("investigations.orchestration.create_dispatch_failed")
            _mark_create_dispatch_failed(run.id)
            return
        raise
    except serializers.ValidationError:
        logger.exception("investigations.orchestration.create_response_invalid")
        _mark_create_dispatch_failed(run.id)
        return
    dispatch_investigation_orchestration_commands.delay(run.id)


@instrumented_task(
    name="sentry.tasks.seer.investigation.dispatch_investigation_orchestration_commands",
    namespace=seer_tasks,
    retry=Retry(
        times=ORCHESTRATION_DISPATCH_RETRIES,
        delay=2,
        on=(SeerApiError, HTTPError),
    ),
)
def dispatch_investigation_orchestration_commands(orchestration_run_id: int) -> None:
    run = (
        InvestigationOrchestrationRun.objects.select_related("investigation__organization")
        .filter(id=orchestration_run_id)
        .get_or_none()
    )
    if run is None:
        return
    if run.seer_run_id is None:
        dispatch_investigation_orchestration_create.delay(run.id)
        return

    while True:
        command = (
            InvestigationOrchestrationCommand.objects.select_related(
                "orchestration_run__investigation__organization"
            )
            .filter(
                orchestration_run=run,
                status__in=(
                    InvestigationOrchestrationCommandStatus.ACCEPTED,
                    InvestigationOrchestrationCommandStatus.DISPATCHED,
                ),
            )
            .order_by("id")
            .first()
        )
        if command is None:
            return
        if command.status == InvestigationOrchestrationCommandStatus.ACCEPTED:
            InvestigationOrchestrationCommand.objects.filter(
                id=command.id,
                status=InvestigationOrchestrationCommandStatus.ACCEPTED,
            ).update(
                status=InvestigationOrchestrationCommandStatus.DISPATCHED,
                date_updated=timezone.now(),
            )
            command.status = InvestigationOrchestrationCommandStatus.DISPATCHED

        viewer_context = SeerViewerContext(organization_id=run.investigation.organization_id)
        if command.actor_id is not None:
            viewer_context["user_id"] = command.actor_id
        try:
            with _dispatch_viewer_scope(run.investigation, command=command):
                response = dispatch_investigation_orchestration_command(
                    command,
                    viewer_context=viewer_context,
                )
            response_run_id = response["runId"]
            projection = response["projection"]
            if response.get("requestId") != str(command.request_id):
                raise SeerApiError("Seer acknowledged a different command", 502)
            synchronize_orchestration_projection(
                orchestration_run_id=run.id,
                seer_run_id=response_run_id,
                projection=projection,
            )
        except PermissionDenied:
            _mark_command_dispatch_failed(command.id, reason="actor_access_denied")
            return
        except SeerApiError as error:
            if error.status == 409 and command.type in INTERNAL_COMMAND_TYPES:
                code = error.code if isinstance(error, SeerCommandRejected) else None
                logger.warning(
                    "investigations.orchestration.internal_command_rejected",
                    extra={
                        "orchestration_run_id": run.id,
                        "seer_run_id": run.seer_run_id,
                        "command_id": command.id,
                        "command_type": command.type,
                        "code": code,
                    },
                )
                _mark_internal_command_rejected(command.id, code)
                return
            if error.status == 409:
                reason: CommandRejectionCode = (
                    error.code
                    if isinstance(error, SeerCommandRejected)
                    else "workflow_version_conflict"
                )
                logger.warning(
                    "investigations.orchestration.command_version_conflict",
                    extra={
                        "orchestration_run_id": run.id,
                        "seer_run_id": run.seer_run_id,
                        "command_id": command.id,
                        "expected_workflow_version": command.expected_workflow_version,
                        "reason": reason,
                    },
                )
                try:
                    with _dispatch_viewer_scope(run.investigation, command=command):
                        _reconcile_command_version_conflict(run, command, viewer_context, reason)
                except PermissionDenied:
                    _mark_command_dispatch_failed(command.id, reason="actor_access_denied")
                except (SeerApiError, HTTPError):
                    if _is_last_dispatch_attempt():
                        logger.exception(
                            "investigations.orchestration.command_conflict_reconciliation_failed"
                        )
                        _mark_command_dispatch_failed(command.id)
                        return
                    raise
                except serializers.ValidationError:
                    logger.exception(
                        "investigations.orchestration.command_conflict_response_invalid"
                    )
                    _mark_command_dispatch_failed(command.id)
                return
            if _is_last_dispatch_attempt():
                logger.exception("investigations.orchestration.command_dispatch_failed")
                _mark_command_dispatch_failed(command.id)
                return
            raise
        except HTTPError:
            if _is_last_dispatch_attempt():
                logger.exception("investigations.orchestration.command_dispatch_failed")
                _mark_command_dispatch_failed(command.id)
                return
            raise
        except serializers.ValidationError:
            logger.exception("investigations.orchestration.command_response_invalid")
            _mark_command_dispatch_failed(command.id)
            return

        _mark_command_dispatch_acknowledged(run.id, command.id, response["rerun"])


@instrumented_task(
    name="sentry.tasks.seer.investigation.publish_investigation_issue_links",
    namespace=seer_tasks,
    # Publishing is idempotent per investigation and issue, so a retry can't duplicate.
    retry=Retry(times=3, on=(RpcRemoteException, OperationalError), delay=60),
)
def publish_investigation_issue_links(
    investigation_id: int, linked_issues: list[dict[str, Any]]
) -> None:
    link_investigation_issues(investigation_id=investigation_id, linked_issues=linked_issues)


class TelemetryNotConnectedYet(Exception):
    pass


@instrumented_task(
    name="sentry.tasks.seer.investigation.mark_investigation_telemetry_connected",
    namespace=seer_tasks,
    retry=Retry(times=2, delay=60, on=(TelemetryNotConnectedYet,)),
)
def mark_investigation_telemetry_connected(
    organization_id: int,
    provider: TelemetryProvider,
    user_id: int | None = None,
    retry: bool = True,
    action_request_id: int | None = None,
) -> None:
    """Apply open connect requests when the organization connects a provider.

    Install hooks retry, because a hook can run before the integration's settings are saved.
    """

    connect_requests = open_connect_requests(organization_id, provider).filter(
        date_added__gte=timezone.now() - AUTO_CONNECT_MAX_AGE
    )
    if action_request_id is not None:
        connect_requests = connect_requests.filter(id=action_request_id)
    if not connect_requests.exists():
        return
    organization = Organization.objects.get_or_none(id=organization_id)
    if organization is None or not features.has(TELEMETRY_FEATURE, organization):
        return
    if not telemetry_available(organization, provider):
        if retry and not _is_last_dispatch_attempt():
            raise TelemetryNotConnectedYet
        return
    complete_action_requests(
        connect_requests,
        applied_by=user_id,
        details=ConnectTelemetryAppliedDetails(provider=provider),
    )


@instrumented_task(
    name="sentry.tasks.seer.investigation.recover_workflow_nodes",
    namespace=seer_tasks,
    processing_deadline_duration=60,
)
def recover_workflow_nodes() -> None:
    """Give each organization with overdue nodes a turn, even if earlier jobs are still queued."""
    now = timezone.now()
    due = WorkflowNodeRun.objects.filter(next_check_at__lte=now)
    oldest = due.order_by("next_check_at").values_list("next_check_at", flat=True).first()
    metrics.gauge(
        "seer.workflow.recovery.oldest_due_seconds",
        (now - oldest).total_seconds() if oldest else 0,
        unit="second",
    )
    if oldest is None:
        return

    cursor_key = f"workflow:recovery:org-cursor:{get_local_cell().name}"
    cursor = cache.get(cursor_key, 0)
    organizations = (
        due.values("run__organization_id")
        .annotate(backlog=Count("id"), oldest=Min("next_check_at"))
        .order_by("run__organization_id")
    )
    page = list(organizations.filter(run__organization_id__gt=cursor)[:RECOVERY_ORGS_PER_TICK])
    if cursor and len(page) < RECOVERY_ORGS_PER_TICK:
        page.extend(
            organizations.filter(run__organization_id__lte=cursor)[
                : RECOVERY_ORGS_PER_TICK - len(page)
            ]
        )
    if page:
        cache.set(cursor_key, page[-1]["run__organization_id"], timeout=86400)

    for row in page:
        org = row["run__organization_id"]
        age = (now - row["oldest"]).total_seconds()
        metrics.distribution("seer.workflow.recovery.organization_due_nodes", row["backlog"])
        metrics.distribution(
            "seer.workflow.recovery.organization_oldest_due_seconds", age, unit="second"
        )
        logger.info(
            "workflow.node_recovery_backlog",
            extra={"organization_id": org, "due_nodes": row["backlog"], "oldest_due_seconds": age},
        )
        try:
            recover_workflow_nodes_for_organization.delay(organization_id=org)
        except Exception:
            logger.exception(
                "workflow.node_recovery_enqueue_failed", extra={"organization_id": org}
            )


@instrumented_task(
    name="sentry.tasks.seer.investigation.recover_workflow_nodes_for_organization",
    namespace=seer_tasks,
    processing_deadline_duration=30,
    expires=timedelta(minutes=5),
)
def recover_workflow_nodes_for_organization(organization_id: int) -> None:
    claim = claim_due_nodes(organization_id)
    if not claim.node_ids:
        return

    with viewer_context_scope(
        ViewerContext(actor=Actor(type=ActorType.SYSTEM), organization_id=organization_id)
    ):
        try:
            response = make_signed_seer_api_request(
                seer_autofix_default_connection_pool,
                "/v1/automation/investigation-workflows/recover",
                body=orjson.dumps({"nodes": claim.node_ids}),
                timeout=5,
                retries=False,
            )
        except HTTPError:
            logger.exception(
                "workflow.node_recovery_unavailable", extra={"organization_id": organization_id}
            )
            return
    if response.status == 200:
        try:
            receipt = orjson.loads(response.data)
        except orjson.JSONDecodeError:
            receipt = None
        if isinstance(receipt, dict) and receipt.get("accepted") == len(claim.node_ids):
            claim.acknowledge()
            return
    logger.error(
        "workflow.node_recovery_rejected",
        extra={"organization_id": organization_id, "status": response.status},
    )


@instrumented_task(
    name="sentry.tasks.seer.investigation.expire_workflow_runs",
    namespace=seer_tasks,
    processing_deadline_duration=60,
)
def expire_workflow_runs() -> None:
    """Expire run inputs and cascading node state 91 days after the run was created."""
    cutoff = timezone.now() - timedelta(days=91)
    with transaction.atomic(using=router.db_for_write(WorkflowRun)):
        ids = list(
            WorkflowRun.objects.select_for_update(skip_locked=True)
            .filter(date_added__lt=cutoff)
            .order_by("date_added", "id")
            .values_list("id", flat=True)[:1000]
        )
        WorkflowRun.objects.filter(pk__in=ids).delete()
