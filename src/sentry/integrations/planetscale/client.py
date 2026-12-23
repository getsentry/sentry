from __future__ import annotations

from collections.abc import Mapping
from datetime import timedelta
from typing import Any
from urllib.parse import quote

from requests import RequestException

from sentry.exceptions import RestrictedIPAddress
from sentry.http import safe_urlopen
from sentry.integrations.seer_context.oauth import SeerContextOAuthApp, SeerContextOrganization
from sentry.integrations.types import IntegrationProviderSlug
from sentry.shared_integrations.exceptions import IntegrationConfigurationError

PLANETSCALE_API_URL = "https://api.planetscale.com/v1"
PLANETSCALE_SCOPES = ("read_organizations", "read_databases", "read_branches", "read_insights")
# The API's maximum; its default is 25.
ORGANIZATIONS_PER_PAGE = 100


class PlanetScaleOAuthApp(SeerContextOAuthApp):
    key = IntegrationProviderSlug.PLANETSCALE.value
    name = "PlanetScale"
    api_url = PLANETSCALE_API_URL
    # The consent screen and the token endpoints live on different hosts:
    # https://api.planetscale.com/.well-known/oauth-authorization-server
    authorize_url = "https://app.planetscale.com/oauth/authorize"
    token_url = "https://auth.planetscale.com/oauth/token"
    revoke_url = "https://auth.planetscale.com/oauth/revoke"
    organizations_url = f"{PLANETSCALE_API_URL}/organizations"
    scopes = PLANETSCALE_SCOPES
    client_id_setting = "PLANETSCALE_FOR_SEER_CLIENT_ID"
    client_secret_setting = "PLANETSCALE_FOR_SEER_CLIENT_SECRET"
    permissions_error = (
        "In the PlanetScale OAuth app settings, grant only these access scopes: "
        f"{', '.join(PLANETSCALE_SCOPES)}. Save the changes, then connect again."
    )
    # The token exchange already checked the scopes, so an empty grant means no selected
    # organization lets this user read its databases.
    no_granted_organizations_error = (
        "On the PlanetScale authorization screen, select at least one organization whose "
        "databases you can access, then connect again."
    )
    # The consent screen lets the user pick several organizations for one grant.
    allows_multiple_organizations = True
    # Observed lifetimes are about 30.4 days.
    max_token_lifetime = timedelta(days=31)

    def token_request(
        self, params: dict[str, str], client_id: str, client_secret: str
    ) -> dict[str, Any]:
        return {
            "data": {**params, "client_id": client_id, "client_secret": client_secret},
            "headers": {"Accept": "application/json"},
        }

    def scope_is_valid(self, body: dict[str, Any]) -> bool:
        # Scopes are configured on the OAuth app, not requested, so a misconfigured app is the
        # only thing that stands between us and a write grant. PlanetScale may prefix a scope
        # with the level it was granted at, such as "organization:read_branches".
        scope = body.get("scope")
        return isinstance(scope, str) and {s.rsplit(":", 1)[-1] for s in scope.split()} == set(
            self.scopes
        )

    def organizations(self, body: Any) -> list[Any] | None:
        # A grant belongs to a user and can span several organizations.
        organizations = body.get("data") if isinstance(body, dict) else None
        return organizations if isinstance(organizations, list) else None

    def organizations_query(self, previous_body: Any | None) -> dict[str, Any] | None:
        # https://planetscale.com/docs/api/reference/pagination
        if previous_body is None:
            return {"per_page": ORGANIZATIONS_PER_PAGE}
        next_page = previous_body.get("next_page") if isinstance(previous_body, dict) else None
        if next_page is None:
            return None
        if type(next_page) is not int:
            raise IntegrationConfigurationError(self.response_error)
        return {"page": next_page, "per_page": ORGANIZATIONS_PER_PAGE}

    def parse_organization(self, organization: dict[str, Any]) -> SeerContextOrganization | None:
        organization_id = organization.get("id")
        name = organization.get("name")
        if (
            not isinstance(organization_id, str)
            or not organization_id
            or not isinstance(name, str)
            or not name
        ):
            return None
        return {"external_id": organization_id, "name": name}

    def granted_organizations(
        self, access_token: str, organizations: list[SeerContextOrganization]
    ) -> list[SeerContextOrganization]:
        # `read_organizations` is a user scope, so the list holds every organization the user
        # belongs to, including ones not selected on the consent screen. An organization-level
        # read succeeds only for the selected ones.
        return [
            organization
            for organization in organizations
            if self._can_read_databases(access_token, organization["name"])
        ]

    def _can_read_databases(self, access_token: str, organization_name: str) -> bool:
        try:
            response = safe_urlopen(
                f"{self.organizations_url}/{quote(organization_name, safe='')}/databases",
                params={"per_page": 1},
                headers={"Accept": "application/json", "Authorization": f"Bearer {access_token}"},
                timeout=10,
            )
        except (RestrictedIPAddress, RequestException):
            raise IntegrationConfigurationError(self.unreachable_error) from None
        if response.status_code == 200:
            return True
        if response.status_code in (403, 404):
            return False
        if response.status_code == 401:
            raise IntegrationConfigurationError(self.authorization_error)
        raise IntegrationConfigurationError(self.response_error)

    def organization_metadata(self, organizations: list[SeerContextOrganization]) -> dict[str, Any]:
        # The API addresses an organization by name, so Seer is limited by name.
        return {
            "organization_names": sorted(organization["name"] for organization in organizations)
        }

    def granted_organization_names(self, metadata: Mapping[str, Any]) -> list[str] | None:
        names = metadata.get("organization_names")
        if isinstance(names, list):
            return names
        # Installed before a grant could cover several organizations.
        name = metadata.get("organization_name")
        return [name] if isinstance(name, str) else []

    def revoke_request(
        self, refresh_token: str, client_id: str, client_secret: str
    ) -> dict[str, Any]:
        return {
            "data": {"token": refresh_token, "client_id": client_id, "client_secret": client_secret}
        }


PLANETSCALE = PlanetScaleOAuthApp()
