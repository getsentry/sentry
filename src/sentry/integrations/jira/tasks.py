import logging

from taskbroker_client.retry import Retry

from sentry import options
from sentry.integrations.atlassian_forge.installation import (
    FORGE_INSTALLATION_PAYLOAD_TTL,
    decrypt_installation_payload,
    report_stale_forge_tokens,
    store_forge_installation,
    was_uninstalled_after,
)
from sentry.integrations.atlassian_forge.installation import (
    record_forge_uninstall as record_atlassian_forge_uninstall,
)
from sentry.integrations.jira.forge.client import ForgeInstallationClient
from sentry.integrations.models.integration import Integration
from sentry.shared_integrations.exceptions import ApiError, IntegrationError
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import integrations_control_tasks

logger = logging.getLogger(__name__)


@instrumented_task(
    name="sentry.integrations.jira.tasks.sync_metadata",
    namespace=integrations_control_tasks,
    retry=Retry(times=5, delay=20, on=(IntegrationError,), ignore=(Integration.DoesNotExist,)),
    silo_mode=SiloMode.CONTROL,
    silenced_exceptions=(Integration.DoesNotExist,),
)
def sync_metadata(integration_id: int) -> None:
    from sentry.integrations.jira.integration import JiraIntegration
    from sentry.integrations.jira_server.integration import JiraServerIntegration

    integration = Integration.objects.get(id=integration_id)
    org_install = integration.organizationintegration_set.first()  # noqa: S035
    if not org_install:
        return
    installation = integration.get_installation(org_install.organization_id)
    assert isinstance(installation, (JiraIntegration, JiraServerIntegration)), installation
    installation.sync_metadata()


@instrumented_task(
    name="sentry.integrations.jira.tasks.sync_forge_installation",
    namespace=integrations_control_tasks,
    # Jira can take a few minutes after an install to grant the app API access, and the
    # Connect `installed` callback that creates the integration can arrive after Forge's.
    retry=Retry(times=5, delay=60, on=(ApiError, Integration.DoesNotExist)),
    expires=FORGE_INSTALLATION_PAYLOAD_TTL,
    silo_mode=SiloMode.CONTROL,
)
def sync_forge_installation(key_id: str, encrypted_payload: str) -> None:
    """Record a site's Forge installation and system token on its Jira integration."""
    payload = decrypt_installation_payload(key_id, encrypted_payload)
    cloud_id = payload["cloud_id"]
    if was_uninstalled_after(
        "jira", payload["installation_id"], payload["system_token_expires_at"]
    ):
        return
    api_base_url = payload["api_base_url"]
    system_token = payload["system_token"]
    client = ForgeInstallationClient(api_base_url, system_token)

    # 1. The site already has an integration keyed by its cloud ID.
    # 2. Otherwise, unless the app is Forge-native, it replaces the Connect app, so the
    #    site has a Connect integration keyed by its clientKey. A failed lookup is retried,
    #    never taken to mean there's no Connect integration.
    # 3. Otherwise, create a Forge-only integration keyed by the cloud ID.
    integration = Integration.objects.get_or_none(provider="jira", external_id=cloud_id)
    if integration is None and payload["app_id"] not in options.get("jira.forge.native-app-ids"):
        client_key = client.get_connect_client_key()
        integration = Integration.objects.get(provider="jira", external_id=client_key)
    elif integration is None:
        server_info = client.get_server_info()
        base_url = server_info["baseUrl"]
        integration, _ = Integration.objects.get_or_create(
            provider="jira",
            external_id=cloud_id,
            defaults={
                "name": server_info["serverTitle"],
                "metadata": {
                    "base_url": base_url,
                    "domain_name": base_url.replace("https://", ""),
                },
            },
        )

    store_forge_installation(
        integration,
        provider="jira",
        forge={
            "cloud_id": cloud_id,
            "installation_id": payload["installation_id"],
            "api_base_url": api_base_url,
            "system_token": system_token,
            "system_token_expires_at": payload["system_token_expires_at"],
        },
        identity_key="cloud_id",
    )


def record_forge_uninstall(*, cloud_id: str, installation_id: str) -> None:
    """
    Handles Forge's preUninstall call for a Jira site, the way the Connect `uninstalled`
    webhook does.

    Only integrations keyed by cloud ID are found here. Sites that moved from Connect stay
    keyed by clientKey until they're rekeyed; until then the Connect `uninstalled` webhook,
    which they still get, disables them.
    """
    record_atlassian_forge_uninstall(
        provider="jira", external_id=cloud_id, installation_id=installation_id
    )


@instrumented_task(
    name="sentry.integrations.jira.tasks.find_stale_forge_tokens",
    namespace=integrations_control_tasks,
    silo_mode=SiloMode.CONTROL,
    processing_deadline_duration=15 * 60,
)
def find_stale_forge_tokens() -> None:
    """
    Counts active Jira integrations whose Forge token expired more than a day ago. Forge
    doesn't promise an uninstall event, so a site that stopped sending hourly tokens has
    most likely uninstalled the app. It isn't proof, though: Forge doesn't retry a failed
    trigger, so an outage on our side looks the same. This only reports them for now.
    """
    report_stale_forge_tokens("jira")
