import logging
from uuid import UUID

from django.http.request import HttpRequest
from django.http.response import HttpResponse
from django.views.decorators.csrf import csrf_exempt
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import Endpoint, control_silo_endpoint
from sentry.integrations.models.integration import Integration
from sentry.integrations.pipeline import ensure_integration
from sentry.integrations.types import IntegrationProviderSlug
from sentry.integrations.utils.atlassian_connect import (
    AtlassianConnectValidationError,
    get_integration_from_jwt,
    get_token,
)
from sentry.shared_integrations.exceptions import ApiError

from .client import BitbucketApiClient, BitbucketConnectAuth
from .integration import BitbucketIntegrationProvider

logger = logging.getLogger("sentry.webhooks")


@control_silo_endpoint
class BitbucketInstalledEndpoint(Endpoint):
    owner = ApiOwner.CODING_WORKFLOWS
    publish_status = {
        "POST": ApiPublishStatus.PRIVATE,
    }
    authentication_classes = ()
    permission_classes = ()

    @csrf_exempt
    def dispatch(self, request: HttpRequest, *args: object, **kwargs: object) -> HttpResponse:
        return super().dispatch(request, *args, **kwargs)

    def post(self, request: Request, *args: object, **kwargs: object) -> Response:
        state = request.data
        if not state:
            return self.respond(status=400)

        client_key = state.get("clientKey")
        if not client_key:
            return self.respond(status=400)

        existing = Integration.objects.get_or_none(
            provider=IntegrationProviderSlug.BITBUCKET.value,
            external_id=client_key,
        )

        if existing:
            try:
                token = get_token(request)
                rpc_integration = get_integration_from_jwt(
                    token=token,
                    path=request.path,
                    provider=IntegrationProviderSlug.BITBUCKET.value,
                    query_params=request.GET,
                    method="POST",
                )
            except AtlassianConnectValidationError:
                return self.respond(status=401)

            if rpc_integration.external_id != client_key:
                return self.respond(status=403)

        workspace_uuid = None
        if not existing:
            try:
                workspace_uuid = f"{{{UUID(state['principal']['uuid'])}}}"
            except (KeyError, TypeError, ValueError):
                return self.respond(status=400)

        data = BitbucketIntegrationProvider().build_integration(state)
        if not existing:
            pending_integration = Integration(
                provider=IntegrationProviderSlug.BITBUCKET.value,
                external_id=client_key,
                name=data.get("name", client_key),
                metadata=data.get("metadata", {}),
            )
            assert workspace_uuid is not None
            try:
                BitbucketApiClient(
                    BitbucketConnectAuth.for_integration(pending_integration)
                ).get_workspace_hooks(workspace_uuid)
            except ApiError as error:
                if error.code is not None and 400 <= error.code < 500 and error.code != 429:
                    logger.warning(
                        "bitbucket.installed.invalid-credentials",
                        extra={"status_code": error.code},
                    )
                    return self.respond(status=401)
                raise

        ensure_integration(
            IntegrationProviderSlug.BITBUCKET.value,
            data,
            overwrite_existing_integration=bool(existing),
        )

        return self.respond()
