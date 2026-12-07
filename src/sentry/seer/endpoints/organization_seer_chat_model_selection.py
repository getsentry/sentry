from __future__ import annotations

from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from sentry import features
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import OrganizationEndpoint, OrganizationPermission
from sentry.apidocs.parameters import GlobalParams
from sentry.auth.principal import require_user
from sentry.models.organization import Organization
from sentry.seer.agent.model_selection import (
    ModelSelectionSerializer,
    get_last_chat_model_selection,
    get_org_default_chat_model_selection,
    set_last_chat_model_selection,
)

_CANT_PICK_MODEL_DETAIL = "This organization can't pick the Seer chat model."


class ChatModelSelectionPermission(OrganizationPermission):
    # Members store their own pick, so they don't need org:write.
    scope_map = {
        "GET": ["org:read"],
        "PUT": ["org:read"],
    }


class ChatModelSelectionPutSerializer(serializers.Serializer):
    model_selection = ModelSelectionSerializer(
        allow_null=True,
        help_text="The model and reasoning effort the user picked, or null to follow the default.",
    )


@cell_silo_endpoint
class OrganizationSeerChatModelSelectionEndpoint(OrganizationEndpoint):
    publish_status = {
        "GET": ApiPublishStatus.PRIVATE,
        "PUT": ApiPublishStatus.PRIVATE,
    }
    owner = ApiOwner.ML_AI
    permission_classes = (ChatModelSelectionPermission,)
    requires_user = True

    def _response(self, organization: Organization, user_id: int) -> Response:
        return Response(
            {
                "last_model_selection": get_last_chat_model_selection(organization.id, user_id),
                "default_model_selection": get_org_default_chat_model_selection(organization),
            }
        )

    def _can_pick_model(self, request: Request, organization: Organization) -> bool:
        return features.has(
            "organizations:token-billed-seer-enabled", organization, actor=request.user
        )

    def get(self, request: Request, organization: Organization) -> Response:
        """
        The model and reasoning effort the requesting user last picked for Seer chat in this
        organization, and the organization's default that their new chats start on without a pick.
        """
        if not self._can_pick_model(request, organization):
            return Response({"detail": _CANT_PICK_MODEL_DETAIL}, status=404)
        return self._response(organization, require_user(request).id)

    @extend_schema(
        operation_id="Store the user's Seer chat model pick",
        parameters=[GlobalParams.ORG_ID_OR_SLUG],
        request=ChatModelSelectionPutSerializer,
    )
    def put(self, request: Request, organization: Organization) -> Response:
        """
        Store the requesting user's pick, which their new chats in this organization start on.
        Null clears it, so their new chats start on the default again.
        """
        if not self._can_pick_model(request, organization):
            return Response({"detail": _CANT_PICK_MODEL_DETAIL}, status=404)
        user = require_user(request)
        serializer = ChatModelSelectionPutSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=400)
        set_last_chat_model_selection(
            organization.id, user.id, serializer.validated_data["model_selection"]
        )
        return self._response(organization, user.id)
