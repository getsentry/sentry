from __future__ import annotations

from drf_spectacular.utils import extend_schema
from rest_framework.exceptions import PermissionDenied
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
    RESPONSE_TOO_MANY_REQUESTS,
    RESPONSE_UNAUTHORIZED,
)
from sentry.apidocs.parameters import GlobalParams
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.auth.principal import acting_user_id
from sentry.models.organization import Organization
from sentry.seer.seer_setup import has_seer_access_with_detail
from sentry.telemetry_classifiers.compile import compile_classifier, save_compiled_classifier
from sentry.telemetry_classifiers.endpoints.organization_telemetry_classifiers import (
    TelemetryClassifierPermission,
)
from sentry.telemetry_classifiers.serializers import (
    CompileClassifierRequestSerializer,
    CompileClassifierResponse,
)


@cell_silo_endpoint
@extend_schema(tags=["Seer"])
class OrganizationTelemetryClassifierCompileEndpoint(OrganizationEndpoint):
    owner = ApiOwner.AGENT_TRACING
    publish_status = {
        "POST": ApiPublishStatus.PRIVATE,
    }
    permission_classes = (TelemetryClassifierPermission,)

    @extend_schema(
        operation_id="Compile a Custom Telemetry Classifier",
        parameters=[GlobalParams.ORG_ID_OR_SLUG],
        request=CompileClassifierRequestSerializer,
        responses={
            200: inline_sentry_response_serializer(
                "CompileTelemetryClassifierResponse", CompileClassifierResponse
            ),
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
            429: RESPONSE_TOO_MANY_REQUESTS,
        },
    )
    def post(
        self, request: Request, organization: Organization
    ) -> Response[CompileClassifierResponse]:
        """
        Check a custom prompt and turn it into a classifier that can be previewed and created.
        """
        if not features.has("organizations:classifiers-custom", organization, actor=request.user):
            return self.respond(status=404)

        has_access, detail = has_seer_access_with_detail(organization)
        if not has_access:
            raise PermissionDenied(detail)

        serializer = CompileClassifierRequestSerializer(
            data=request.data,
            context={"organization": organization, "access": request.access, "request": request},
        )
        serializer.is_valid(raise_exception=True)
        project = serializer.validated_data["project"]

        compiled = compile_classifier(
            serializer.validated_data["natural_language_prompt"],
            serializer.validated_data["dataset"],
            project,
            acting_user_id(request.user),
        )
        response: CompileClassifierResponse = {
            "compileId": save_compiled_classifier(compiled, project),
            "outputType": compiled.compiled_prompt.output_type,
            "name": compiled.name,
            "resultAttribute": compiled.result_attribute,
        }
        return self.respond(response)
