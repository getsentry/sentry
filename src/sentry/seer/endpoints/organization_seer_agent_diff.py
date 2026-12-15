from __future__ import annotations

import sentry_sdk
from rest_framework.exceptions import PermissionDenied
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import OrganizationEndpoint
from sentry.models.organization import Organization
from sentry.seer.agent.client import SeerAgentClient
from sentry.seer.agent.client_utils import has_seer_agent_access_with_detail
from sentry.seer.endpoints.organization_seer_agent_chat import OrganizationSeerAgentChatPermission
from sentry.seer.endpoints.utils import resolve_seer_run
from sentry.seer.models import SeerApiError, SeerPermissionError


@cell_silo_endpoint
class OrganizationSeerAgentDiffEndpoint(OrganizationEndpoint):
    publish_status = {
        "GET": ApiPublishStatus.PRIVATE,
    }
    owner = ApiOwner.ML_AI
    permission_classes = (OrganizationSeerAgentChatPermission,)

    def get(self, request: Request, organization: Organization, run_id: str) -> Response:
        has_access, error = has_seer_agent_access_with_detail(organization, request.user)
        if not has_access:
            raise PermissionDenied(error)

        resolved = resolve_seer_run(run_id, organization)
        if isinstance(resolved, Response):
            return resolved

        try:
            client = SeerAgentClient(organization, request.user)
            diff = client.get_unpushed_diff(resolved.seer_run_state_id)
        except SeerPermissionError as e:
            raise PermissionDenied(e.message) from e
        except SeerApiError as e:
            if e.status == 404:
                return Response({"detail": "Run not found"}, status=404)
            sentry_sdk.capture_exception(e)
            return Response({"detail": "Failed to read the run's changes"}, status=502)
        return Response(diff.dict())
