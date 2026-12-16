from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

import sentry_sdk
from django.http import HttpResponse
from django.http.response import HttpResponseBase

from sentry import options
from sentry.constants import ObjectStatus
from sentry.hybridcloud.outbox.category import WebhookProviderIdentifier
from sentry.integrations.atlassian_forge.invocation_token import ForgeRequestError
from sentry.integrations.jira.endpoints import JiraDescriptorEndpoint, JiraSearchEndpoint
from sentry.integrations.jira.forge.invocation_token import authenticate_forge_request
from sentry.integrations.jira.forge.rollout import in_forge_rollout
from sentry.integrations.jira.views import (
    JiraConfigureRedirectView,
    JiraSentryInstallationView,
    JiraSentryIssueDetailsView,
)
from sentry.integrations.jira.views.sentry_issue_details import JiraSentryIssueDetailsControlView
from sentry.integrations.jira.webhooks import (
    JiraForgeConfigureLinkWebhook,
    JiraForgeInstallationWebhook,
    JiraForgeIssuePanelWebhook,
    JiraForgeIssueUpdatedWebhook,
    JiraIssueUpdatedWebhook,
    JiraSentryInstalledWebhook,
    JiraSentryUninstalledWebhook,
)
from sentry.integrations.jira.webhooks.forge_issue_updated import (
    FORGE_ISSUE_UPDATED_MODULE_KEY,
    has_applied_change,
)
from sentry.integrations.middleware.hybrid_cloud.parser import BaseRequestParser
from sentry.integrations.models.integration import Integration
from sentry.integrations.services.integration.model import RpcIntegration
from sentry.integrations.types import IntegrationProviderSlug
from sentry.integrations.utils.atlassian_connect import (
    AtlassianConnectValidationError,
    parse_integration_from_request,
)
from sentry.shared_integrations.exceptions import ApiError
from sentry.silo.util import WEBHOOK_DELIVERY_SIGNATURE_HEADER, encode_webhook_delivery_signature
from sentry.utils import metrics

logger = logging.getLogger(__name__)


def forge_applies_issue_changes(integration: RpcIntegration | Integration) -> bool:
    """
    Whether a Jira integration's inbound issue changes come from Forge events rather
    than the Connect issue-updated webhook. Both feeds ask this, so exactly one of them
    applies each change while a site gets both.

    Forge-only integrations have no Connect webhook. A site that moved from Connect
    switches once it's listed and keyed by its cloud ID, since Forge events can't find
    it before then.
    """
    if not integration.metadata.get("shared_secret"):
        return True
    forge = integration.metadata.get("forge") or {}
    return in_forge_rollout(
        integration.id,
        "jira.forge.issue-events-integration-ids",
        "jira.forge.issue-events-rollout-rate",
    ) and integration.external_id == forge.get("cloud_id")


class JiraRequestParser(BaseRequestParser):
    provider = IntegrationProviderSlug.JIRA.value
    webhook_identifier = WebhookProviderIdentifier.JIRA

    control_classes = [
        JiraDescriptorEndpoint,
        JiraForgeConfigureLinkWebhook,
        JiraForgeInstallationWebhook,
        JiraForgeIssuePanelWebhook,
        JiraSentryInstallationView,
        JiraSentryInstalledWebhook,
        JiraSentryUninstalledWebhook,
        JiraConfigureRedirectView,
        JiraSearchEndpoint,
        JiraSentryIssueDetailsControlView,
    ]

    immediate_response_cell_classes = [JiraSentryIssueDetailsView]
    outbox_response_cell_classes = [JiraIssueUpdatedWebhook]

    def get_integration_from_request(self) -> Integration | None:
        try:
            return parse_integration_from_request(request=self.request, provider=self.provider)
        except AtlassianConnectValidationError as e:
            sentry_sdk.capture_exception(e)
        return None

    def get_response(self) -> HttpResponseBase:
        if self.view_class in self.control_classes:
            return self.get_response_from_control_silo()

        if self.view_class == JiraForgeIssueUpdatedWebhook:
            return self.get_forge_issue_updated_response()

        integration = self.integration_for_request()
        if not integration:
            raise Integration.DoesNotExist()

        cells = self.get_cells_from_organizations()

        if len(cells) == 0:
            return self.get_default_missing_integration_response()

        if self.view_class in self.immediate_response_cell_classes:
            if len(cells) == 1:
                try:
                    return self.get_response_from_cell_silo(cell=cells[0])
                except ApiError as err:
                    sentry_sdk.capture_exception(err)
                    return self.get_response_from_control_silo()
            # TODO(cells): Remove once all installs have migrated to JiraSentryIssueDetailsControlView.
            return JiraSentryIssueDetailsControlView.as_view()(self.request, **self.match.kwargs)

        if self.view_class in self.outbox_response_cell_classes:
            if self.view_class == JiraIssueUpdatedWebhook:
                applies = not forge_applies_issue_changes(integration)
                metrics.incr(
                    "jira.issue_updated.feed",
                    tags={"source": "connect", "applied": str(applies).lower()},
                )
                if not applies:
                    return HttpResponse(status=202)
            return self.get_response_from_webhookpayload(
                cells=cells,
                mailbox=self.get_mailbox(integration, self.get_request_body()),
                integration_id=integration.id,
            )

        return self.get_response_from_control_silo()

    def drop_forge_event(self, reason: str) -> HttpResponse:
        # A 202, since Forge retries any other status up to 4 times, multiplying a flood.
        metrics.incr("jira.forge.issue_updated.dropped", tags={"reason": reason})
        return HttpResponse(status=202)

    def get_forge_issue_updated_response(self) -> HttpResponseBase:
        """The Forge invocation token lives for under a minute, less than a queued event
        can wait, so it's verified here and the queued event is signed for the cell
        instead. The Forge OAuth tokens are dropped so they aren't stored with it.
        """
        # Checked first, since verifying the token is the expensive part.
        if options.get("jira.forge.issue-events-dropped"):
            return self.drop_forge_event("option")
        if self.get_shed_response():
            return self.drop_forge_event("shed")

        try:
            invocation, cloud_id = authenticate_forge_request(
                self.request, module_key=FORGE_ISSUE_UPDATED_MODULE_KEY
            )
        except ForgeRequestError as e:
            return HttpResponse(status=e.status)

        # Forge sends every issue edit, and most change nothing Sentry syncs.
        if not has_applied_change(self.get_request_body()):
            return HttpResponse(status=202)

        # Sites that moved from Connect are found here once they're rekeyed to the cloud ID.
        integration = Integration.objects.get_or_none(
            provider=self.provider, external_id=cloud_id, status=ObjectStatus.ACTIVE
        )
        forge = (integration.metadata.get("forge") or {}) if integration else {}
        # Only the installation that owns the integration may update its issues.
        if integration is None or forge.get("installation_id") != invocation.installation_id:
            return HttpResponse(status=202)
        # A shed aimed at this integration would otherwise get a 429 from the base class.
        if self.get_shed_response(integration_id=integration.id):
            return self.drop_forge_event("shed")
        applies = forge_applies_issue_changes(integration)
        metrics.incr(
            "jira.issue_updated.feed", tags={"source": "forge", "applied": str(applies).lower()}
        )
        if not applies:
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
            logger.error(
                "jira.forge.issue_updated.unsigned", extra={"integration_id": integration.id}
            )
            return HttpResponse(status=503)

        return self.get_response_from_webhookpayload(
            cells=self.get_cells_from_organizations(organizations),
            mailbox=self.get_mailbox(integration, self.get_request_body()),
            integration_id=integration.id,
            header_overrides={
                "X-Forge-OAuth-System": None,
                "X-Forge-OAuth-User": None,
                # Replaces any copy the caller sent.
                WEBHOOK_DELIVERY_SIGNATURE_HEADER: signature,
            },
        )

    def mailbox_bucket_id(self, data: Mapping[str, Any]) -> int | None:
        """The Connect descriptor registers only `jira:issue_updated`, so the issue is
        the only axis a Jira mailbox can be split on.
        """
        return self.bucket_key_at(data, "issue", "id")
