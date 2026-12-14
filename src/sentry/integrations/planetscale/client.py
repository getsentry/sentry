from __future__ import annotations

from datetime import timedelta
from typing import Any

from sentry.integrations.seer_context.oauth import SeerContextOAuthApp, SeerContextOrganization
from sentry.integrations.types import IntegrationProviderSlug

PLANETSCALE_API_URL = "https://api.planetscale.com/v1"
PLANETSCALE_SCOPES = ("read_organizations", "read_databases", "read_branches", "read_insights")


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
    app_scope_instructions = (
        "In the PlanetScale OAuth app settings, grant only these access scopes: "
        f"{', '.join(PLANETSCALE_SCOPES)}. Save the changes, then connect again."
    )
    multiple_organizations_error = (
        "Select exactly one organization on the PlanetScale authorization screen."
    )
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

    def organization_metadata(self, organization: SeerContextOrganization) -> dict[str, str]:
        return {"organization_name": organization["name"]}

    def revoke_request(
        self, refresh_token: str, client_id: str, client_secret: str
    ) -> dict[str, Any]:
        return {
            "data": {"token": refresh_token, "client_id": client_id, "client_secret": client_secret}
        }


PLANETSCALE = PlanetScaleOAuthApp()
