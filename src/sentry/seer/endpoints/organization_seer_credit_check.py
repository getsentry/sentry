from __future__ import annotations

from typing import Any

from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response
from sentry_protos.billing.v1.common.v1.seer_billing_feature_pb2 import (
    SEER_BILLING_FEATURE_AUTOFIX_WEB,
    SEER_BILLING_FEATURE_SEER_AGENT,
    SEER_BILLING_FEATURE_UNSPECIFIED,
    SeerBillingFeature,
)

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import OrganizationEndpoint
from sentry.auth.principal import acting_user_id
from sentry.models.organization import Organization
from sentry.ratelimits.config import RateLimitConfig
from sentry.seer.agent.model_selection import (
    REASONING_EFFORTS,
    ModelSelection,
    ModelSelectionSerializer,
    can_pick_chat_model,
    get_starting_chat_model_selection,
)
from sentry.seer.credits import SeerOperation, check_seer_operation, get_denial_reason
from sentry.types.ratelimit import RateLimit, RateLimitCategory


class SeerCreditCheckSerializer(serializers.Serializer[dict[str, str]]):
    operation = serializers.ChoiceField(choices=[operation.value for operation in SeerOperation])
    billing_feature = serializers.ChoiceField(
        choices=[
            value
            for value in SeerBillingFeature.values()
            if value != SEER_BILLING_FEATURE_UNSPECIFIED
        ],
        required=False,
    )
    model = serializers.CharField(max_length=64, required=False)
    reasoning_effort = serializers.ChoiceField(choices=REASONING_EFFORTS, required=False)

    def __init__(self, *args: Any, can_pick_model: bool, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        if not can_pick_model:
            # Ignore a model selection from an organization that can't pick.
            del self.fields["model"], self.fields["reasoning_effort"]

    def validate(self, attrs: dict[str, str]) -> dict[str, str]:
        if "model" in attrs or "reasoning_effort" in attrs:
            ModelSelectionSerializer(
                data={
                    field: attrs[field] for field in ("model", "reasoning_effort") if field in attrs
                }
            ).is_valid(raise_exception=True)
        return attrs


@cell_silo_endpoint
class OrganizationSeerCreditCheckEndpoint(OrganizationEndpoint):
    publish_status = {
        "GET": ApiPublishStatus.PRIVATE,
    }
    owner = ApiOwner.ML_AI
    enforce_rate_limit = True
    rate_limits = RateLimitConfig(
        limit_overrides={
            "GET": {
                RateLimitCategory.IP: RateLimit(limit=200, window=60, concurrent_limit=20),
                RateLimitCategory.USER: RateLimit(limit=100, window=60, concurrent_limit=10),
                RateLimitCategory.ORGANIZATION: RateLimit(
                    limit=1000, window=60, concurrent_limit=100
                ),
            }
        }
    )

    def get(self, request: Request, organization: Organization) -> Response:
        """
        Checks whether the organization has enough Seer credits to run the operation.

        A chat message is estimated by the model passed, else the user's starting model.
        """
        can_pick_model = can_pick_chat_model(organization, request.user)
        serializer = SeerCreditCheckSerializer(data=request.GET, can_pick_model=can_pick_model)
        if not serializer.is_valid():
            return Response(serializer.errors, status=400)

        validated_data = serializer.validated_data
        operation = SeerOperation(validated_data["operation"])

        if "billing_feature" in validated_data:
            feature = validated_data["billing_feature"]
        elif operation == SeerOperation.AGENT_CHAT_MESSAGE:
            feature = SEER_BILLING_FEATURE_SEER_AGENT
        else:
            feature = SEER_BILLING_FEATURE_AUTOFIX_WEB

        model_selection: ModelSelection | None = None
        if operation == SeerOperation.AGENT_CHAT_MESSAGE and can_pick_model:
            if "model" in validated_data:
                model_selection = {
                    "model": validated_data["model"],
                    "reasoning_effort": validated_data["reasoning_effort"],
                }
            else:
                model_selection = get_starting_chat_model_selection(
                    organization, acting_user_id(request.user)
                )

        credits = check_seer_operation(
            organization, feature, operation, model_selection=model_selection
        )
        return Response(
            {
                "hasEnoughCredits": credits.has_enough_credits,
                "denialReason": get_denial_reason(credits),
            }
        )
