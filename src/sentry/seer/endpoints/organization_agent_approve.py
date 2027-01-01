from __future__ import annotations

import logging
from collections.abc import Mapping

from drf_spectacular.utils import OpenApiResponse, PolymorphicProxySerializer, extend_schema
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.request import Request
from rest_framework.response import Response

from sentry import features
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.authentication import SessionNoAuthTokenAuthentication
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import OrganizationEndpoint, OrganizationPermission
from sentry.api.exceptions import ResourceDoesNotExist
from sentry.apidocs.constants import (
    RESPONSE_BAD_REQUEST,
    RESPONSE_CONFLICT,
    RESPONSE_FORBIDDEN,
    RESPONSE_NOT_FOUND,
    RESPONSE_UNAUTHORIZED,
)
from sentry.apidocs.parameters import GlobalParams
from sentry.auth.principal import require_user
from sentry.integrations.custom_mcp.client import FLAG as CUSTOM_MCP_FLAG
from sentry.models.organization import Organization
from sentry.seer import agent_token
from sentry.seer.endpoints.agent_request import (
    AgentApprovalRequestSerializer,
)
from sentry.seer.endpoints.utils import resolve_seer_run
from sentry.seer.utils import encrypt_access_token_for_seer
from sentry.utils.auth import is_user_from_viewer_context

logger = logging.getLogger(__name__)


class McpApprovalSerializer(serializers.Serializer):
    sessionId = serializers.IntegerField(min_value=1)
    mcpInputId = serializers.UUIDField()


class McpApprovalResponseSerializer(serializers.Serializer):
    receipt = serializers.CharField()


class AgentApprovalResponseSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=["approved"])
    scopes = serializers.ListField(child=serializers.CharField())
    expiresAt = serializers.DateTimeField()


class AgentApprovalPermission(OrganizationPermission):
    scope_map = {
        "POST": ["org:read", "org:write", "org:admin"],
    }


@cell_silo_endpoint
class OrganizationAgentApproveEndpoint(OrganizationEndpoint):
    publish_status = {
        "POST": ApiPublishStatus.PRIVATE,
    }
    owner = ApiOwner.ML_AI
    authentication_classes = (SessionNoAuthTokenAuthentication,)
    permission_classes = (AgentApprovalPermission,)

    def _require_user_session(self, request: Request) -> None:
        # Viewer context is a service assertion, not interactive user consent.
        if is_user_from_viewer_context(request):
            raise PermissionDenied("Approval must be performed from a user session.")

    @extend_schema(
        operation_id="Approve Seer agent write scopes",
        description=(
            "Approve Sentry scopes for this session or request a one-time receipt for "
            "a pending MCP call. Supply exactly one of scopes and mcpInputId. "
            "Requires a first-party browser session. Bearer credentials and "
            "X-Viewer-Context service assertions cannot approve agent writes."
        ),
        parameters=[GlobalParams.ORG_ID_OR_SLUG],
        request=PolymorphicProxySerializer(
            component_name="OrganizationAgentApproveRequest",
            serializers=[AgentApprovalRequestSerializer, McpApprovalSerializer],
            resource_type_field_name=None,
        ),
        responses={
            200: PolymorphicProxySerializer(
                component_name="OrganizationAgentApproveResponse",
                serializers=[AgentApprovalResponseSerializer, McpApprovalResponseSerializer],
                resource_type_field_name=None,
            ),
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
            409: RESPONSE_CONFLICT,
            503: OpenApiResponse(description="Unable to issue an MCP approval receipt"),
        },
    )
    def post(self, request: Request, organization: Organization) -> Response:
        """Grant session scopes or authorize a single MCP action for the conversation owner."""
        data: object = request.data
        if not isinstance(data, Mapping):
            return Response({"detail": "Request body must be an object."}, status=400)

        is_mcp = "mcpInputId" in data
        if is_mcp:
            if not features.has(
                CUSTOM_MCP_FLAG, organization, actor=request.user
            ) or not features.has("organizations:seer-infra-telemetry", organization):
                raise ResourceDoesNotExist
        elif not features.has(agent_token.FEATURE_FLAG, organization, actor=request.user):
            raise ResourceDoesNotExist

        self._require_user_session(request)
        if is_mcp and "scopes" in data:
            return Response({"detail": "Approve either scopes or an MCP call."}, status=400)
        serializer_cls = McpApprovalSerializer if is_mcp else AgentApprovalRequestSerializer
        serializer = serializer_cls(data=data)
        if not serializer.is_valid():
            return Response({"detail": serializer.errors}, status=400)
        validated_data = serializer.validated_data
        session_id = validated_data["sessionId"]
        if is_mcp:
            owner = require_user(request).id
            run = resolve_seer_run(session_id, organization, for_continue=True, user_id=owner)
            if isinstance(run, Response):
                return run
            # The unique pending input binds the tool, reviewed parameters and installation
            # to one run. Seer checks and consumes that input while holding its row lock.
            receipt = encrypt_access_token_for_seer(
                f"mcp-approval:{organization.id}:{run.seer_run_state_id}:{owner}:{validated_data['mcpInputId']}"
            )
            if not receipt:
                return Response({"detail": "Unable to authorize this invocation."}, status=503)
            return Response({"receipt": receipt})

        requested = validated_data["scopes"]

        grantable = sorted(set(requested) & set(request.access.scopes))
        if not grantable:
            return Response({"detail": "No grantable scopes for this user."}, status=400)

        user_id = require_user(request).id

        grant = agent_token.create_write_grant(
            organization_id=organization.id,
            user_id=user_id,
            session_id=session_id,
            scopes=grantable,
        )
        logger.info(
            "seer.agent_token.approved",
            extra={
                "organization_id": organization.id,
                "user_id": user_id,
                "scopes": grantable,
            },
        )
        return Response(
            {
                "status": "approved",
                "scopes": grant.get_scopes(),
                "expiresAt": grant.expires_at.isoformat(),
            }
        )
