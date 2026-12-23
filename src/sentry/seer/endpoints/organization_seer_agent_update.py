from __future__ import annotations

import logging
from typing import Any

import meteorjson as orjson
import sentry_sdk
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import SAFE_METHODS
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import OrganizationEndpoint, OrganizationPermission
from sentry.auth.principal import acting_user_id
from sentry.constants import ENABLE_SEER_CODING_DEFAULT
from sentry.demo_mode.utils import is_demo_mode_enabled, is_demo_org, is_demo_user
from sentry.models.organization import Organization
from sentry.seer.agent.client import SeerAgentClient
from sentry.seer.agent.client_utils import (
    agent_connection_pool,
    has_seer_agent_access_with_detail,
)
from sentry.seer.agent.scm_connect_analytics import record_scm_connect_answered
from sentry.seer.autofix.commit_author import commit_author_for_user
from sentry.seer.autofix.constants import CODING_PAYLOAD_TYPES
from sentry.seer.endpoints.utils import legacy_run_read_only_response, resolve_seer_run
from sentry.seer.models import SeerApiError
from sentry.seer.signed_seer_api import make_signed_seer_api_request

logger = logging.getLogger(__name__)


class OrganizationSeerAgentUpdatePermission(OrganizationPermission):
    scope_map = {
        "POST": ["org:read"],
    }

    # Allow POST requests in demo mode to showcase Seer Agent
    DEMO_ALLOWED_METHODS = (*SAFE_METHODS, "POST")

    def has_permission(self, request: Request, view: APIView) -> bool:
        if is_demo_user(request.user):
            if not is_demo_mode_enabled() or request.method not in self.DEMO_ALLOWED_METHODS:
                return False
            return True
        return super().has_permission(request, view)

    def has_object_permission(self, request: Request, view: APIView, obj: Any) -> bool:
        if is_demo_user(request.user):
            if not is_demo_mode_enabled() or request.method not in self.DEMO_ALLOWED_METHODS:
                return False
            org = obj.organization if hasattr(obj, "organization") else obj
            if not is_demo_org(org):
                return False
            return True
        return super().has_object_permission(request, view, obj)


@cell_silo_endpoint
class OrganizationSeerAgentUpdateEndpoint(OrganizationEndpoint):
    publish_status = {
        "POST": ApiPublishStatus.PRIVATE,
    }
    owner = ApiOwner.ML_AI
    permission_classes = (OrganizationSeerAgentUpdatePermission,)

    def post(self, request: Request, organization: Organization, run_id: str) -> Response:
        """
        Send an update event to the agent for a given run.
        """
        has_access, error = has_seer_agent_access_with_detail(organization, request.user)
        if not has_access:
            return Response({"detail": error}, status=403)

        user_id = acting_user_id(request.user)
        if user_id is None:
            raise PermissionDenied("A user account is required to update a conversation.")

        if not request.data or not isinstance(request.data, dict):
            return Response(status=400, data={"error": "Need a body with a payload"})

        payload = request.data.get("payload", {})
        payload_type = payload.get("type") if isinstance(payload, dict) else None
        if payload_type in CODING_PAYLOAD_TYPES:
            if not organization.get_option(
                "sentry:enable_seer_coding", default=ENABLE_SEER_CODING_DEFAULT
            ):
                return Response(
                    status=403,
                    data={"detail": "Code generation is disabled for this organization"},
                )

        resolved = resolve_seer_run(
            run_id,
            organization,
            for_continue=True,
            user_id=user_id,
            access=request.access,
            publish=payload_type in CODING_PAYLOAD_TYPES,
        )
        if isinstance(resolved, Response):
            return resolved

        if payload_type != "interrupt":
            try:
                run_state = SeerAgentClient(organization, request.user).get_run(
                    run_id=resolved.seer_run_state_id
                )
            except SeerApiError as e:
                if e.status == 404:
                    return Response({"detail": "Run not found"}, status=404)
                sentry_sdk.capture_exception(e)
                return Response({"detail": "Failed to update conversation"}, status=500)
            except ValueError:
                logger.exception("Error getting agent run state")
                return Response({"detail": "Run not found"}, status=404)

            if not run_state.billing_feature:
                return legacy_run_read_only_response()

        path = "/v1/automation/explorer/update"

        data = dict(request.data)
        if isinstance(payload, dict) and "author" in payload:
            # Never trust a client-supplied commit author.
            payload = {k: v for k, v in payload.items() if k != "author"}
            data["payload"] = payload

        if payload_type == "create_pr":
            author = commit_author_for_user(
                request.user, organization.id, referrer="seer_agent_update_create_pr"
            )
            if author is not None:
                payload = {**payload, "author": author}
                data["payload"] = payload

        body = orjson.dumps(
            {
                **data,
                "run_id": resolved.seer_run_state_id,
                "organization_id": organization.id,
            }
        )

        response = make_signed_seer_api_request(
            agent_connection_pool,
            path,
            body,
        )

        if response.status == 409 and payload_type == "user_input_response":
            # Seer isn't waiting on that input any more. Usually another answer to it (say, from a
            # second tab) got there first, so the chat can just reload the conversation.
            return Response(
                {"detail": "This input was already answered.", "code": "input_not_pending"},
                status=409,
            )
        if response.status >= 400:
            raise SeerApiError("Seer request failed", response.status)

        if payload_type == "user_input_response":
            record_scm_connect_answered(organization, user_id, resolved.seer_run_state_id, payload)

        return Response(status=202, data=response.json())
