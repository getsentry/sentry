from __future__ import annotations

import logging

from taskbroker_client.retry import Retry

from sentry.integrations.atlassian_forge.client import ForgeTokenAuth
from sentry.integrations.atlassian_forge.installation import (
    FORGE_INSTALLATION_PAYLOAD_TTL,
    decrypt_installation_payload,
    report_stale_forge_tokens,
    store_forge_installation,
    was_uninstalled_after,
)
from sentry.integrations.bitbucket.client import BitbucketApiClient
from sentry.integrations.models.integration import Integration
from sentry.integrations.types import IntegrationProviderSlug
from sentry.shared_integrations.exceptions import ApiError
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import integrations_control_tasks

logger = logging.getLogger(__name__)

PROVIDER = IntegrationProviderSlug.BITBUCKET.value


@instrumented_task(
    name="sentry.integrations.bitbucket.tasks.sync_forge_installation",
    namespace=integrations_control_tasks,
    # Atlassian grants an installation's API access a little after the install event.
    retry=Retry(times=5, delay=60, on=(ApiError,)),
    expires=FORGE_INSTALLATION_PAYLOAD_TTL,
    silo_mode=SiloMode.CONTROL,
)
def sync_forge_installation(key_id: str, encrypted_payload: str) -> None:
    """Record a workspace's Forge installation and system token on its integration,
    creating the integration on the first install."""
    payload = decrypt_installation_payload(key_id, encrypted_payload)
    workspace_uuid = payload["workspace_uuid"]
    if was_uninstalled_after(
        PROVIDER, payload["installation_id"], payload["system_token_expires_at"]
    ):
        return

    # Forge integrations are keyed by workspace UUID. Connect ones are keyed by the
    # Connect clientKey, so a workspace that has both gets a separate Forge integration.
    integration = Integration.objects.get_or_none(provider=PROVIDER, external_id=workspace_uuid)
    if integration is None:
        workspace = BitbucketApiClient(
            ForgeTokenAuth(payload["system_token"]), base_url=payload["api_base_url"]
        ).get_workspace(workspace_uuid)
        slug = workspace["slug"]
        integration, _ = Integration.objects.get_or_create(
            provider=PROVIDER,
            external_id=workspace_uuid,
            defaults={
                "name": slug,
                "metadata": {
                    "domain_name": f"bitbucket.org/{slug}",
                    "icon": ((workspace.get("links") or {}).get("avatar") or {}).get("href"),
                    "uuid": workspace_uuid,
                    "type": "team",
                },
            },
        )

    store_forge_installation(
        integration,
        provider=PROVIDER,
        forge={
            "workspace_uuid": workspace_uuid,
            "installation_id": payload["installation_id"],
            "api_base_url": payload["api_base_url"],
            "system_token": payload["system_token"],
            "system_token_expires_at": payload["system_token_expires_at"],
        },
        identity_key="workspace_uuid",
    )


@instrumented_task(
    name="sentry.integrations.bitbucket.tasks.find_stale_forge_tokens",
    namespace=integrations_control_tasks,
    silo_mode=SiloMode.CONTROL,
    processing_deadline_duration=15 * 60,
)
def find_stale_forge_tokens() -> None:
    """Reports Bitbucket integrations whose Forge installation stopped refreshing its
    token, most likely because the app was uninstalled."""
    report_stale_forge_tokens(PROVIDER)
