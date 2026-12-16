from collections.abc import Mapping
from typing import Any, NotRequired, TypedDict
from uuid import UUID

import meteorjson as orjson
from rest_framework.response import Response
from urllib3.exceptions import HTTPError

from sentry.investigations.models import WorkflowRun
from sentry.investigations.seer_client import monitoring_providers
from sentry.models.organization import Organization
from sentry.seer.agent.client_utils import UserOrgContext, collect_user_org_context
from sentry.seer.signed_seer_api import (
    MissingViewerContextError,
    make_signed_seer_api_request,
    seer_autofix_default_connection_pool,
)
from sentry.users.services.user.service import user_service
from sentry.viewer_context import get_acting_user_id, get_viewer_context


def forward_workflow_request(
    method: str, path: str, *, operation: str, data: Any = None
) -> Response:
    try:
        upstream = make_signed_seer_api_request(
            seer_autofix_default_connection_pool,
            "/v1/automation/investigation-workflows" + path,
            method=method,
            body=b"" if data is None else orjson.dumps(data),
            metrics_endpoint="/v1/automation/investigation-workflows/" + operation,
            retries=False,
        )
    except HTTPError:
        return Response({"detail": "Could not reach Seer."}, status=502)
    if upstream.status >= 500:
        return Response({"detail": "Seer could not complete the workflow request."}, status=502)
    try:
        body = orjson.loads(upstream.data)
    except orjson.JSONDecodeError:
        return Response({"detail": "Invalid workflow response from Seer."}, status=502)
    if upstream.status == 422 and isinstance(body, dict) and isinstance(body.get("detail"), list):
        messages = [
            f"{'.'.join(map(str, issue.get('loc', [])))} — {issue['msg']}"
            for issue in body["detail"]
            if isinstance(issue, dict) and "msg" in issue
        ]
        return Response({"detail": "\n".join(messages)}, status=422)
    return Response(body, status=upstream.status)


# TODO: Share one definition with the endpoint's StartWorkflowRequest serializer.
class WorkflowRunStart(TypedDict):
    workflow: str
    requestId: str
    input: Mapping[str, object]
    maxAttempts: NotRequired[int]


def start_workflow_run(data: WorkflowRunStart) -> Response:
    """Start a workflow run with the viewer's monitoring connections and organization context."""
    providers = viewer_monitoring_providers()
    user_org_context = viewer_user_org_context()
    return forward_workflow_request(
        "POST",
        "/runs",
        operation="runs",
        data={**data, "monitoringProviders": providers, "userOrgContext": user_org_context},
    )


def workflow_run_notebook_id(*, organization_id: int, request_id: UUID) -> int | None:
    """The notebook Sentry opened for a started run, or None if the run has none.

    Seer saves the run's first checkpoint, which opens the notebook, before it answers the start
    request.
    """
    run = WorkflowRun.objects.filter(
        organization_id=organization_id, request_id=request_id
    ).get_or_none()
    notebook_id = run.checkpoint.get("notebook_id") if run is not None else None
    return notebook_id if isinstance(notebook_id, int) else None


def viewer_monitoring_providers() -> list[dict[str, Any]]:
    """The viewer's current monitoring connections; a provider whose lookup fails is left out."""
    viewer = get_viewer_context()
    if viewer is None or viewer.organization_id is None:
        raise MissingViewerContextError("Monitoring connections require an organization viewer")
    organization = Organization.objects.get_from_cache(id=viewer.organization_id)
    return monitoring_providers(organization, actor=viewer.actor.id, skip_rpc_errors=True)


def viewer_user_org_context() -> UserOrgContext:
    """The viewer's organization, and the user when a person started the run."""
    viewer = get_viewer_context()
    if viewer is None or viewer.organization_id is None:
        raise MissingViewerContextError("Organization context requires an organization viewer")
    organization = Organization.objects.get_from_cache(id=viewer.organization_id)
    user_id = get_acting_user_id(viewer)
    user = user_service.get_user(user_id=user_id) if user_id is not None else None
    return collect_user_org_context(user, organization, include_projects_and_teams=False)
