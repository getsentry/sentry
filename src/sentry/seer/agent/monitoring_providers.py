from __future__ import annotations

import abc
import logging
from collections.abc import Mapping, Sequence
from typing import ClassVar

from django.conf import settings
from requests.exceptions import RequestException

from sentry import features
from sentry.auth.exceptions import IdentityNotValid
from sentry.constants import ObjectStatus
from sentry.hybridcloud.rpc.service import RpcException
from sentry.identity import default_manager as identity_manager
from sentry.identity.mcp import McpIdentityProvider
from sentry.identity.oauth2 import OAuth2Provider
from sentry.identity.services.identity import identity_service
from sentry.identity.services.identity.model import IdentityFilterArgs
from sentry.integrations.services.integration import integration_service
from sentry.integrations.types import MONITORING_PROVIDERS
from sentry.models.organization import Organization
from sentry.seer.sentry_data_models import (
    HeaderAuthConnectionData,
    MonitoringProviderConnectionData,
    RefreshMonitoringProviderTokenErrorResponse,
    RefreshMonitoringProviderTokenSuccessResponse,
)
from sentry.seer.utils import encrypt_access_token_for_seer
from sentry.shared_integrations.exceptions import ApiError
from sentry.utils.registry import Registry

logger = logging.getLogger(__name__)


class OrgMonitoringProvider(abc.ABC):
    """An org-level (shared) monitoring integration Seer can connect to."""

    provider_key: str
    supports_refresh: ClassVar[bool] = False

    @abc.abstractmethod
    def build_connection(
        self, organization: Organization
    ) -> Sequence[MonitoringProviderConnectionData] | None:
        """
        Build Seer connection(s) for this org's integration, or None if unconfigured.

        A single integration may map to multiple MCP connections (e.g. GCP has
        separate logging, monitoring, and trace endpoints).
        """

    def header_auth_connection(
        self,
        *,
        url: str,
        encrypted_auth_headers: dict[str, str],
        auth_method: str,
        integration_id: int | None = None,
        provider_organizations: list[str] | None = None,
    ) -> HeaderAuthConnectionData:
        return HeaderAuthConnectionData(
            provider_key=self.provider_key,
            url=url,
            encrypted_auth_headers=encrypted_auth_headers,
            identity_id=None,
            integration_id=integration_id,
            auth_method=auth_method,
            refreshable=self.supports_refresh,
            provider_organizations=provider_organizations,
        )

    def is_verified(self, organization: Organization) -> bool:
        """Whether the integration's settings passed the provider's own checks, if it has any."""
        return True

    def refresh_credentials(
        self,
        organization_id: int,
        integration_id: int,
        *,
        request_data: Mapping[str, object] | None = None,
    ) -> (
        RefreshMonitoringProviderTokenSuccessResponse | RefreshMonitoringProviderTokenErrorResponse
    ):
        """
        Replace credentials that the provider rejected, without a user identity.

        Providers that implement this must set `supports_refresh`.
        """
        return RefreshMonitoringProviderTokenErrorResponse(error="refresh_not_supported")


class OAuthGrantOrgMonitoringProvider(OrgMonitoringProvider):
    """A provider whose shared connection uses the access token of the integration's OAuth grant.

    Add the provider key to `OAUTH_GRANT_ORG_MONITORING_PROVIDERS` too, or the control silo
    returns no access token for it.
    """

    supports_refresh = True

    def refresh_credentials(
        self,
        organization_id: int,
        integration_id: int,
        *,
        request_data: Mapping[str, object] | None = None,
    ) -> (
        RefreshMonitoringProviderTokenSuccessResponse | RefreshMonitoringProviderTokenErrorResponse
    ):
        token = integration_service.get_access_token(
            organization_id=organization_id, integration_id=integration_id, force_refresh=True
        )
        if token is None:
            return RefreshMonitoringProviderTokenErrorResponse(error="refresh_failed")
        encrypted_header = encrypt_access_token_for_seer(f"Bearer {token.token}")
        if not encrypted_header:
            return RefreshMonitoringProviderTokenErrorResponse(error="encryption_failed")
        return RefreshMonitoringProviderTokenSuccessResponse(
            encrypted_auth_headers={"Authorization": encrypted_header},
            expires=int(token.expires_at.timestamp()) if token.expires_at else None,
        )


org_monitoring_provider_registry = Registry[type[OrgMonitoringProvider]]()


def _org_monitoring_providers() -> list[OrgMonitoringProvider]:
    return [
        provider_cls() for provider_cls in org_monitoring_provider_registry.registrations.values()
    ]


def provider_family(provider_key: str) -> str:
    """Resolve a provider key to its monitoring family"""
    if identity_manager.exists(provider_key):
        provider = identity_manager.get(provider_key)
        if isinstance(provider, McpIdentityProvider) and provider.monitoring_family:
            return provider.monitoring_family
    return provider_key


def get_org_monitoring_connections(
    organization: Organization, *, skip_rpc_errors: bool = True
) -> list[MonitoringProviderConnectionData]:
    """Build connections from all registered org-level (shared) monitoring integrations.

    Monitoring providers are optional enrichment. Building a connection hits the control silo,
    so a transient RPC failure must not propagate--it would fail (or, from the SEER_RUN_CREATE
    outbox handler, stall) a Seer run. Log and skip that provider instead, mirroring the
    per-user path in ``_get_personal_monitoring_connections``.
    """
    connections: list[MonitoringProviderConnectionData] = []
    for provider in _org_monitoring_providers():
        try:
            result = provider.build_connection(organization)
        except RpcException:
            if not skip_rpc_errors:
                raise
            logger.warning(
                "seer.monitoring_providers.org_fetch_failed",
                extra={
                    "organization_id": organization.id,
                    "provider": provider.provider_key,
                },
                exc_info=True,
            )
            continue
        if result is not None:
            connections.extend(result)
    return connections


def _get_personal_monitoring_connections(
    organization: Organization, user_id: int, *, skip_rpc_errors: bool
) -> list[MonitoringProviderConnectionData]:
    """Build connections from the user's connected monitoring-provider identities."""
    connections: list[MonitoringProviderConnectionData] = []
    for provider_type in MONITORING_PROVIDERS:
        provider = identity_manager.get(provider_type)
        is_oauth_provider = isinstance(provider, OAuth2Provider)
        if not isinstance(provider, McpIdentityProvider):
            continue

        try:
            identities = identity_service.get_org_user_identities_by_provider_type(
                organization_id=organization.id, user_id=user_id, provider_type=provider_type
            )
        except RpcException:
            if not skip_rpc_errors:
                raise
            # Monitoring providers are optional enrichment. A control-silo RPC failure
            # shouldn't fail a run--just move on to the next provider.
            logger.warning(
                "seer.monitoring_providers.fetch_failed",
                extra={
                    "organization_id": organization.id,
                    "user_id": user_id,
                    "provider": provider_type,
                },
                exc_info=True,
            )
            continue

        for identity in identities:
            access_token = identity.data.get("access_token")
            if not access_token:
                continue
            urls = provider.build_mcp_urls(identity.data)
            if not urls:
                continue
            encrypted_auth_header = encrypt_access_token_for_seer(f"Bearer {access_token}")
            if not encrypted_auth_header:
                continue
            auth_method = "oauth" if is_oauth_provider else "pat"
            for url in urls:
                connections.append(
                    HeaderAuthConnectionData(
                        provider_key=provider_type,
                        url=url,
                        encrypted_auth_headers={"Authorization": encrypted_auth_header},
                        identity_id=identity.id,
                        auth_method=auth_method,
                        refreshable=is_oauth_provider,
                    )
                )

    return connections


def get_monitoring_provider_connections(
    organization: Organization, user_id: int | None, *, skip_rpc_errors: bool = True
) -> list[MonitoringProviderConnectionData]:
    """Build monitoring-provider connections for Seer.

    Combines the user's personal provider identities with org-level integrations.
    Personal identities take priority over org level for the same provider. With
    `skip_rpc_errors=False`, a control-silo failure raises RpcException instead of leaving
    that provider out.
    """
    if not features.has("organizations:seer-infra-telemetry", organization):
        return []

    personal_connections = (
        _get_personal_monitoring_connections(organization, user_id, skip_rpc_errors=skip_rpc_errors)
        if features.has("organizations:seer-infra-telemetry-user-level-auth", organization)
        and user_id is not None
        else []
    )
    connected_families = {provider_family(c.provider_key) for c in personal_connections}
    org_connections = [
        connection
        for connection in get_org_monitoring_connections(
            organization, skip_rpc_errors=skip_rpc_errors
        )
        if provider_family(connection.provider_key) not in connected_families
    ]

    return personal_connections + org_connections


def refresh_monitoring_provider_integration_token(
    *, organization_id: int, integration_id: int, request_data: Mapping[str, object] | None = None
) -> RefreshMonitoringProviderTokenSuccessResponse | RefreshMonitoringProviderTokenErrorResponse:
    """Replace an org integration's rejected credentials without a user identity."""
    if not settings.SEER_GHE_ENCRYPT_KEY:
        return RefreshMonitoringProviderTokenErrorResponse(error="encryption_failed")
    integrations = integration_service.get_integrations(
        integration_ids=[integration_id],
        organization_id=organization_id,
        providers=sorted(
            key
            for key, provider_cls in org_monitoring_provider_registry.registrations.items()
            if provider_cls.supports_refresh
        ),
        status=ObjectStatus.ACTIVE,
        org_integration_status=ObjectStatus.ACTIVE,
    )
    if not integrations:
        return RefreshMonitoringProviderTokenErrorResponse(error="integration_not_found")
    provider = org_monitoring_provider_registry.get(integrations[0].provider)()
    return provider.refresh_credentials(organization_id, integration_id, request_data=request_data)


def refresh_monitoring_provider_identity_token(
    identity_id: int, *, organization_id: int | None = None, user_id: int | None = None
) -> RefreshMonitoringProviderTokenSuccessResponse | RefreshMonitoringProviderTokenErrorResponse:
    """
    Refresh a monitoring provider identity's access token and return it encrypted for Seer.

    ``organization_id`` and ``user_id`` limit it to that user's identity connected to that
    organization. Only the Seer RPC, which has neither, omits them.
    """
    if not settings.SEER_GHE_ENCRYPT_KEY:
        logger.error("Cannot encrypt monitoring provider access token without SEER_GHE_ENCRYPT_KEY")
        return RefreshMonitoringProviderTokenErrorResponse(error="encryption_failed")

    identity_filter: IdentityFilterArgs = {"id": identity_id}
    if user_id is not None:
        identity_filter["user_id"] = user_id
    identity = identity_service.get_identity(filter=identity_filter)
    if identity is None:
        logger.error(
            "monitoring_provider.refresh.identity_not_found", extra={"identity_id": identity_id}
        )
        return RefreshMonitoringProviderTokenErrorResponse(error="identity_not_found")

    idp = identity_service.get_provider(provider_id=identity.idp_id)
    if idp is None or idp.type not in MONITORING_PROVIDERS:
        logger.error(
            "monitoring_provider.refresh.identity_provider_not_found",
            extra={
                "identity_id": identity.id,
                "idp_id": identity.idp_id,
                "idp_type": idp.type if idp is not None else None,
            },
        )
        return RefreshMonitoringProviderTokenErrorResponse(error="identity_not_found")

    if organization_id is not None:
        connected_identities = identity_service.get_org_user_identities_by_provider_type(
            organization_id=organization_id, user_id=identity.user_id, provider_type=idp.type
        )
        if not any(connected.id == identity.id for connected in connected_identities):
            return RefreshMonitoringProviderTokenErrorResponse(error="identity_not_found")

    provider = identity_manager.get(idp.type)
    if not isinstance(provider, OAuth2Provider):
        # Static-token providers (e.g. Datadog PAT) have no refresh flow.
        return RefreshMonitoringProviderTokenErrorResponse(error="refresh_not_supported")

    try:
        provider.refresh_identity(identity)
    except IdentityNotValid:
        logger.exception(
            "monitoring_provider.refresh.identity_not_valid",
            extra={
                "identity_id": identity_id,
                "provider": idp.type,
                "has_refresh_token": "refresh_token" in identity.data,
            },
        )
        return RefreshMonitoringProviderTokenErrorResponse(error="identity_not_valid")
    except (ApiError, KeyError, RequestException):
        logger.exception(
            "monitoring_provider.refresh.failed",
            extra={"identity_id": identity_id, "provider": idp.type},
        )
        return RefreshMonitoringProviderTokenErrorResponse(error="refresh_failed")

    access_token = identity.data.get("access_token")
    if not access_token:
        logger.error(
            "monitoring_provider.refresh.access_token_not_found", extra={"identity_id": identity.id}
        )
        return RefreshMonitoringProviderTokenErrorResponse(error="identity_not_valid")

    encrypted_auth_header = encrypt_access_token_for_seer(f"Bearer {access_token}")
    if not encrypted_auth_header:
        logger.error(
            "monitoring_provider.refresh.access_token_encryption_failed",
            extra={"identity_id": identity.id},
        )
        return RefreshMonitoringProviderTokenErrorResponse(error="encryption_failed")

    return RefreshMonitoringProviderTokenSuccessResponse(
        encrypted_auth_headers={"Authorization": encrypted_auth_header},
        expires=identity.data.get("expires"),
    )
