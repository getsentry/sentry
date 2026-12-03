from __future__ import annotations

from rest_framework.request import Request
from rest_framework.response import Response

from sentry import features
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import OrganizationEndpoint
from sentry.auth.principal import require_user
from sentry.models.organization import Organization
from sentry.seer.agent.model_selection import get_chat_model_selection


@cell_silo_endpoint
class OrganizationSeerChatModelSelectionEndpoint(OrganizationEndpoint):
    publish_status = {
        "GET": ApiPublishStatus.PRIVATE,
    }
    owner = ApiOwner.ML_AI
    requires_user = True

    def get(self, request: Request, organization: Organization) -> Response:
        """
        The model and reasoning effort the requesting user's next Seer chat starts on: their
        last pick in this organization, else the organization's default.
        """
        if not features.has(
            "organizations:token-billed-seer-enabled", organization, actor=request.user
        ):
            return Response(
                {"detail": "This organization can't pick the Seer chat model."}, status=404
            )

        user = require_user(request)
        return Response({"model_selection": get_chat_model_selection(organization, user.id)})
