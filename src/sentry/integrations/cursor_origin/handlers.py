from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from typing import Any

from sentry.constants import ObjectStatus
from sentry.integrations.cursor_origin.constants import CURSOR_ORIGIN_WEB_BASE_URL
from sentry.integrations.cursor_origin.webhook_types import InstallationEvent
from sentry.integrations.services.integration import integration_service
from sentry.integrations.services.integration.model import (
    RpcIntegration,
    RpcOrganizationIntegration,
)
from sentry.integrations.services.repository import repository_service
from sentry.integrations.source_code_management.repo_sync_status import (
    RepoSyncTrigger,
    record_sync_requested,
)
from sentry.integrations.source_code_management.sync_repos import sync_repos_for_org
from sentry.integrations.types import IntegrationProviderSlug
from sentry.integrations.utils.metrics import IntegrationWebhookEventType

logger = logging.getLogger("sentry.integrations.cursor_origin")

PROVIDER = IntegrationProviderSlug.CURSOR_ORIGIN.value


class WebhookEventHandler:
    """An Origin event type, handled by the silo that owns its writes.

    The endpoint resolves the delivery's installation, so every handler is given the
    integration and its organizations rather than reading them out of the envelope.
    """

    EVENT_TYPE: IntegrationWebhookEventType

    def __init__(self, event_type: str) -> None:
        self.event_type = event_type

    def __call__(
        self,
        payload: Mapping[str, Any],
        delivery_id: str,
        integration: RpcIntegration,
        org_integrations: Sequence[RpcOrganizationIntegration],
    ) -> None:
        raise NotImplementedError


class InstallationEventHandler(WebhookEventHandler):
    EVENT_TYPE = IntegrationWebhookEventType.INSTALLATION


def _sync_repositories(
    org_integrations: Sequence[RpcOrganizationIntegration], delivery_id: str
) -> None:
    for org_integration in org_integrations:
        logger.info(
            "cursor_origin.webhook.syncing_repositories",
            extra={"delivery_id": delivery_id, "organization_id": org_integration.organization_id},
        )
        record_sync_requested(
            org_integration.organization_id,
            org_integration.integration_id,
            RepoSyncTrigger.WEBHOOK,
        )
        sync_repos_for_org.apply_async(
            kwargs={"organization_integration_id": org_integration.id, "track_status": True}
        )


def _rename_owner_repositories(
    previous_slug: str,
    slug: str,
    integration_id: int,
    org_integrations: Sequence[RpcOrganizationIntegration],
    delivery_id: str,
) -> None:
    """Rewrite the owner prefix on every repository of a renamed owner."""
    prefix = f"{previous_slug}/"
    for org_integration in org_integrations:
        updates = []
        for repo in repository_service.get_repositories(
            organization_id=org_integration.organization_id,
            integration_id=integration_id,
            providers=[f"integrations:{PROVIDER}"],
        ):
            if not repo.name.startswith(prefix):
                continue
            full_name = f"{slug}/{repo.name[len(prefix) :]}"
            repo.name = full_name
            repo.url = f"{CURSOR_ORIGIN_WEB_BASE_URL}/{full_name}"
            repo.config = {**repo.config, "name": full_name}
            updates.append(repo)

        if not updates:
            continue

        logger.info(
            "cursor_origin.repository.owner_renamed",
            extra={
                "delivery_id": delivery_id,
                "organization_id": org_integration.organization_id,
                "previous_slug": previous_slug,
                "slug": slug,
                "repositories": len(updates),
            },
        )
        repository_service.update_repositories(
            organization_id=org_integration.organization_id, updates=updates
        )


class InstallationRemovedHandler(InstallationEventHandler):
    """Uninstalled or suspended on Origin's side"""

    def __call__(
        self,
        payload: Mapping[str, Any],
        delivery_id: str,
        integration: RpcIntegration,
        org_integrations: Sequence[RpcOrganizationIntegration],
    ) -> None:
        logger.info(
            "cursor_origin.webhook.disabling_integration",
            extra={
                "delivery_id": delivery_id,
                "integration_id": integration.id,
                "organization_ids": [oi.organization_id for oi in org_integrations],
            },
        )
        integration_service.update_integration(
            integration_id=integration.id, status=ObjectStatus.DISABLED
        )
        for org_integration in org_integrations:
            repository_service.disable_repositories_for_integration(
                organization_id=org_integration.organization_id,
                integration_id=integration.id,
                provider=f"integrations:{PROVIDER}",
            )


class InstallationRestoredHandler(InstallationEventHandler):
    """Unsuspended on Origin's side"""

    def __call__(
        self,
        payload: Mapping[str, Any],
        delivery_id: str,
        integration: RpcIntegration,
        org_integrations: Sequence[RpcOrganizationIntegration],
    ) -> None:
        logger.info(
            "cursor_origin.webhook.restoring_integration",
            extra={"delivery_id": delivery_id, "integration_id": integration.id},
        )
        integration_service.update_integration(
            integration_id=integration.id, status=ObjectStatus.ACTIVE
        )
        _sync_repositories(org_integrations, delivery_id)


class InstallationUpdatedHandler(InstallationEventHandler):
    """Scopes, repository selection or the owner slug changed."""

    def __call__(
        self,
        payload: Mapping[str, Any],
        delivery_id: str,
        integration: RpcIntegration,
        org_integrations: Sequence[RpcOrganizationIntegration],
    ) -> None:
        installation = InstallationEvent.from_payload(payload).installation
        slug = installation.target.slug
        changed: dict[str, Any] = {
            "installation_id": integration.external_id,
            "target": installation.target.dict(exclude_none=True),
            "scopes": installation.scopes,
            "repo_selection_mode": installation.repo_selection_mode,
            "domain_name": f"{CURSOR_ORIGIN_WEB_BASE_URL}/{slug}",
        }

        # `update_integration` replaces metadata rather than merging it, which would
        # drop the cached access token.
        stored = integration_service.get_integration(integration_id=integration.id)
        assert stored is not None
        metadata = {**stored.metadata, **changed}
        previous_slug = stored.name

        if slug != previous_slug:
            _rename_owner_repositories(
                previous_slug, slug, integration.id, org_integrations, delivery_id
            )

        logger.info(
            "cursor_origin.webhook.updating_integration",
            extra={"delivery_id": delivery_id, "integration_id": integration.id},
        )
        integration_service.update_integration(
            integration_id=integration.id, name=slug, metadata=metadata
        )
        _sync_repositories(org_integrations, delivery_id)
