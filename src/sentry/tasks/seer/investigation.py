from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

import meteorjson as orjson
from django.db import OperationalError, router, transaction
from django.db.models import Count, Min
from django.utils import timezone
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
    InvestigationOrchestrationRun,
    InvestigationOrchestrationStatus,
    WorkflowNodeRun,
    WorkflowRun,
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
)
from sentry.investigations.services.issue_links import link_investigation_issues
from sentry.investigations.services.orchestration import (
    breached_metric_orchestration_source,
)
from sentry.investigations.services.workflow_client import start_workflow_run
from sentry.investigations.services.workflow_runtime import (
    claim_due_nodes,
    fail_metric_workflow_launch,
)
from sentry.models.organization import Organization
from sentry.notebooks.models import Notebook
from sentry.notebooks.services.action_requests import complete_action_requests
from sentry.seer.entrypoints.operator import process_investigation_updates
from sentry.seer.models import SeerApiError
from sentry.seer.signed_seer_api import (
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
AUTO_CONNECT_MAX_AGE = timedelta(days=1)
RECOVERY_ORGS_PER_TICK = 32


def _is_last_dispatch_attempt() -> bool:
    task_state = current_task()
    return task_state is not None and not task_state.retries_remaining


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
)
def dispatch_investigation_orchestration_create(orchestration_run_id: int) -> None:
    database = router.db_for_write(InvestigationOrchestrationRun)
    with transaction.atomic(using=database):
        if (
            not Notebook.objects.select_for_update(of=("self",))
            .filter(orchestration_run__id=orchestration_run_id)
            .exists()
        ):
            return
        run = (
            InvestigationOrchestrationRun.objects.select_for_update(of=("self",))
            .filter(id=orchestration_run_id, seer_run__isnull=True)
            .get_or_none()
        )
        if run is None:
            return
        detail = {
            "code": "seer_dispatch_failed",
            "message": CREATE_DISPATCH_ERROR_MESSAGE,
            "retryable": False,
        }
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


@instrumented_task(
    name="sentry.tasks.seer.investigation.dispatch_investigation_orchestration_commands",
    namespace=seer_tasks,
)
def dispatch_investigation_orchestration_commands(orchestration_run_id: int) -> None:
    InvestigationOrchestrationCommand.objects.filter(
        orchestration_run_id=orchestration_run_id,
        status__in=(
            InvestigationOrchestrationCommandStatus.ACCEPTED,
            InvestigationOrchestrationCommandStatus.DISPATCHED,
        ),
    ).update(
        status=InvestigationOrchestrationCommandStatus.FAILED,
        error={
            "code": "seer_command_dispatch_failed",
            "message": COMMAND_DISPATCH_ERROR_MESSAGE,
            "retryable": False,
        },
        date_updated=timezone.now(),
    )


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
