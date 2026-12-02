import logging
import time

import orjson
from django.db import router, transaction
from taskbroker_client.retry import Retry

from sentry import options
from sentry.constants import ObjectStatus
from sentry.integrations.jira.forge.client import ForgeInstallationClient
from sentry.integrations.models.integration import Integration
from sentry.shared_integrations.exceptions import ApiError, IntegrationError
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import integrations_control_tasks
from sentry.utils import metrics
from sentry.utils.query import RangeQuerySetWrapper
from sentry.utils.security.encrypted_field_key_store import FernetKeyStore

logger = logging.getLogger(__name__)

FORGE_INSTALLATION_PAYLOAD_TTL = 15 * 60
# Hourly refreshes keep a token valid, so one this far past expiry means the site stopped
# calling us, most likely because the app was uninstalled.
FORGE_STALE_TOKEN_AGE = 24 * 60 * 60
FORGE_STALE_TOKEN_LOG_LIMIT = 100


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
    payload = orjson.loads(
        FernetKeyStore.get_fernet_for_key_id(key_id).decrypt(
            encrypted_payload.encode(), ttl=FORGE_INSTALLATION_PAYLOAD_TTL
        )
    )
    cloud_id = payload["cloud_id"]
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

    forge = {
        "cloud_id": cloud_id,
        "installation_id": payload["installation_id"],
        "api_base_url": api_base_url,
        "system_token": system_token,
        "system_token_expires_at": payload["system_token_expires_at"],
    }
    with transaction.atomic(using=router.db_for_write(Integration)):
        integration = Integration.objects.select_for_update().get(id=integration.id)
        existing = integration.metadata.get("forge") or {}
        if existing.get("cloud_id", cloud_id) != cloud_id:
            raise ValueError("Forge cloud ID does not match the existing integration")
        # A delayed retry can arrive after a newer token was stored.
        if existing.get("system_token_expires_at", 0) > forge["system_token_expires_at"]:
            return
        # Time between this installation's token refreshes, from the expiry Forge's calls
        # set, so task queue lag doesn't count. Hourly refreshes keep it near an hour. More
        # means refreshes are late or missing, which otherwise only shows once a call finds
        # no token. A reinstall or a repeated delivery isn't a refresh.
        old_expires_at = existing.get("system_token_expires_at")
        if (
            old_expires_at is not None
            and existing.get("installation_id") == forge["installation_id"]
            and forge["system_token_expires_at"] > old_expires_at
        ):
            # "connect": the Forge app was installed over the site's Connect app, which
            # left its Connect shared secret in place. "forge": installed from Forge only.
            metrics.distribution(
                "jira.forge.token_refresh_interval",
                forge["system_token_expires_at"] - old_expires_at,
                tags={"kind": "connect" if "shared_secret" in integration.metadata else "forge"},
                unit="second",
            )
        if existing != forge:
            integration.update(metadata={**integration.metadata, "forge": forge})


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
    stale_before = time.time() - FORGE_STALE_TOKEN_AGE
    stale: dict[str, list[int]] = {"connect": [], "forge": []}
    # Metadata is encrypted, so it can't be filtered in the query.
    for integration in RangeQuerySetWrapper(
        Integration.objects.filter(provider="jira", status=ObjectStatus.ACTIVE)
    ):
        forge = integration.metadata.get("forge")
        if not forge or forge.get("system_token_expires_at", 0) > stale_before:
            continue
        kind = "connect" if "shared_secret" in integration.metadata else "forge"
        stale[kind].append(integration.id)
    for kind, integration_ids in stale.items():
        # One datapoint per kind per day, so it can't be sampled.
        metrics.incr(
            "jira.forge.stale_token",
            amount=len(integration_ids),
            sample_rate=1.0,
            tags={"kind": kind},
        )
        if integration_ids:
            logger.info(
                "jira.forge.stale_token",
                extra={
                    "kind": kind,
                    "count": len(integration_ids),
                    "integration_ids": integration_ids[:FORGE_STALE_TOKEN_LOG_LIMIT],
                },
            )
