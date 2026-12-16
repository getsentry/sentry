"""
Starts an automation execution's investigation workflow in Seer through a cell outbox.

The outbox stores the whole request, so every delivery sends Seer the same request ID and input.
Seer answers a repeated request ID with the run it already started, so a retry after a lost
response still finds that run and links its notebook.
"""

from __future__ import annotations

import logging
from typing import Any, TypedDict
from uuid import UUID

from django.db import router, transaction

from sentry.auth.access import ServiceAccountAccess, from_service_account_auth
from sentry.hybridcloud.models.outbox import CellOutbox, outbox_context
from sentry.hybridcloud.outbox.category import OutboxCategory, OutboxScope
from sentry.investigations.services.workflow_client import (
    WorkflowRunStart,
    start_workflow_run,
    workflow_run_notebook_id,
)
from sentry.models.organization import Organization
from sentry.notebooks.access import (
    NOTEBOOK_SCOPES,
    has_notebooks_access,
    service_account_reaches,
)
from sentry.seer.agent.client_utils import _sanitize_json_strings
from sentry.seer.models.seer_api_models import SeerApiError
from sentry.seer.models.workflow import (
    SeerWorkflowExecutionStatus,
    SeerWorkflowRunExecution,
    WorkflowRunError,
)
from sentry.seer.workflows.runs import SeerWorkflowRunLifecycle
from sentry.seer_workflow_outputs.models import SeerWorkflowOutputLink
from sentry.seer_workflow_outputs.tasks import finish_investigation_executions
from sentry.service_accounts.auth import resolve_service_account
from sentry.viewer_context import Actor, ActorType, ViewerContext, viewer_context_scope

logger = logging.getLogger(__name__)


class WorkflowStartPayload(TypedDict):
    """Outbox payload for SEER_WORKFLOW_EXECUTION_START. Shared by producer and receiver."""

    organization_id: int
    service_account_id: int
    project_ids: list[int]
    request: WorkflowRunStart


def enqueue_workflow_start(
    execution: SeerWorkflowRunExecution,
    *,
    organization_id: int,
    service_account_id: int,
    project_ids: list[int],
    request: WorkflowRunStart,
) -> None:
    """Save the request that starts `execution`'s workflow, for the outbox runner to deliver.

    The workflow runs as the service account, which must reach `project_ids`.
    """
    payload: WorkflowStartPayload = {
        "organization_id": organization_id,
        "service_account_id": service_account_id,
        "project_ids": project_ids,
        "request": request,
    }
    # flush=False: whoever triggered the run doesn't wait for Seer.
    with outbox_context(transaction.atomic(using=router.db_for_write(CellOutbox)), flush=False):
        CellOutbox(
            shard_scope=OutboxScope.SEER_WORKFLOW_EXECUTION_SCOPE,
            shard_identifier=execution.id,
            category=OutboxCategory.SEER_WORKFLOW_EXECUTION_START,
            object_identifier=execution.id,
            payload=_sanitize_json_strings(dict(payload)),
        ).save()


def start_execution_workflow(execution_id: int, payload: WorkflowStartPayload) -> None:
    """Start the execution's workflow and link its notebook as the execution's output.

    The finished workflow run finds the execution through that link. Raises when a retry could
    succeed. Retries stop once the execution is no longer running, such as when it expires.
    """
    execution = (
        SeerWorkflowRunExecution.objects.filter(
            id=execution_id, run__organization_id=payload["organization_id"]
        )
        .select_related("run")
        .get_or_none()
    )
    if execution is None or execution.status != SeerWorkflowExecutionStatus.RUNNING:
        return

    request = payload["request"]
    log_extra: dict[str, Any] = {
        "organization_id": payload["organization_id"],
        "run_id": execution.run_id,
        "execution_id": execution_id,
        "workflow": request["workflow"],
        "request_id": request["requestId"],
    }
    result = _start_and_link(execution, payload, log_extra)
    if isinstance(result, WorkflowRunError):
        logger.warning(
            "seer.workflow.execution_start_failed", extra={**log_extra, "code": result.code}
        )
        SeerWorkflowRunLifecycle(
            run_id=execution.run_id, organization_id=payload["organization_id"]
        ).complete_execution(execution_id, error=result)
        return
    logger.info("seer.workflow.execution_started", extra={**log_extra, "notebook_id": result})
    # The workflow may have finished before a late retry linked its notebook.
    finish_investigation_executions(investigation_id=result)


def _start_and_link(
    execution: SeerWorkflowRunExecution, payload: WorkflowStartPayload, log_extra: dict[str, Any]
) -> int | WorkflowRunError:
    """The ID of the linked notebook, or why the workflow can't start."""
    organization_id = payload["organization_id"]
    service_account_id = payload["service_account_id"]
    request = payload["request"]

    authenticated = resolve_service_account(service_account_id, organization_id)
    if authenticated is None:
        return WorkflowRunError(
            code="service_account_unavailable", message="The automation has no service account."
        )
    access = from_service_account_auth(authenticated[1], organization_id)
    # The workflow only needs a read scope, like starting one through the API.
    if (
        not isinstance(access, ServiceAccountAccess)
        or not any(access.has_scope(scope) for scope in NOTEBOOK_SCOPES)
        or not service_account_reaches(access, payload["project_ids"])
        or not has_notebooks_access(Organization.objects.get_from_cache(id=organization_id))
    ):
        return WorkflowRunError(
            code="service_account_access_denied",
            message="The automation's service account lacks the scopes or project access "
            "to investigate.",
        )

    # The outbox runner has no viewer context, and the request to Seer needs one to be signed.
    with viewer_context_scope(
        ViewerContext(
            organization_id=organization_id,
            actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=service_account_id),
        )
    ):
        response = start_workflow_run(request)
    if response.status_code >= 500 or response.status_code in (408, 429):
        raise SeerApiError("Seer could not start the workflow.", response.status_code)
    if response.status_code >= 400:
        logger.warning(
            "seer.workflow.execution_start_rejected",
            extra={
                **log_extra,
                "status": response.status_code,
                "detail": str(response.data)[:1000],
            },
        )
        return WorkflowRunError(
            code="dispatch_failed", message="Could not start the investigation workflow."
        )

    notebook_id = workflow_run_notebook_id(
        organization_id=organization_id, request_id=UUID(request["requestId"])
    )
    if notebook_id is None:
        return WorkflowRunError(code="output_unavailable", message="Failed to link notebook output")
    SeerWorkflowOutputLink.objects.get_or_create(execution=execution, notebook_id=notebook_id)
    return notebook_id
