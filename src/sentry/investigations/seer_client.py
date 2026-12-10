from __future__ import annotations

import logging
from typing import Any, Literal, TypedDict, cast
from uuid import UUID, uuid5

import meteorjson as orjson
from django.conf import settings
from pydantic import BaseModel, Field, StrictBool, StrictInt, ValidationError
from urllib3 import BaseHTTPResponse

from sentry.hybridcloud.rpc.service import RpcException
from sentry.investigations.contracts import RerunSkipReason
from sentry.investigations.models import (
    InvestigationOrchestrationCommand,
    InvestigationOrchestrationRerun,
    InvestigationOrchestrationRun,
)
from sentry.models.organization import Organization
from sentry.net.http import connection_from_url
from sentry.seer.agent.client_utils import collect_user_org_context
from sentry.seer.agent.monitoring_providers import get_monitoring_provider_connections
from sentry.seer.models import SeerApiError
from sentry.seer.signed_seer_api import SeerViewerContext, make_signed_seer_api_request
from sentry.users.services.user.service import user_service
from sentry.viewer_context import ActorId, ActorType

logger = logging.getLogger(__name__)

_CREATE_REQUEST_NAMESPACE = UUID("3bed27f2-9ab9-49ce-8d64-7d78d5c3fd76")
investigation_connection_pool = connection_from_url(
    settings.SEER_AUTOFIX_URL,
    timeout=settings.SEER_DEFAULT_TIMEOUT,
)


class InvestigationRunResponse(TypedDict):
    runId: int
    created: bool
    projection: dict[str, Any]


class InvestigationCommandResponse(TypedDict):
    runId: int
    requestId: str
    accepted: bool
    duplicate: bool
    workflowVersion: int
    projection: dict[str, Any]
    # Only rerun_after_connection has it.
    rerun: InvestigationOrchestrationRerun | None


# Why Seer turned down a command.
CommandRejectionCode = Literal[
    "workflow_version_conflict",
    "idempotency_conflict",
    "invalid_command_target",
    "action_requests_report_changed",
    RerunSkipReason,
    "provider_already_used",
]


class SeerCommandRejected(SeerApiError):
    def __init__(self, code: CommandRejectionCode) -> None:
        super().__init__("Seer rejected the command", 409)
        self.code = code


class _CommandRejectionModel(BaseModel):
    code: CommandRejectionCode


class _InvestigationRunResponseModel(BaseModel):
    run_id: StrictInt = Field(alias="runId")
    created: StrictBool
    projection: dict[str, Any]


class _InvestigationCommandResponseModel(BaseModel):
    run_id: StrictInt = Field(alias="runId")
    request_id: UUID = Field(alias="requestId")
    accepted: Literal[True]
    duplicate: StrictBool
    workflow_version: StrictInt = Field(alias="workflowVersion")
    projection: dict[str, Any]
    rerun: InvestigationOrchestrationRerun | None = None


__all__ = [
    "CommandRejectionCode",
    "InvestigationCommandResponse",
    "InvestigationRunResponse",
    "SeerCommandRejected",
    "create_investigation_orchestration_run",
    "dispatch_investigation_orchestration_command",
    "get_investigation_orchestration_run",
]


def monitoring_providers(
    organization: Organization, *, actor: ActorId | None, skip_rpc_errors: bool = False
) -> list[dict[str, Any]]:
    """Replace Seer's connections with this actor's personal and organization connections."""

    user_id = actor.id if actor is not None and actor.type == ActorType.USER else None
    try:
        connections = get_monitoring_provider_connections(
            organization, user_id, skip_rpc_errors=skip_rpc_errors
        )
    except RpcException as error:
        logger.warning(
            "investigations.seer_client.monitoring_providers_failed",
            extra={"organization_id": organization.id},
            exc_info=True,
        )
        raise SeerApiError("Failed to load monitoring provider connections", 503) from error
    return [connection.dict() for connection in connections]


def _decode_response(response: BaseHTTPResponse) -> dict[str, Any]:
    if response.status == 409:
        try:
            rejection = _CommandRejectionModel.parse_raw(response.data)
        except ValidationError:
            # Without a code we know, it's a version conflict.
            pass
        else:
            raise SeerCommandRejected(rejection.code)
    if response.status < 200 or response.status >= 300:
        raise SeerApiError("Investigation orchestration request failed", response.status)
    try:
        value = orjson.loads(response.data)
    except orjson.JSONDecodeError as error:
        raise SeerApiError("Seer returned an invalid response", 502) from error
    if not isinstance(value, dict):
        raise SeerApiError("Seer returned an invalid response", 502)
    return value


def _validate_run_response(value: dict[str, Any]) -> InvestigationRunResponse:
    try:
        model = _InvestigationRunResponseModel.parse_obj(value)
    except ValidationError as error:
        raise SeerApiError("Seer returned an invalid response", 502) from error
    if model.run_id < 1:
        raise SeerApiError("Seer returned an invalid response", 502)
    normalized = {
        "runId": model.run_id,
        "created": model.created,
        "projection": model.projection,
    }
    return cast(InvestigationRunResponse, normalized)


def _validate_command_response(value: dict[str, Any]) -> InvestigationCommandResponse:
    try:
        model = _InvestigationCommandResponseModel.parse_obj(value)
    except ValidationError as error:
        raise SeerApiError("Seer returned an invalid response", 502) from error
    if model.run_id < 1 or model.workflow_version < 1:
        raise SeerApiError("Seer returned an invalid response", 502)
    normalized = {
        "runId": model.run_id,
        "requestId": str(model.request_id),
        "accepted": model.accepted,
        "duplicate": model.duplicate,
        "workflowVersion": model.workflow_version,
        "projection": model.projection,
        "rerun": model.rerun,
    }
    return cast(InvestigationCommandResponse, normalized)


def _post(
    path: str,
    body: dict[str, Any],
    *,
    viewer_context: SeerViewerContext,
) -> dict[str, Any]:
    response = make_signed_seer_api_request(
        investigation_connection_pool,
        path,
        body=orjson.dumps(body),
        viewer_context=viewer_context,
    )
    return _decode_response(response)


def _get(
    path: str,
    *,
    viewer_context: SeerViewerContext,
) -> dict[str, Any]:
    response = make_signed_seer_api_request(
        investigation_connection_pool,
        path,
        body=b"",
        method="GET",
        viewer_context=viewer_context,
    )
    return _decode_response(response)


def _validate_viewer_organization(
    viewer_context: SeerViewerContext,
    organization_id: int,
) -> None:
    if viewer_context.get("organization_id") != organization_id:
        raise SeerApiError("Viewer context organization does not match investigation", 400)


def create_investigation_orchestration_run(
    run: InvestigationOrchestrationRun,
    *,
    viewer_context: SeerViewerContext,
) -> InvestigationRunResponse:
    _validate_viewer_organization(viewer_context, run.investigation.organization_id)
    user_id = viewer_context.get("user_id")
    user = user_service.get_user(user_id=user_id) if user_id else None
    user_org_context = collect_user_org_context(user, run.investigation.organization)
    project_ids = set(run.investigation.projects.values_list("id", flat=True))
    if project_ids:
        user_org_context["all_org_projects"] = [
            project
            for project in user_org_context.get("all_org_projects", [])
            if project["id"] in project_ids
        ]
    user_org_context["user_projects"] = user_org_context.get("all_org_projects", [])
    body: dict[str, Any] = {
        "requestId": str(
            uuid5(
                _CREATE_REQUEST_NAMESPACE,
                f"{run.investigation.organization_id}:{run.investigation_id}:{run.id}",
            )
        ),
        "investigationId": run.investigation_id,
        "source": run.source,
        "userOrgContext": user_org_context,
        "activeTimeBudgetSeconds": 1800,
    }
    body["monitoringProviders"] = monitoring_providers(
        run.investigation.organization, actor=run.investigation.creator_actor
    )
    response = _post(
        "/v1/automation/investigations",
        body,
        viewer_context=viewer_context,
    )
    return _validate_run_response(response)


def dispatch_investigation_orchestration_command(
    command: InvestigationOrchestrationCommand,
    *,
    viewer_context: SeerViewerContext,
) -> InvestigationCommandResponse:
    investigation = command.orchestration_run.investigation
    _validate_viewer_organization(viewer_context, investigation.organization_id)
    seer_run = command.orchestration_run.seer_run
    seer_run_id = seer_run.seer_run_state_id if seer_run is not None else None
    if seer_run_id is None:
        raise SeerApiError("Investigation has no Seer run", 409)
    body: dict[str, Any] = {
        "requestId": str(command.request_id),
        "expectedWorkflowVersion": command.expected_workflow_version,
        "command": {"type": command.type, **command.payload},
    }
    body["monitoringProviders"] = monitoring_providers(
        investigation.organization, actor=command.requested_by_actor
    )
    response = _post(
        f"/v1/automation/investigations/{seer_run_id}/commands",
        body,
        viewer_context=viewer_context,
    )
    return _validate_command_response(response)


def get_investigation_orchestration_run(
    run: InvestigationOrchestrationRun,
    *,
    viewer_context: SeerViewerContext,
) -> InvestigationRunResponse:
    _validate_viewer_organization(viewer_context, run.investigation.organization_id)
    seer_run = run.seer_run
    seer_run_id = seer_run.seer_run_state_id if seer_run is not None else None
    if seer_run_id is None:
        raise SeerApiError("Investigation has no Seer run", 409)
    response = _get(
        f"/v1/automation/investigations/{seer_run_id}",
        viewer_context=viewer_context,
    )
    return _validate_run_response(response)
