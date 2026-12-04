from __future__ import annotations

from datetime import datetime, timedelta
from typing import TYPE_CHECKING, TypedDict

import orjson
from django.conf import settings
from django.utils import timezone
from pydantic import BaseModel, SecretStr
from requests import RequestException

from sentry.constants import ObjectStatus
from sentry.exceptions import RestrictedIPAddress
from sentry.http import safe_urlopen, safe_urlread
from sentry.integrations.models.integration import Integration
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.locks import locks
from sentry.shared_integrations.exceptions import IntegrationConfigurationError
from sentry.silo.base import control_silo_function
from sentry.utils.locking import UnableToAcquireLock

if TYPE_CHECKING:
    from sentry.integrations.services.integration import RpcIntegration

PLANETSCALE_ISSUER_URL = "https://api.planetscale.com"
PLANETSCALE_API_URL = f"{PLANETSCALE_ISSUER_URL}/v1"
# The consent screen and the token endpoints live on different hosts:
# https://api.planetscale.com/.well-known/oauth-authorization-server
PLANETSCALE_AUTHORIZE_URL = "https://app.planetscale.com/oauth/authorize"
PLANETSCALE_TOKEN_URL = "https://auth.planetscale.com/oauth/token"
PLANETSCALE_REVOKE_URL = "https://auth.planetscale.com/oauth/revoke"
PLANETSCALE_ORGANIZATIONS_URL = f"{PLANETSCALE_API_URL}/organizations"
PLANETSCALE_SCOPES = (
    "read_organizations",
    "read_databases",
    "read_branches",
    "read_insights",
    "read_deploy_requests",
)
# Observed lifetimes are about 30.4 days.
MAX_TOKEN_LIFETIME_SECONDS = 31 * 24 * 60 * 60

PLANETSCALE_AUTHORIZATION_ERROR = (
    "PlanetScale authorization failed. Connect your organization again."
)
PLANETSCALE_UNREACHABLE_ERROR = "Could not reach PlanetScale. Try again."
PLANETSCALE_RESPONSE_ERROR = "Could not verify the connection to PlanetScale. Try again."
PLANETSCALE_PERMISSIONS_ERROR = (
    "In the PlanetScale OAuth app settings, grant only these access scopes: "
    f"{', '.join(PLANETSCALE_SCOPES)}. Save the changes, then connect again."
)

PLANETSCALE_MULTIPLE_ORGANIZATIONS_ERROR = (
    "Select exactly one organization on the PlanetScale authorization screen."
)

FORCED_REFRESH_REUSE_WINDOW = timedelta(seconds=30)


class PlanetScaleOrganization(TypedDict):
    id: str
    name: str


class PlanetScaleAccessToken(TypedDict):
    access_token: str
    expires_at: str


class PlanetScaleTokenMetadata(PlanetScaleAccessToken):
    refresh_token: str


class PlanetScaleRefreshTokenError(IntegrationConfigurationError):
    """The user grant's refresh token is no longer valid."""


class PlanetScaleToken(BaseModel):
    access_token: SecretStr
    refresh_token: SecretStr
    expires_at: datetime

    def as_metadata(self) -> PlanetScaleTokenMetadata:
        return {
            "access_token": self.access_token.get_secret_value(),
            "refresh_token": self.refresh_token.get_secret_value(),
            "expires_at": self.expires_at.isoformat(),
        }


def _oauth_credentials() -> tuple[str, str]:
    if (
        not settings.PLANETSCALE_FOR_SEER_CLIENT_ID
        or not settings.PLANETSCALE_FOR_SEER_CLIENT_SECRET
    ):
        raise IntegrationConfigurationError("PlanetScale OAuth is not configured in Sentry.")
    return settings.PLANETSCALE_FOR_SEER_CLIENT_ID, settings.PLANETSCALE_FOR_SEER_CLIENT_SECRET


def _request_token(params: dict[str, str]) -> PlanetScaleToken:
    client_id, client_secret = _oauth_credentials()
    requested_at = timezone.now()
    try:
        response = safe_urlopen(
            PLANETSCALE_TOKEN_URL,
            method="POST",
            data={**params, "client_id": client_id, "client_secret": client_secret},
            headers={"Accept": "application/json"},
            timeout=10,
        )
    except (RestrictedIPAddress, RequestException):
        raise IntegrationConfigurationError(PLANETSCALE_UNREACHABLE_ERROR) from None

    try:
        body = orjson.loads(safe_urlread(response))
    except orjson.JSONDecodeError:
        body = None
    if response.status_code in (400, 401, 403):
        if (
            params["grant_type"] == "refresh_token"
            and isinstance(body, dict)
            and body.get("error") == "invalid_grant"
        ):
            raise PlanetScaleRefreshTokenError(PLANETSCALE_AUTHORIZATION_ERROR)
        raise IntegrationConfigurationError(PLANETSCALE_AUTHORIZATION_ERROR)
    if response.status_code != 200 or not isinstance(body, dict):
        raise IntegrationConfigurationError(PLANETSCALE_RESPONSE_ERROR)

    access_token = body.get("access_token")
    refresh_token = body.get("refresh_token")
    expires_in = body.get("expires_in")
    if (
        not isinstance(access_token, str)
        or not access_token
        or not isinstance(refresh_token, str)
        or not refresh_token
        or type(expires_in) is not int
        or not 0 < expires_in <= MAX_TOKEN_LIFETIME_SECONDS
        or str(body.get("token_type", "")).lower() != "bearer"
    ):
        raise IntegrationConfigurationError(PLANETSCALE_RESPONSE_ERROR)
    scope = body.get("scope")
    # Scopes are configured on the OAuth app, not requested, so a misconfigured app is the
    # only thing that stands between us and a write grant. PlanetScale may prefix a scope
    # with the level it was granted at, such as "organization:read_branches".
    if not isinstance(scope, str) or {s.rsplit(":", 1)[-1] for s in scope.split()} != set(
        PLANETSCALE_SCOPES
    ):
        raise IntegrationConfigurationError(PLANETSCALE_PERMISSIONS_ERROR)
    return PlanetScaleToken(
        access_token=SecretStr(access_token),
        refresh_token=SecretStr(refresh_token),
        expires_at=requested_at + timedelta(seconds=expires_in),
    )


def exchange_authorization_code(
    code: str, redirect_uri: str, code_verifier: str
) -> PlanetScaleToken:
    return _request_token(
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "code_verifier": code_verifier,
        }
    )


def refresh_access_token(refresh_token: str) -> PlanetScaleToken:
    return _request_token({"grant_type": "refresh_token", "refresh_token": refresh_token})


def validate_planetscale_access_token(access_token: str) -> PlanetScaleOrganization:
    """Identify the single organization selected in PlanetScale's consent screen.

    The grant belongs to a user and can span several organizations, which Sentry rejects.
    """
    try:
        response = safe_urlopen(
            PLANETSCALE_ORGANIZATIONS_URL,
            headers={"Accept": "application/json", "Authorization": f"Bearer {access_token}"},
            timeout=10,
        )
    except (RestrictedIPAddress, RequestException):
        raise IntegrationConfigurationError(PLANETSCALE_UNREACHABLE_ERROR) from None
    if response.status_code == 401:
        raise IntegrationConfigurationError(PLANETSCALE_AUTHORIZATION_ERROR)
    if response.status_code == 403:
        raise IntegrationConfigurationError(PLANETSCALE_PERMISSIONS_ERROR)
    try:
        body = orjson.loads(safe_urlread(response))
    except orjson.JSONDecodeError:
        body = None
    organizations = body.get("data") if isinstance(body, dict) else None
    if response.status_code != 200 or not isinstance(organizations, list) or not organizations:
        raise IntegrationConfigurationError(PLANETSCALE_RESPONSE_ERROR)
    if len(organizations) > 1:
        raise IntegrationConfigurationError(PLANETSCALE_MULTIPLE_ORGANIZATIONS_ERROR)
    organization = organizations[0]
    if not isinstance(organization, dict):
        raise IntegrationConfigurationError(PLANETSCALE_RESPONSE_ERROR)
    organization_id = organization.get("id")
    name = organization.get("name")
    if (
        not isinstance(organization_id, str)
        or not organization_id
        or not isinstance(name, str)
        or not name
    ):
        raise IntegrationConfigurationError(PLANETSCALE_RESPONSE_ERROR)
    return {"id": organization_id, "name": name}


def _stored_token(
    integration: Integration, minimum_validity: timedelta, force_refresh: bool
) -> PlanetScaleAccessToken | None:
    access_token = integration.metadata.get("access_token")
    raw_expires_at = integration.metadata.get("expires_at")
    try:
        expires_at = datetime.fromisoformat(raw_expires_at) if raw_expires_at else None
    except (TypeError, ValueError):
        expires_at = None
    if (
        not isinstance(access_token, str)
        or not access_token
        or expires_at is None
        or expires_at.tzinfo is None
        or expires_at <= timezone.now() + minimum_validity
    ):
        return None
    if force_refresh and integration.date_updated <= timezone.now() - FORCED_REFRESH_REUSE_WINDOW:
        return None
    return {"access_token": access_token, "expires_at": raw_expires_at}


class PlanetScaleClient:
    def __init__(self, integration: Integration | RpcIntegration) -> None:
        self.integration = integration

    @control_silo_function
    def get_access_token(
        self,
        token_minimum_validity_time: timedelta | None = None,
        *,
        force_refresh: bool = False,
    ) -> PlanetScaleAccessToken | None:
        minimum_validity = token_minimum_validity_time or timedelta(minutes=5)
        lock = locks.get(
            f"planetscale:access-token:{self.integration.id}",
            duration=30,
            name="planetscale_access_token",
        )
        try:
            acquired = lock.blocking_acquire(initial_delay=0.1, timeout=5)
        except UnableToAcquireLock:
            integration = Integration.objects.get_or_none(
                id=self.integration.id, status=ObjectStatus.ACTIVE
            )
            stored = (
                _stored_token(integration, minimum_validity, force_refresh) if integration else None
            )
            if stored is None:
                raise
            return stored
        with acquired:
            integration = Integration.objects.get_or_none(
                id=self.integration.id, status=ObjectStatus.ACTIVE
            )
            if integration is None:
                return None
            stored = _stored_token(integration, minimum_validity, force_refresh)
            if stored is not None:
                return stored
            metadata = integration.metadata
            refresh_token = metadata.get("refresh_token")
            if not isinstance(refresh_token, str) or not refresh_token:
                raise IntegrationConfigurationError(PLANETSCALE_AUTHORIZATION_ERROR)
            try:
                token = refresh_access_token(refresh_token).as_metadata()
            except PlanetScaleRefreshTokenError:
                # Reauthorization can replace the grant while the token request is in flight.
                current = Integration.objects.get_or_none(id=integration.id)
                if current is not None and current.metadata.get("refresh_token") == refresh_token:
                    Integration.objects.filter(
                        id=integration.id,
                        status=ObjectStatus.ACTIVE,
                        date_updated=integration.date_updated,
                    ).update(status=ObjectStatus.DISABLED, date_updated=timezone.now())
                raise
            if not Integration.objects.filter(
                id=integration.id,
                status=ObjectStatus.ACTIVE,
                date_updated=integration.date_updated,
            ).update(metadata={**metadata, **token}, date_updated=timezone.now()):
                return None
            return token

    @control_silo_function
    def revoke_access(self, organization_id: int) -> None:
        lock = locks.get(
            f"planetscale:access-token:{self.integration.id}",
            duration=30,
            name="planetscale_access_token",
        )
        with lock.blocking_acquire(initial_delay=0.1, timeout=5):
            # The PlanetScale grant can be shared by separately authorized Sentry orgs.
            if (
                OrganizationIntegration.objects.filter(integration_id=self.integration.id)
                .exclude(organization_id=organization_id)
                .exclude(
                    status__in=[ObjectStatus.PENDING_DELETION, ObjectStatus.DELETION_IN_PROGRESS]
                )
                .exists()
            ):
                return
            integration = Integration.objects.get_or_none(id=self.integration.id)
            if integration is None:
                return
            try:
                refresh_token = integration.metadata.get("refresh_token")
                if refresh_token:
                    client_id, client_secret = _oauth_credentials()
                    try:
                        response = safe_urlopen(
                            PLANETSCALE_REVOKE_URL,
                            method="POST",
                            data={
                                "token": refresh_token,
                                "client_id": client_id,
                                "client_secret": client_secret,
                            },
                            timeout=10,
                        )
                    except (RestrictedIPAddress, RequestException):
                        raise IntegrationConfigurationError(PLANETSCALE_UNREACHABLE_ERROR) from None
                    if response.status_code != 200:
                        raise IntegrationConfigurationError(PLANETSCALE_RESPONSE_ERROR)
            finally:
                # Uninstall does not retry failed revocation. Always discard local credentials,
                # but preserve a grant replaced by concurrent reauthorization.
                Integration.objects.filter(
                    id=integration.id, date_updated=integration.date_updated
                ).update(
                    metadata={
                        key: value
                        for key, value in integration.metadata.items()
                        if key not in {"access_token", "refresh_token", "expires_at"}
                    },
                    status=ObjectStatus.DISABLED,
                    date_updated=timezone.now(),
                )
