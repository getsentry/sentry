"""Bookkeeping for Forge app installations, shared by the Jira and Bitbucket apps.

Forge has no token endpoint: an installation's system token only arrives on calls Forge
makes to us, on install, upgrade and the hourly scheduled trigger. Each call's token is
stored on the integration in `metadata["forge"]`, and preUninstall disables it.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Mapping
from typing import Any

import meteorjson as orjson
from django.core.cache import cache
from django.db import router, transaction

from sentry.constants import ObjectStatus
from sentry.integrations.models.integration import Integration
from sentry.utils import metrics
from sentry.utils.query import RangeQuerySetWrapper
from sentry.utils.security.encrypted_field_key_store import FernetKeyStore

logger = logging.getLogger(__name__)

FORGE_INSTALLATION_PAYLOAD_TTL = 15 * 60
# Hourly refreshes keep a token valid, so one this far past expiry means the installation
# stopped calling us, most likely because the app was uninstalled.
FORGE_STALE_TOKEN_AGE = 24 * 60 * 60
FORGE_STALE_TOKEN_LOG_LIMIT = 100
# Atlassian guarantees a system token is valid for at least this long, so a token's
# expiry is set this far past the moment Sentry received it.
FORGE_SYSTEM_TOKEN_MIN_TTL = 2 * 60 * 60
# When Forge's preUninstall call disabled the integration. A sync whose token arrived
# later is a real install and turns it back on; one whose token arrived earlier was
# already queued, and is ignored. Atlassian gives a reinstall a new installation ID,
# but this is compared by time so it doesn't depend on that.
FORGE_UNINSTALLED_AT_KEY = "forge_uninstalled_at"
# A sync that was already queued or retrying when preUninstall arrived must not put the
# token back, even when there's no integration to mark. The uninstall time is kept here
# for longer than any sync can wait.
FORGE_UNINSTALLED_CACHE_SECONDS = 60 * 60


def encrypt_installation_payload(payload: Mapping[str, Any]) -> tuple[str, str]:
    """Encrypts a payload carrying a Forge token, so the token stays out of task
    arguments and error reports. Returns the key ID and the encrypted payload."""
    key_id, fernet = FernetKeyStore.get_primary_fernet()
    return key_id, fernet.encrypt(orjson.dumps(payload)).decode()


def decrypt_installation_payload(key_id: str, encrypted_payload: str) -> dict[str, Any]:
    return orjson.loads(
        FernetKeyStore.get_fernet_for_key_id(key_id).decrypt(
            encrypted_payload.encode(), ttl=FORGE_INSTALLATION_PAYLOAD_TTL
        )
    )


def system_token_expiry() -> int:
    # The token is opaque, so track the guaranteed lifetime instead of decoding it.
    return int(time.time()) + FORGE_SYSTEM_TOKEN_MIN_TTL


def uninstalled_cache_key(provider: str, installation_id: str) -> str:
    return f"{provider}.forge.uninstalled:{installation_id}"


def received_before_uninstall(system_token_expires_at: int, uninstalled_at: int | None) -> bool:
    return (
        uninstalled_at is not None
        and system_token_expires_at - FORGE_SYSTEM_TOKEN_MIN_TTL <= uninstalled_at
    )


def was_uninstalled_after(
    provider: str, installation_id: str, system_token_expires_at: int
) -> bool:
    """Whether preUninstall arrived after this token, so a sync carrying it is stale."""
    return received_before_uninstall(
        system_token_expires_at, cache.get(uninstalled_cache_key(provider, installation_id))
    )


def store_forge_installation(
    integration: Integration,
    *,
    provider: str,
    forge: Mapping[str, Any],
    identity_key: str,
) -> None:
    """
    Records an installation's Forge details and system token in the integration's
    `metadata["forge"]`. `forge` must carry `installation_id`, `system_token_expires_at`
    and `identity_key`, the field naming the site or workspace, which must not change.
    """
    with transaction.atomic(using=router.db_for_write(Integration)):
        integration = Integration.objects.select_for_update().get(id=integration.id)
        # Checked again under the lock: preUninstall can arrive while this sync waits on
        # the product's API.
        if was_uninstalled_after(
            provider, forge["installation_id"], forge["system_token_expires_at"]
        ):
            return
        uninstalled_at = integration.metadata.get(FORGE_UNINSTALLED_AT_KEY)
        if received_before_uninstall(forge["system_token_expires_at"], uninstalled_at):
            return
        uninstalled = uninstalled_at is not None
        existing = integration.metadata.get("forge") or {}
        if existing.get(identity_key, forge[identity_key]) != forge[identity_key]:
            raise ValueError(f"Forge {identity_key} does not match the existing integration")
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
            metrics.distribution(
                f"{provider}.forge.token_refresh_interval",
                forge["system_token_expires_at"] - old_expires_at,
                tags={"kind": _install_kind(integration)},
                unit="second",
            )
        updates: dict[str, Any] = {}
        if existing != forge or uninstalled:
            metadata = {
                k: v for k, v in integration.metadata.items() if k != FORGE_UNINSTALLED_AT_KEY
            }
            updates["metadata"] = {**metadata, "forge": dict(forge)}
        # A Forge uninstall disabled it, or a Connect uninstall did and this is a new
        # installation, so turn it back on. A sync for the installation it already had after a
        # Connect uninstall doesn't: that one may be from before the uninstall.
        if integration.status == ObjectStatus.DISABLED and (
            uninstalled or existing.get("installation_id") != forge["installation_id"]
        ):
            updates["status"] = ObjectStatus.ACTIVE
        if updates:
            integration.update(**updates)


def record_forge_uninstall(*, provider: str, external_id: str, installation_id: str) -> None:
    """
    Handles Forge's preUninstall call: drops the installation's Forge token and disables
    its integration.

    Forge calls this once and doesn't promise it for every uninstall. An installation it
    misses stops getting hourly tokens, so its stored token expires within hours anyway.
    """
    uninstalled_at = int(time.time())
    cache.set(
        uninstalled_cache_key(provider, installation_id),
        uninstalled_at,
        FORGE_UNINSTALLED_CACHE_SECONDS,
    )
    with transaction.atomic(using=router.db_for_write(Integration)):
        try:
            integration = Integration.objects.select_for_update().get(
                provider=provider, external_id=external_id
            )
        except Integration.DoesNotExist:
            return
        # Another app on the site, or an installation that was already replaced.
        if (integration.metadata.get("forge") or {}).get("installation_id") != installation_id:
            return
        metadata = {k: v for k, v in integration.metadata.items() if k != "forge"}
        integration.update(
            metadata={**metadata, FORGE_UNINSTALLED_AT_KEY: uninstalled_at},
            status=ObjectStatus.DISABLED,
        )


def report_stale_forge_tokens(provider: str) -> None:
    """
    Counts the provider's active integrations whose Forge token expired more than a day
    ago. Forge doesn't promise an uninstall event, so an installation that stopped sending
    hourly tokens has most likely uninstalled the app. It isn't proof, though: Forge
    doesn't retry a failed trigger, so an outage on our side looks the same. This only
    reports them.
    """
    stale_before = time.time() - FORGE_STALE_TOKEN_AGE
    stale: dict[str, list[int]] = {"connect": [], "forge": []}
    # Metadata is encrypted, so it can't be filtered in the query.
    for integration in RangeQuerySetWrapper(
        Integration.objects.filter(provider=provider, status=ObjectStatus.ACTIVE)
    ):
        forge = integration.metadata.get("forge")
        if not forge or forge.get("system_token_expires_at", 0) > stale_before:
            continue
        stale[_install_kind(integration)].append(integration.id)
    for kind, integration_ids in stale.items():
        # One datapoint per kind per day, so it can't be sampled.
        metrics.incr(
            f"{provider}.forge.stale_token",
            amount=len(integration_ids),
            sample_rate=1.0,
            tags={"kind": kind},
        )
        if integration_ids:
            logger.info(
                "atlassian_forge.stale_token",
                extra={
                    "provider": provider,
                    "kind": kind,
                    "count": len(integration_ids),
                    "integration_ids": integration_ids[:FORGE_STALE_TOKEN_LOG_LIMIT],
                },
            )


def _install_kind(integration: Integration) -> str:
    # "connect": the integration came from the product's Connect app, which left its
    # shared secret in place. "forge": installed from Forge only.
    return "connect" if "shared_secret" in integration.metadata else "forge"
