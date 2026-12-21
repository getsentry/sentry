from __future__ import annotations

import logging
from urllib.parse import urlencode

from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import control_silo_endpoint
from sentry.api.serializers.rest_framework.base import CamelSnakeSerializer
from sentry.constants import ObjectStatus
from sentry.hybridcloud.services.organization_mapping import organization_mapping_service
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
from sentry.models.organization import OrganizationStatus
from sentry.organizations.absolute_url import has_customer_domain, organization_absolute_url
from sentry.shared_integrations.exceptions import ApiError
from sentry.utils.signing import sign

logger = logging.getLogger(__name__)

PERMISSION_CHECK_TIMEOUT = 10

# Sent for invocations with a user in session when the endpoint enables `appUserToken`.
FORGE_USER_TOKEN_HEADER = "X-Forge-OAuth-User"
FORGE_CONFIGURE_LINK_SALT = "sentry-bitbucket-forge-configure"


def build_forge_configure_link(external_id: str, organization_id: int, org_slug: str) -> str:
    """The link that connects a workspace's Forge integration to one Sentry org. The
    pipeline loads everything else from the integration, so it only names the workspace
    and the organization, and it only works in that organization.

    The link page reads the organization's slug from `organization`, so it opens the
    confirm step in that organization without asking for one. The slug isn't signed:
    the pipeline only links the organization in `signed_params`.
    """
    signed_params = sign(
        salt=FORGE_CONFIGURE_LINK_SALT,
        external_id=external_id,
        organization_id=organization_id,
    )
    return organization_absolute_url(
        has_customer_domain=has_customer_domain(),
        slug=org_slug,
        path="/extensions/bitbucket/link/",
        query=urlencode({"signed_params": signed_params, "organization": org_slug}),
    )


class BitbucketForgeConfigureLinkSerializer(CamelSnakeSerializer[dict[str, str]]):
    organization_slug = serializers.CharField(required=True, max_length=50)


@control_silo_endpoint
class BitbucketForgeConfigureLinkEndpoint(ForgeRemoteEndpoint):
    """
    Called by the Forge app's workspace settings page to get the link that connects the
    workspace to a Sentry organization. Only a workspace admin may get it.

    The admin chooses the organization in the Forge app, and the link only works for it.
    The Sentry user who opens it must still be allowed to add integrations to that
    organization.
    """

    owner = ApiOwner.CODING_WORKFLOWS
    publish_status = {
        "POST": ApiPublishStatus.PRIVATE,
    }

    @extend_schema(request=BitbucketForgeConfigureLinkSerializer)
    def post(self, request: Request) -> Response:
        invocation = authenticate_bitbucket_forge_request(
            request, module_key=FORGE_SETTINGS_PAGE_MODULE_KEY
        )
        if invocation.principal is None:
            return self.respond({"detail": "No user in session"}, status=403)
        workspace_uuid = braced_uuid(invocation.workspace_id)
        if workspace_uuid is None:
            return self.respond({"detail": "Invalid Forge installation context"}, status=400)
        serializer = BitbucketForgeConfigureLinkSerializer(data=request.data)
        if not serializer.is_valid():
            return self.respond({"detail": "Enter a Sentry organization slug"}, status=400)
        org_slug = serializer.validated_data["organization_slug"].strip().lower()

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

        organization = organization_mapping_service.get_by_slug(slug=org_slug)
        if organization is None or organization.status != OrganizationStatus.ACTIVE:
            return self.respond({"detail": "Sentry organization not found"}, status=404)

        return self.respond(
            {
                "link": build_forge_configure_link(
                    integration.external_id, organization.id, organization.slug
                ),
                # Only what the viewer typed: the workspace admin may not be a member
                # of the organization.
                "organization": {"slug": organization.slug},
            }
        )
