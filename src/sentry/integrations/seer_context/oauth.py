"""OAuth for Seer Context integrations.

`SeerContextOAuthApp` makes the HTTP calls to a provider and checks its responses.
`SeerContextClient` stores, rotates and revokes the tokens kept in integration metadata.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, TypedDict

import meteorjson as orjson
from django.conf import settings
from django.db import router, transaction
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
from sentry.utils.locking.lock import Lock

if TYPE_CHECKING:
    from sentry.integrations.services.integration import RpcIntegration

FORCED_REFRESH_REUSE_WINDOW = timedelta(seconds=30)
TOKEN_METADATA_KEYS = frozenset({"access_token", "refresh_token", "expires_at"})
# The grant check calls the provider once per listed organization, one call after another
# while the user waits, so the listing is bounded.
MAX_ORGANIZATIONS = 100


class SeerContextOrganization(TypedDict):
    external_id: str
    name: str


class AccessToken(TypedDict):
    access_token: str
    expires_at: str


class TokenMetadata(AccessToken):
    refresh_token: str


class RefreshTokenError(IntegrationConfigurationError):
    """The grant's refresh token is no longer valid."""


class OAuthToken(BaseModel):
    access_token: SecretStr
    refresh_token: SecretStr
    expires_at: datetime

    def as_metadata(self) -> TokenMetadata:
        return {
            "access_token": self.access_token.get_secret_value(),
            "refresh_token": self.refresh_token.get_secret_value(),
            "expires_at": self.expires_at.isoformat(),
        }


class SeerContextOAuthApp(ABC):
    """A provider's OAuth app that gives Seer access to provider organizations.

    A grant covers one organization unless the app sets `allows_multiple_organizations`.

    Subclasses describe how the provider's OAuth endpoints differ; token storage, rotation
    and revocation are shared.
    """

    key: str
    name: str
    api_url: str
    authorize_url: str
    token_url: str
    revoke_url: str
    organizations_url: str
    scopes: tuple[str, ...]
    client_id_setting: str
    client_secret_setting: str
    permissions_error: str
    # What the provider calls the organization a grant covers, in user-facing messages.
    organization_noun = "organization"
    max_token_lifetime = timedelta(days=30)
    token_success_statuses: frozenset[int] = frozenset({200})
    revoke_success_statuses: frozenset[int] = frozenset({200})
    # Whether one grant may cover several provider organizations.
    allows_multiple_organizations = False

    @property
    def authorization_error(self) -> str:
        return f"{self.name} authorization failed. Connect your organization again."

    @property
    def unreachable_error(self) -> str:
        return f"Could not reach {self.name}. Try again."

    @property
    def response_error(self) -> str:
        return f"Could not verify the connection to {self.name}. Try again."

    @property
    def multiple_organizations_error(self) -> str:
        return self.response_error

    @property
    def too_many_organizations_error(self) -> str:
        """The error when `organizations_url` lists more than `MAX_ORGANIZATIONS` organizations."""
        return (
            f"Your {self.name} user belongs to too many organizations for Sentry to check which "
            f"ones you selected. Connect with a {self.name} user that belongs to fewer "
            "organizations."
        )

    @property
    def no_organizations_error(self) -> str:
        """The error when `organizations_url` lists no organizations."""
        return self.response_error

    @property
    def no_granted_organizations_error(self) -> str:
        """The error when `granted_organizations` keeps none of the listed organizations."""
        return self.permissions_error

    @property
    def organization_change_error(self) -> str:
        """The error when a Sentry organization that already has a grant authorizes other
        provider organizations."""
        if self.allows_multiple_organizations:
            return (
                f"To change which {self.name} organizations Seer can read, uninstall the current "
                f"{self.name} integration, then install it again."
            )
        return (
            f"Remove the current {self.name} connection before connecting a different "
            f"{self.organization_noun}."
        )

    @property
    def client_id(self) -> str:
        return getattr(settings, self.client_id_setting)

    def credentials(self) -> tuple[str, str]:
        client_id = getattr(settings, self.client_id_setting)
        client_secret = getattr(settings, self.client_secret_setting)
        if not client_id or not client_secret:
            raise IntegrationConfigurationError(f"{self.name} OAuth is not configured in Sentry.")
        return client_id, client_secret

    def authorize_params(self) -> dict[str, str]:
        """Query parameters the provider needs in the authorization URL, such as scopes."""
        return {}

    def organizations_request(self) -> dict[str, Any]:
        """The `method`, and any `json` body, of the request to `organizations_url`.

        The base sets `headers` and `timeout`, so these keys must not be returned.
        """
        return {"method": "GET"}

    def organizations_error_status(self, body: Any) -> int | None:
        """The HTTP status that an error in a response's body stands for, for APIs such as
        GraphQL that report authentication and permission errors there, whatever the HTTP
        status of the response."""
        return None

    @abstractmethod
    def token_request(
        self, params: dict[str, str], client_id: str, client_secret: str
    ) -> dict[str, Any]:
        """The `data` and `headers` for a request to the token endpoint."""

    @abstractmethod
    def scope_is_valid(self, body: dict[str, Any]) -> bool:
        """Whether a token response grants exactly `scopes`.

        Not called for a refresh response without `scope`, which keeps the grant's scope.
        """

    @abstractmethod
    def organizations(self, body: Any) -> list[Any] | None:
        """The organizations listed in a response from `organizations_url`."""

    def organizations_query(self, previous_body: Any | None) -> dict[str, Any] | None:
        """The query for the next request to `organizations_url`: the first page when
        `previous_body` is None, else the page after that response, or None if it was the last.

        Override this when `organizations_url` is paginated. The default reads one response.
        """
        return {} if previous_body is None else None

    @abstractmethod
    def parse_organization(self, organization: dict[str, Any]) -> SeerContextOrganization | None:
        """The organization's stable id and display name, or None to reject the grant.

        `external_id` becomes the integration's external id, so it must not change when the
        organization is renamed.
        """

    def granted_organizations(
        self, access_token: str, organizations: list[SeerContextOrganization]
    ) -> list[SeerContextOrganization]:
        """The listed organizations the grant covers.

        Override this when `organizations_url` lists more than the grant covers.
        """
        return organizations

    @abstractmethod
    def organization_metadata(self, organizations: list[SeerContextOrganization]) -> dict[str, Any]:
        """Integration metadata that identifies the organizations and outlives the grant.

        Uninstall keeps this metadata and drops only `TOKEN_METADATA_KEYS`, so it must not
        contain credentials.
        """

    @abstractmethod
    def revoke_request(
        self, refresh_token: str, client_id: str, client_secret: str
    ) -> dict[str, Any]:
        """The `data` or `json` for a request to the revocation endpoint."""

    def _request_token(self, params: dict[str, str]) -> OAuthToken:
        client_id, client_secret = self.credentials()
        requested_at = timezone.now()
        try:
            response = safe_urlopen(
                self.token_url,
                method="POST",
                timeout=10,
                **self.token_request(params, client_id, client_secret),
            )
        except (RestrictedIPAddress, RequestException):
            raise IntegrationConfigurationError(self.unreachable_error) from None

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
                raise RefreshTokenError(self.authorization_error)
            raise IntegrationConfigurationError(self.authorization_error)
        if response.status_code not in self.token_success_statuses or not isinstance(body, dict):
            raise IntegrationConfigurationError(self.response_error)

        access_token = body.get("access_token")
        refresh_token = body.get("refresh_token")
        expires_in = body.get("expires_in")
        if (
            not isinstance(access_token, str)
            or not access_token
            or not isinstance(refresh_token, str)
            or not refresh_token
            or type(expires_in) is not int
            or not 0 < expires_in <= self.max_token_lifetime.total_seconds()
            or str(body.get("token_type", "")).lower() != "bearer"
        ):
            raise IntegrationConfigurationError(self.response_error)
        # A token response may leave out scope when it is unchanged (RFC 6749 section 5.1), and
        # PlanetScale's refresh responses do. The code exchange checked the grant's scope, and
        # refreshing can't widen it, so only check a refresh response's scope when it has one.
        scope_unchanged = params["grant_type"] == "refresh_token" and "scope" not in body
        if not scope_unchanged and not self.scope_is_valid(body):
            raise IntegrationConfigurationError(self.permissions_error)
        return OAuthToken(
            access_token=SecretStr(access_token),
            refresh_token=SecretStr(refresh_token),
            expires_at=requested_at + timedelta(seconds=expires_in),
        )

    def exchange_authorization_code(
        self, code: str, redirect_uri: str, code_verifier: str
    ) -> OAuthToken:
        return self._request_token(
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
                "code_verifier": code_verifier,
            }
        )

    def refresh_access_token(self, refresh_token: str) -> OAuthToken:
        return self._request_token({"grant_type": "refresh_token", "refresh_token": refresh_token})

    def granted_organization_names(self, metadata: Mapping[str, Any]) -> list[str] | None:
        """The organization names Seer may query with the grant, or None for no limit."""
        return None

    def _organizations_page(self, access_token: str, query: dict[str, Any]) -> Any:
        try:
            response = safe_urlopen(
                self.organizations_url,
                params=query,
                headers={"Accept": "application/json", "Authorization": f"Bearer {access_token}"},
                timeout=10,
                **self.organizations_request(),
            )
        except (RestrictedIPAddress, RequestException):
            raise IntegrationConfigurationError(self.unreachable_error) from None
        try:
            body = orjson.loads(safe_urlread(response))
        except orjson.JSONDecodeError:
            body = None
        status = self.organizations_error_status(body) or response.status_code
        if status == 401:
            raise IntegrationConfigurationError(self.authorization_error)
        if status == 403:
            raise IntegrationConfigurationError(self.permissions_error)
        if status != 200 or body is None:
            raise IntegrationConfigurationError(self.response_error)
        return body

    def fetch_organizations(self, access_token: str) -> list[SeerContextOrganization]:
        """Identify the organizations selected in the provider's consent screen."""
        organizations: list[Any] = []
        query = self.organizations_query(None)
        while query is not None:
            body = self._organizations_page(access_token, query)
            page = self.organizations(body)
            if page is None:
                raise IntegrationConfigurationError(self.response_error)
            organizations.extend(page)
            if len(organizations) > MAX_ORGANIZATIONS:
                # Leaving out the rest could drop organizations the user selected.
                raise IntegrationConfigurationError(self.too_many_organizations_error)
            # An empty page ends the listing, so every page read adds to the count above.
            query = self.organizations_query(body) if page else None
        if not organizations:
            raise IntegrationConfigurationError(self.no_organizations_error)
        parsed: dict[str, SeerContextOrganization] = {}
        for organization in organizations:
            parsed_organization = (
                self.parse_organization(organization) if isinstance(organization, dict) else None
            )
            if parsed_organization is None:
                raise IntegrationConfigurationError(self.response_error)
            # A listing that changes between pages can repeat an organization.
            parsed[parsed_organization["external_id"]] = parsed_organization
        granted = self.granted_organizations(access_token, list(parsed.values()))
        if not granted:
            raise IntegrationConfigurationError(self.no_granted_organizations_error)
        if len(granted) > 1 and not self.allows_multiple_organizations:
            raise IntegrationConfigurationError(self.multiple_organizations_error)
        return granted


def _stored_token(
    integration: Integration, minimum_validity: timedelta, force_refresh: bool
) -> AccessToken | None:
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


class SeerContextClient:
    """Rotates and revokes the tokens of one integration's grant.

    Several requests can use one grant at once, so:

    - Refresh runs under a lock per integration. If the lock times out, a token that is
      still valid is reused; otherwise the error is raised.
    - A forced refresh reuses a token replaced within `FORCED_REFRESH_REUSE_WINDOW`, so
      concurrent rejections trigger only one refresh.
    - Writes apply only if `date_updated` is unchanged, so a refresh still in flight never
      overwrites a reauthorization.
    - `invalid_grant` disables the integration only if the stored refresh token is still
      the one that was rejected.
    - Revocation happens only when the last Sentry organization using the grant uninstalls.
      If a refresh holds the lock then, the local credentials are still discarded but the
      grant is left unrevoked at the provider.
    """

    def __init__(self, app: SeerContextOAuthApp, integration: Integration | RpcIntegration) -> None:
        self.app = app
        self.integration = integration

    def _lock(self) -> Lock:
        return locks.get(
            f"{self.app.key}:access-token:{self.integration.id}",
            duration=30,
            name=f"{self.app.key}_access_token",
        )

    @control_silo_function
    def get_access_token(
        self,
        token_minimum_validity_time: timedelta | None = None,
        *,
        force_refresh: bool = False,
    ) -> AccessToken | None:
        minimum_validity = token_minimum_validity_time or timedelta(minutes=5)
        try:
            acquired = self._lock().blocking_acquire(initial_delay=0.1, timeout=5)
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
                raise IntegrationConfigurationError(self.app.authorization_error)
            try:
                token = self.app.refresh_access_token(refresh_token).as_metadata()
            except RefreshTokenError:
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

    def _unshared_integration(self, organization_id: int) -> Integration | None:
        """The integration, unless another Sentry org still uses its grant."""
        if (
            OrganizationIntegration.objects.filter(integration_id=self.integration.id)
            .exclude(organization_id=organization_id)
            .exclude(status__in=[ObjectStatus.PENDING_DELETION, ObjectStatus.DELETION_IN_PROGRESS])
            .exists()
        ):
            return None
        return Integration.objects.get_or_none(id=self.integration.id)

    @control_silo_function
    def revoke_access(self, organization_id: int) -> None:
        try:
            acquired = self._lock().blocking_acquire(initial_delay=0.1, timeout=5)
        except UnableToAcquireLock:
            # A token refresh holds the lock. Uninstall is not retried, so discard the local
            # credentials anyway and leave the grant unrevoked at the provider.
            if self._unshared_integration(organization_id) is not None:
                # The refresh can store new tokens at any moment, which would make a write
                # matching an earlier read's date_updated miss. Locking the row and reading it
                # again catches tokens it already stored, and bumping date_updated makes a
                # later store fail.
                with transaction.atomic(using=router.db_for_write(Integration)):
                    integration = Integration.objects.select_for_update().get_or_none(
                        id=self.integration.id
                    )
                    if integration is not None:
                        _discard_credentials(integration)
            raise
        with acquired:
            integration = self._unshared_integration(organization_id)
            if integration is None:
                return
            try:
                refresh_token = integration.metadata.get("refresh_token")
                if refresh_token:
                    client_id, client_secret = self.app.credentials()
                    try:
                        response = safe_urlopen(
                            self.app.revoke_url,
                            method="POST",
                            timeout=10,
                            **self.app.revoke_request(refresh_token, client_id, client_secret),
                        )
                    except (RestrictedIPAddress, RequestException):
                        raise IntegrationConfigurationError(self.app.unreachable_error) from None
                    if response.status_code not in self.app.revoke_success_statuses:
                        raise IntegrationConfigurationError(self.app.response_error)
            finally:
                # Uninstall does not retry failed revocation.
                _discard_credentials(integration)


def _discard_credentials(integration: Integration) -> None:
    # The date_updated match preserves a grant replaced by concurrent reauthorization, and
    # bumping it makes a refresh still in flight fail to store new tokens.
    Integration.objects.filter(id=integration.id, date_updated=integration.date_updated).update(
        metadata={
            key: value
            for key, value in integration.metadata.items()
            if key not in TOKEN_METADATA_KEYS
        },
        status=ObjectStatus.DISABLED,
        date_updated=timezone.now(),
    )
