from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import control_silo_endpoint
from sentry.integrations.atlassian_forge.endpoint import ForgeRemoteEndpoint
from sentry.integrations.atlassian_forge.installation import (
    encrypt_installation_payload,
    record_forge_uninstall,
    system_token_expiry,
)
from sentry.integrations.bitbucket.forge.invocation import (
    FORGE_INSTALLATION_MODULE_KEYS,
    FORGE_PRE_UNINSTALL_MODULE_KEY,
    authenticate_bitbucket_forge_request,
    installation_workspace_uuid,
    is_bitbucket_api_base_url,
)
from sentry.integrations.bitbucket.tasks import sync_forge_installation
from sentry.integrations.types import IntegrationProviderSlug

logger = logging.getLogger(__name__)


class BitbucketForgeInstallationSerializer(serializers.Serializer):
    # `context` is the workspace's ARI, which lifecycle events send. Other fields are
    # ignored. It's added here because DRF reserves Serializer.context.
    def get_fields(self) -> dict[str, serializers.Field[Any, Any, Any, Any]]:
        return {**super().get_fields(), "context": serializers.CharField(required=False)}


@control_silo_endpoint
class BitbucketForgeInstallationEndpoint(ForgeRemoteEndpoint):
    """
    Called by the Bitbucket Forge app's install and upgrade lifecycle events and by its
    hourly scheduled trigger. Every call carries a fresh system token, which is the only
    way a Forge remote receives one. Also called by the `preUninstall` module as the app
    is uninstalled.

    The integration is created without an organization; a workspace admin links it to one
    from the app's settings page.
    """

    owner = ApiOwner.CODING_WORKFLOWS
    publish_status = {
        "POST": ApiPublishStatus.PRIVATE,
    }

    @extend_schema(request=BitbucketForgeInstallationSerializer)
    def post(self, request: Request) -> Response:
        invocation = authenticate_bitbucket_forge_request(request)
        if invocation.module_key not in FORGE_INSTALLATION_MODULE_KEYS:
            return self.respond({"detail": "Invalid Forge module"}, status=403)

        serializer = BitbucketForgeInstallationSerializer(data=request.data)
        body = serializer.validated_data if serializer.is_valid() else {}
        workspace_uuid = installation_workspace_uuid(invocation, body)
        if workspace_uuid is None:
            # Field names only, to learn where Forge puts the workspace on this call.
            raw_keys = sorted(request.data) if isinstance(request.data, Mapping) else []
            logger.warning(
                "bitbucket.forge.installation.no_workspace",
                extra={"module_key": invocation.module_key, "body_keys": raw_keys},
            )
            return self.respond({"detail": "Invalid Forge installation context"}, status=400)

        if invocation.module_key == FORGE_PRE_UNINSTALL_MODULE_KEY:
            record_forge_uninstall(
                provider=IntegrationProviderSlug.BITBUCKET.value,
                external_id=workspace_uuid,
                installation_id=invocation.installation_id,
            )
            return self.respond(status=202)

        # The system token is sent to apiBaseUrl, so it must be Bitbucket's API.
        if not is_bitbucket_api_base_url(invocation.api_base_url):
            return self.respond({"detail": "Invalid Forge API base URL"}, status=400)
        system_token = request.headers.get("X-Forge-OAuth-System")
        if not system_token:
            return self.respond({"detail": "Missing Forge system token"}, status=400)

        key_id, encrypted_payload = encrypt_installation_payload(
            {
                "app_id": invocation.app_id,
                "installation_id": invocation.installation_id,
                "workspace_uuid": workspace_uuid,
                "api_base_url": invocation.api_base_url,
                "system_token": system_token,
                "system_token_expires_at": system_token_expiry(),
            }
        )
        sync_forge_installation.delay(key_id=key_id, encrypted_payload=encrypted_payload)
        return self.respond(status=202)
