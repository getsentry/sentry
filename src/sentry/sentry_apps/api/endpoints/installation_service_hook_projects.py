from typing import Annotated

import msgspec
from drf_spectacular.utils import extend_schema
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import control_silo_endpoint
from sentry.api.inputs import InputValidationError, parse_input
from sentry.api.serializers.base import serialize
from sentry.auth.services.auth.model import AuthenticationContext
from sentry.sentry_apps.api.bases.sentryapps import SentryAppInstallationBaseEndpoint
from sentry.sentry_apps.api.serializers.servicehookproject import ServiceHookProjectSerializer
from sentry.sentry_apps.services.app.model import RpcSentryAppInstallation
from sentry.sentry_apps.services.cell import sentry_app_cell_service
from sentry.users.services.user.serial import serialize_generic_user


class ServiceHookProjectsInput(msgspec.Struct):
    projects: Annotated[list[int | str], msgspec.Meta(min_length=1)]


@control_silo_endpoint
class SentryAppInstallationServiceHookProjectsEndpoint(SentryAppInstallationBaseEndpoint):
    owner = ApiOwner.INTEGRATION_PLATFORM
    publish_status = {
        "GET": ApiPublishStatus.PRIVATE,
        "POST": ApiPublishStatus.PRIVATE,
        "DELETE": ApiPublishStatus.PRIVATE,
    }

    def _get_auth_context(self, request: Request) -> AuthenticationContext:
        return AuthenticationContext(
            auth=getattr(request, "auth", None),
            user=serialize_generic_user(request.user),
        )

    def get(self, request: Request, installation: RpcSentryAppInstallation) -> Response:
        result = sentry_app_cell_service.get_service_hook_projects(
            organization_id=installation.organization_id,
            installation=installation,
            auth_context=self._get_auth_context(request),
        )
        if result.error:
            return self.respond_rpc_sentry_app_error(result.error)

        return Response(
            serialize(
                result.service_hook_projects,
                request.user,
                access=request.access,
                serializer=ServiceHookProjectSerializer(),
            )
        )

    """
        POST will replace all existing project filters with the new set.
    """

    @extend_schema(request=ServiceHookProjectsInput)
    def post(self, request: Request, installation: RpcSentryAppInstallation) -> Response:
        try:
            payload = parse_input(request.data, ServiceHookProjectsInput)
        except InputValidationError as error:
            return Response(error.errors, status=400)

        result = sentry_app_cell_service.set_service_hook_projects(
            organization_id=installation.organization_id,
            installation=installation,
            project_identifiers=payload.projects,
            auth_context=self._get_auth_context(request),
        )

        if result.error:
            return self.respond_rpc_sentry_app_error(result.error)

        return Response(
            serialize(
                result.service_hook_projects,
                request.user,
                access=request.access,
                serializer=ServiceHookProjectSerializer(),
            )
        )

    def delete(self, request: Request, installation: RpcSentryAppInstallation) -> Response:
        result = sentry_app_cell_service.delete_service_hook_projects(
            organization_id=installation.organization_id,
            installation=installation,
            auth_context=self._get_auth_context(request),
        )

        if result.error:
            return self.respond_rpc_sentry_app_error(result.error)

        return Response(status=204)
