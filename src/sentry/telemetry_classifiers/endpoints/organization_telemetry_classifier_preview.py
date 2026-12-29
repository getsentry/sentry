from __future__ import annotations

from drf_spectacular.utils import extend_schema
from rest_framework.request import Request
from rest_framework.response import Response

from sentry import features
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import OrganizationEndpoint
from sentry.apidocs.constants import (
    RESPONSE_BAD_REQUEST,
    RESPONSE_FORBIDDEN,
    RESPONSE_NOT_FOUND,
    RESPONSE_UNAUTHORIZED,
)
from sentry.apidocs.parameters import GlobalParams
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.models.organization import Organization
from sentry.telemetry_classifiers.endpoints.organization_telemetry_classifiers import (
    TelemetryClassifierPermission,
)
from sentry.telemetry_classifiers.preview import ClassifierPreviewResponse, preview_classifier
from sentry.telemetry_classifiers.serializers import PreviewClassifierRequestSerializer


@cell_silo_endpoint
@extend_schema(tags=["Seer"])
class OrganizationTelemetryClassifierPreviewEndpoint(OrganizationEndpoint):
    owner = ApiOwner.AGENT_TRACING
    publish_status = {
        "POST": ApiPublishStatus.PRIVATE,
    }
    permission_classes = (TelemetryClassifierPermission,)

    @extend_schema(
        operation_id="Preview a Telemetry Classifier",
        parameters=[GlobalParams.ORG_ID_OR_SLUG],
        request=PreviewClassifierRequestSerializer,
        responses={
            200: inline_sentry_response_serializer(
                "PreviewTelemetryClassifierResponse", ClassifierPreviewResponse
            ),
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
    )
    def post(
        self, request: Request, organization: Organization
    ) -> Response[ClassifierPreviewResponse]:
        """
        Show which conversations a classifier would match, without creating it.
        """
        if not features.has("organizations:classifiers-ui", organization, actor=request.user):
            return self.respond(status=404)

        serializer = PreviewClassifierRequestSerializer(
            data=request.data,
            context={"organization": organization, "access": request.access, "request": request},
        )
        serializer.is_valid(raise_exception=True)

        return self.respond(preview_classifier(serializer.validated_data["project"]))
