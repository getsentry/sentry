import msgspec
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response

from sentry import audit_log, features
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.project_key import ProjectKeyEndpoint
from sentry.api.inputs import InputValidationError, parse_input
from sentry.api.serializers import serialize
from sentry.api.serializers.models.project_key import (
    ProjectKeySerializer,
    ProjectKeySerializerResponse,
)
from sentry.api.serializers.project_key_inputs import (
    DynamicSdkLoaderOptionsInput,
    ProjectKeyUpdateInput,
    RateLimitInput,
    normalize_project_key_update_input,
)
from sentry.apidocs.constants import (
    RESPONSE_BAD_REQUEST,
    RESPONSE_FORBIDDEN,
    RESPONSE_NO_CONTENT,
    RESPONSE_NOT_FOUND,
)
from sentry.apidocs.examples.project_examples import ProjectExamples
from sentry.apidocs.parameters import GlobalParams, ProjectParams
from sentry.apidocs.response_types import ValidationErrorResponse
from sentry.models.project import Project
from sentry.models.projectkey import ProjectKey, ProjectKeyStatus


@extend_schema(tags=["Projects"])
@cell_silo_endpoint
class ProjectKeyDetailsEndpoint(ProjectKeyEndpoint):
    publish_status = {
        "DELETE": ApiPublishStatus.PUBLIC,
        "GET": ApiPublishStatus.PUBLIC,
        "PUT": ApiPublishStatus.PUBLIC,
    }
    idempotent_methods = frozenset()

    @extend_schema(
        operation_id="getProjectKey",
        summary="Retrieve a Client Key",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.PROJECT_ID_OR_SLUG,
            ProjectParams.key_id("The ID of the client key"),
        ],
        request=None,
        responses={
            200: ProjectKeySerializer,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=ProjectExamples.CLIENT_KEY_RESPONSE,
    )
    def get(
        self, request: Request, project_key: ProjectKey, **kwargs: object
    ) -> Response[ProjectKeySerializerResponse]:
        """
        Return a client key bound to a project.
        """
        body: ProjectKeySerializerResponse = serialize(project_key, request.user, request=request)
        return Response(body, status=200)

    @extend_schema(
        operation_id="updateProjectKey",
        summary="Update a Client Key",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.PROJECT_ID_OR_SLUG,
            ProjectParams.key_id("The ID of the key to update."),
        ],
        request=ProjectKeyUpdateInput,
        responses={
            200: ProjectKeySerializer,
            400: RESPONSE_BAD_REQUEST,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=ProjectExamples.CLIENT_KEY_RESPONSE,
    )
    def put(
        self, request: Request, project_key: ProjectKey, project: Project, **kwargs: object
    ) -> Response[ProjectKeySerializerResponse] | Response[ValidationErrorResponse]:
        """
        Update various settings for a client key.
        """
        try:
            payload = normalize_project_key_update_input(
                parse_input(request.data, ProjectKeyUpdateInput, strict=False)
            )
        except InputValidationError as error:
            return Response(error.errors, status=status.HTTP_400_BAD_REQUEST)

        if payload.name:
            project_key.label = payload.name
        if not project_key.data:
            project_key.data = {}
        if not isinstance(payload.browser_sdk_version, msgspec.UnsetType):
            project_key.data["browserSdkVersion"] = payload.browser_sdk_version

        options = (
            payload.dynamic_sdk_loader_options.to_options()
            if isinstance(payload.dynamic_sdk_loader_options, DynamicSdkLoaderOptionsInput)
            else {}
        )
        if options:
            if project_key.data.get("dynamicSdkLoaderOptions"):
                project_key.data["dynamicSdkLoaderOptions"].update(options)
            else:
                project_key.data["dynamicSdkLoaderOptions"] = options

        if payload.is_active is True:
            project_key.status = ProjectKeyStatus.ACTIVE
        elif payload.is_active is False:
            project_key.status = ProjectKeyStatus.INACTIVE

        if features.has("projects:rate-limits", project):
            prev_rate_limit_count = project_key.rate_limit_count
            prev_rate_limit_window = project_key.rate_limit_window
            if payload.rate_limit is None:
                project_key.rate_limit_count = None
                project_key.rate_limit_window = None
            elif isinstance(payload.rate_limit, RateLimitInput):
                normalized = payload.rate_limit.normalized()
                if normalized is not None:
                    count, window = normalized
                    if count is None or window is None:
                        project_key.rate_limit_count = None
                        project_key.rate_limit_window = None
                    else:
                        project_key.rate_limit_count = count
                        project_key.rate_limit_window = window

        project_key.save()

        data = project_key.get_audit_log_data()
        if features.has("projects:rate-limits", project):
            if prev_rate_limit_count != project_key.rate_limit_count:
                data["prev_rate_limit_count"] = prev_rate_limit_count
            if prev_rate_limit_window != project_key.rate_limit_window:
                data["prev_rate_limit_window"] = prev_rate_limit_window

        self.create_audit_entry(
            request=request,
            organization=project.organization,
            target_object=project_key.id,
            event=audit_log.get_event_id("PROJECTKEY_EDIT"),
            data=data,
        )

        body: ProjectKeySerializerResponse = serialize(project_key, request.user, request=request)
        return Response(body, status=200)

    @extend_schema(
        operation_id="deleteProjectKey",
        summary="Delete a Client Key",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.PROJECT_ID_OR_SLUG,
            ProjectParams.key_id("The ID of the key to delete."),
        ],
        responses={
            204: RESPONSE_NO_CONTENT,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=None,
    )
    def delete(
        self, request: Request, project_key: ProjectKey, project: Project, **kwargs: object
    ) -> Response[None]:
        """
        Delete a client key for a given project.
        """
        self.create_audit_entry(
            request=request,
            organization=project.organization,
            target_object=project_key.id,
            event=audit_log.get_event_id("PROJECTKEY_REMOVE"),
            data=project_key.get_audit_log_data(),
        )

        project_key.delete()

        return Response(status=204)
