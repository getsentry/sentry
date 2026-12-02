from __future__ import annotations

from typing import cast

import sentry_kafka_schemas
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response
from sentry_kafka_schemas.codecs import ValidationError
from sentry_kafka_schemas.schema_types.snuba_llm_proxy_cost_v1 import LlmProxyCost
from sentry_protos.billing.v1.services.seer_feature_billing.v1.endpoint_relinquish_wallet_lease_pb2 import (
    RelinquishWalletLeaseRequest,
)

from sentry import seer_credit
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import OrganizationEndpoint
from sentry.models.organization import Organization

LLM_PROXY_COST_CODEC = sentry_kafka_schemas.get_codec("snuba-llm-proxy-cost")

MILLICREDITS_PER_USD = 100_000


class SeerLLMUsageSerializer(serializers.Serializer[dict[str, object]]):
    lease_id = serializers.CharField(allow_null=True)
    payload = serializers.DictField()


@cell_silo_endpoint
class OrganizationSeerReportLLMUsageEndpoint(OrganizationEndpoint):
    publish_status = {
        "POST": ApiPublishStatus.PRIVATE,
    }
    owner = ApiOwner.BILLING

    def post(self, request: Request, organization: Organization) -> Response:
        """Release the lease the LLM call's credit check took and report the call's usage."""
        serializer = SeerLLMUsageSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=400)

        payload = cast(LlmProxyCost, serializer.validated_data["payload"])
        try:
            LLM_PROXY_COST_CODEC.validate(payload)
        except ValidationError:
            return Response({"detail": "Invalid LLM proxy cost payload."}, status=400)

        if payload["org_id"] != organization.id:
            return Response({"detail": "Payload organization does not match URL."}, status=400)

        request_proto = RelinquishWalletLeaseRequest(
            organization_id=organization.id,
            millicredits_consumed=max(round(payload["total_cost_usd"] * MILLICREDITS_PER_USD), 0),
            feature_id=payload["feature"],
        )
        lease_id = serializer.validated_data["lease_id"]
        if lease_id is not None:
            request_proto.lease_id = lease_id
        seer_credit.backend.relinquish_wallet_lease(request_proto)
        return Response(status=204)
