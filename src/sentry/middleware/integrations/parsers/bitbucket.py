from __future__ import annotations

import logging
from typing import Any

from django.http import HttpResponse
from django.http.response import HttpResponseBase

from sentry.constants import ObjectStatus
from sentry.hybridcloud.mailbox import MailboxName
from sentry.hybridcloud.outbox.category import WebhookProviderIdentifier
from sentry.integrations.atlassian_forge.invocation_token import ForgeRequestError
from sentry.integrations.bitbucket.forge.invocation import (
    FORGE_PUSH_MODULE_KEY,
    authenticate_bitbucket_forge_request,
    braced_uuid,
    forge_installation_id,
)
from sentry.integrations.bitbucket.forge.push_endpoint import BitbucketForgePushEndpoint
from sentry.integrations.bitbucket.webhook import BitbucketWebhookEndpoint
from sentry.integrations.middleware.hybrid_cloud.parser import BaseRequestParser
from sentry.integrations.models.integration import Integration
from sentry.integrations.types import IntegrationProviderSlug
from sentry.models.organizationmapping import OrganizationMapping
from sentry.silo.util import WEBHOOK_DELIVERY_SIGNATURE_HEADER, encode_webhook_delivery_signature
from sentry.types.cell import CellResolutionError, get_cell_by_name

logger = logging.getLogger(__name__)


class BitbucketRequestParser(BaseRequestParser):
    provider = IntegrationProviderSlug.BITBUCKET.value
    webhook_identifier = WebhookProviderIdentifier.BITBUCKET

    def get_bitbucket_webhook_response(self) -> HttpResponseBase:
        """
        Used for identifying cells from Bitbucket and Bitbucket Server webhooks
        """
        # The organization is provided in the path, so we can skip inferring organizations
        # from the integration credentials
        organization_id = self.match.kwargs.get("organization_id")
        logging_extra: dict[str, Any] = {"path": self.request.path}
        if not organization_id:
            logger.info("%s.no_organization_id", self.provider, extra=logging_extra)
            return self.get_response_from_control_silo()

        # Shed before the lookups: provider-wide conditions do not need the integration.
        shed_response = self.get_shed_response()
        if shed_response is not None:
            return shed_response

        try:
            mapping: OrganizationMapping = OrganizationMapping.objects.get(
                organization_id=organization_id
            )
        except OrganizationMapping.DoesNotExist as e:
            logging_extra["error"] = str(e)
            logging_extra["organization_id"] = organization_id
            logger.info("%s.no_mapping", self.provider, extra=logging_extra)
            return self.get_response_from_control_silo()

        try:
            cell = get_cell_by_name(mapping.cell_name)
        except CellResolutionError as e:
            logging_extra["error"] = str(e)
            logging_extra["mapping_id"] = mapping.id
            logger.info("%s.no_region", self.provider, extra=logging_extra)
            return self.get_response_from_control_silo()
        return self.get_response_from_webhookpayload(
            cells=[cell], mailbox=MailboxName(self.provider, str(mapping.organization_id))
        )

    def get_forge_push_response(self) -> HttpResponseBase:
        """
        Forge allows 5 seconds for a reply and its invocation token lives for under a
        minute, less than a queued event can wait. So the token is verified here, and the
        event is signed for the cells and queued before replying. The Forge OAuth tokens
        are dropped so they aren't stored with it.
        """
        # Checked first, since verifying the token is the expensive part. Answered with a
        # 202, since Forge retries any other status, multiplying a flood.
        if self.get_shed_response() is not None:
            return HttpResponse(status=202)

        try:
            invocation = authenticate_bitbucket_forge_request(
                self.request, module_key=FORGE_PUSH_MODULE_KEY
            )
        except ForgeRequestError as e:
            return HttpResponse(status=e.status)

        # From the signed token, as the body isn't signed.
        workspace_uuid = braced_uuid(invocation.workspace_id)
        if workspace_uuid is None:
            logger.warning("bitbucket.forge.push.no_workspace")
            return HttpResponse(status=202)

        integration = Integration.objects.get_or_none(
            provider=self.provider, external_id=workspace_uuid, status=ObjectStatus.ACTIVE
        )
        # Only the installation that owns the integration may send it pushes.
        if integration is None or forge_installation_id(integration) != invocation.installation_id:
            return HttpResponse(status=202)
        # A shed aimed at this integration would otherwise get a 429 from the base class.
        if self.get_shed_response(integration_id=integration.id) is not None:
            return HttpResponse(status=202)

        organizations = self.get_organizations_from_integration(integration)
        if not organizations:
            return HttpResponse(status=202)

        signature = encode_webhook_delivery_signature(
            self.request.get_full_path(),
            self.request.headers.get("Authorization", ""),
            self.request.body,
        )
        if signature is None:
            # The cell would reject it unsigned, so have Forge retry instead.
            logger.error("bitbucket.forge.push.unsigned", extra={"integration_id": integration.id})
            return HttpResponse(status=503)

        return self.get_response_from_webhookpayload(
            cells=self.get_cells_from_organizations(organizations),
            # Kept apart from the Connect webhooks' mailboxes, which are named by
            # organization ID.
            mailbox=MailboxName(self.provider, f"forge-{integration.id}"),
            integration_id=integration.id,
            header_overrides={
                "X-Forge-OAuth-System": None,
                "X-Forge-OAuth-User": None,
                # Replaces any copy the caller sent.
                WEBHOOK_DELIVERY_SIGNATURE_HEADER: signature,
            },
        )

    def get_response(self) -> HttpResponseBase:
        if self.view_class == BitbucketWebhookEndpoint:
            return self.get_bitbucket_webhook_response()
        if self.view_class == BitbucketForgePushEndpoint:
            return self.get_forge_push_response()
        return self.get_response_from_control_silo()
