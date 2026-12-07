from __future__ import annotations

from rest_framework.request import Request
from rest_framework.response import Response

from sentry import features
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import OrganizationEndpoint
from sentry.models.organization import Organization
from sentry.seer.agent.model_selection import get_default_chat_model_selection, get_seer_models
from sentry.seer.endpoints.organization_seer_chat_model_selection import (
    CANT_PICK_MODEL_DETAIL,
)


@cell_silo_endpoint
class OrganizationSeerChatModelsEndpoint(OrganizationEndpoint):
    publish_status = {
        "GET": ApiPublishStatus.PRIVATE,
    }
    owner = ApiOwner.ML_AI

    def get(self, request: Request, organization: Organization) -> Response:
        """
        The models Seer chat offers, with the efforts each accepts, and the default selection
        that seer.chat.default-selection names. No models and no default when chat offers none.
        """
        if not features.has(
            "organizations:token-billed-seer-enabled", organization, actor=request.user
        ):
            return Response({"detail": CANT_PICK_MODEL_DETAIL}, status=404)
        seer_models = get_seer_models()
        return Response(
            {
                "models": [
                    {
                        "alias": model.alias,
                        "label": model.label,
                        "efforts": list(model.efforts),
                        "default_effort": model.default_effort,
                    }
                    for model in seer_models.models
                ],
                "default_selection": get_default_chat_model_selection(seer_models),
            }
        )
