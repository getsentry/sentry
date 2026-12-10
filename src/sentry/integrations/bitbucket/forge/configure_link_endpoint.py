from __future__ import annotations

import logging
from urllib.parse import urlencode

from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import control_silo_endpoint
from sentry.constants import ObjectStatus
from sentry.integrations.atlassian_forge.client import ForgeTokenAuth
from sentry.integrations.atlassian_forge.endpoint import ForgeRemoteEndpoint
from sentry.integrations.bitbucket.client import BitbucketApiClient
from sentry.integrations.bitbucket.forge.invocation import (
    FORGE_SETTINGS_PAGE_MODULE_KEY,
    authenticate_bitbucket_forge_request,
    braced_uuid,
    forge_installation_id,
    is_bitbucket_api_base_url,
)
from sentry.integrations.services.integration import integration_service
from sentry.integrations.types import IntegrationProviderSlug
from sentry.shared_integrations.exceptions import ApiError
from sentry.utils.http import absolute_uri
from sentry.utils.signing import sign

logger = logging.getLogger(__name__)

PERMISSION_CHECK_TIMEOUT = 10

# Sent for invocations with a user in session when the endpoint enables `appUserToken`.
FORGE_USER_TOKEN_HEADER = "X-Forge-OAuth-User"
FORGE_CONFIGURE_LINK_SALT = "sentry-bitbucket-forge-configure"


def build_forge_configure_link(external_id: str) -> str:
    """The link that connects a workspace's Forge integration to a Sentry org. The
    pipeline loads everything else from the integration, so it only names the workspace.
    """
    signed_params = sign(salt=FORGE_CONFIGURE_LINK_SALT, external_id=external_id)
    return f"{absolute_uri('/extensions/bitbucket/link/')}?{urlencode({'signed_params': signed_params})}"


@control_silo_endpoint
class BitbucketForgeConfigureLinkEndpoint(ForgeRemoteEndpoint):
    """
    Called by the Forge app's workspace settings page to get the link that connects the
    workspace to a Sentry organization. Only a workspace admin may get it.
    """

    owner = ApiOwner.CODING_WORKFLOWS
    publish_status = {
        "POST": ApiPublishStatus.PRIVATE,
    }

    def post(self, request: Request) -> Response:
        invocation = authenticate_bitbucket_forge_request(
            request, module_key=FORGE_SETTINGS_PAGE_MODULE_KEY
        )
        if invocation.principal is None:
            return self.respond({"detail": "No user in session"}, status=403)
        workspace_uuid = braced_uuid(invocation.workspace_id)
        if workspace_uuid is None:
            return self.respond({"detail": "Invalid Forge installation context"}, status=400)

        # Asked as the caller, with their own token, so it's their permission that counts.
        user_token = request.headers.get(FORGE_USER_TOKEN_HEADER)
        if not user_token:
            return self.respond({"detail": "Missing Forge user token"}, status=403)
        if not is_bitbucket_api_base_url(invocation.api_base_url):
            return self.respond({"detail": "Invalid Forge API base URL"}, status=400)
        try:
            # Forge waits on this call, so give up on Bitbucket well before it does.
            is_admin = BitbucketApiClient(
                ForgeTokenAuth(user_token),
                base_url=invocation.api_base_url,
                timeout=PERMISSION_CHECK_TIMEOUT,
            ).is_workspace_admin(workspace_uuid)
        except ApiError as e:
            logger.warning(
                "bitbucket.forge.configure_link.permission_check_failed",
                extra={"workspace_uuid": workspace_uuid, "status": e.code},
            )
            return self.respond({"detail": "Unable to check Bitbucket permissions"}, status=502)
        if not is_admin:
            return self.respond({"detail": "Only workspace admins can connect Sentry"}, status=403)

        # The installation task may not have finished yet. Another app on the workspace,
        # or an installation that was replaced, can't get the link.
        integration = integration_service.get_integration(
            provider=IntegrationProviderSlug.BITBUCKET.value,
            external_id=workspace_uuid,
            status=ObjectStatus.ACTIVE,
        )
        if integration is None or forge_installation_id(integration) != invocation.installation_id:
            return self.respond({"detail": "Installation not found"}, status=404)

        return self.respond({"link": build_forge_configure_link(integration.external_id)})
