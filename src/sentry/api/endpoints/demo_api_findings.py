from __future__ import annotations

from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import OrganizationEndpoint
from sentry.api.serializers.rest_framework.demo_api_findings import DemoPaginationSerializer
from sentry.apidocs.constants import RESPONSE_NO_CONTENT
from sentry.models.organization import Organization


class DemoApiFindingsSerializer(serializers.Serializer):
    name = serializers.CharField()


@cell_silo_endpoint
class DemoApiFindingsEndpoint(OrganizationEndpoint):
    owner = ApiOwner.UNOWNED
    publish_status = {"GET": ApiPublishStatus.PUBLIC, "POST": ApiPublishStatus.PUBLIC}

    @extend_schema(
        operation_id="List Demo API Findings",
        parameters=[DemoPaginationSerializer],
        responses={204: RESPONSE_NO_CONTENT},
    )
    def get(self, request: Request, organization: Organization) -> Response[None]:
        serializer = DemoPaginationSerializer(data=request.GET)
        serializer.is_valid(raise_exception=True)
        return Response(status=204, headers={"X-Demo-Cursor": serializer.validated_data["cursor"]})

    @extend_schema(
        operation_id="Create a Demo API Finding",
        request=DemoApiFindingsSerializer,
        responses={204: RESPONSE_NO_CONTENT},
    )
    def post(self, request: Request, organization: Organization) -> Response[None]:
        serializer = DemoApiFindingsSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(status=204)
