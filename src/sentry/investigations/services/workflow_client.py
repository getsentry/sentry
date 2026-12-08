from collections.abc import Mapping
from typing import Any, NotRequired, TypedDict

import orjson
from rest_framework.response import Response
from urllib3.exceptions import HTTPError

from sentry.investigations.seer_client import monitoring_providers
from sentry.models.organization import Organization
from sentry.seer.signed_seer_api import (
    MissingViewerContextError,
    make_signed_seer_api_request,
    seer_autofix_default_connection_pool,
)
from sentry.viewer_context import get_viewer_context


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
    """Start a workflow run with the viewer's monitoring connections."""
    providers = viewer_monitoring_providers()
    return forward_workflow_request(
        "POST", "/runs", operation="runs", data={**data, "monitoringProviders": providers}
    )


def viewer_monitoring_providers() -> list[dict[str, Any]]:
    """The viewer's current monitoring connections; a provider whose lookup fails is left out."""
    viewer = get_viewer_context()
    if viewer is None or viewer.organization_id is None:
        raise MissingViewerContextError("Monitoring connections require an organization viewer")
    organization = Organization.objects.get_from_cache(id=viewer.organization_id)
    return monitoring_providers(organization, actor=viewer.actor.id, skip_rpc_errors=True)
