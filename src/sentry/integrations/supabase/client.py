from __future__ import annotations

from base64 import b64encode
from typing import Any

from sentry.integrations.seer_context.oauth import SeerContextOAuthApp, SeerContextOrganization
from sentry.integrations.types import IntegrationProviderSlug

SUPABASE_API_URL = "https://api.supabase.com/v1"


class SupabaseOAuthApp(SeerContextOAuthApp):
    key = IntegrationProviderSlug.SUPABASE.value
    name = "Supabase"
    api_url = SUPABASE_API_URL
    authorize_url = f"{SUPABASE_API_URL}/oauth/authorize"
    token_url = f"{SUPABASE_API_URL}/oauth/token"
    revoke_url = f"{SUPABASE_API_URL}/oauth/revoke"
    organizations_url = f"{SUPABASE_API_URL}/organizations"
    scopes = ("organizations:read", "projects:read", "analytics:read")
    client_id_setting = "SUPABASE_FOR_SEER_CLIENT_ID"
    client_secret_setting = "SUPABASE_FOR_SEER_CLIENT_SECRET"
    permissions_error = (
        "In the Supabase OAuth app settings, set Analytics, Organizations, and Projects "
        "to Read-only and all other permissions to No access. Save the changes, then connect again."
    )
    # Supabase documents 201 for token exchanges; some deployments return 200.
    token_success_statuses = frozenset({200, 201})
    revoke_success_statuses = frozenset({200, 204})

    def token_request(
        self, params: dict[str, str], client_id: str, client_secret: str
    ) -> dict[str, Any]:
        credentials = b64encode(f"{client_id}:{client_secret}".encode()).decode()
        return {
            "data": params,
            "headers": {"Accept": "application/json", "Authorization": f"Basic {credentials}"},
        }

    def scope_is_valid(self, body: dict[str, Any]) -> bool:
        # Supabase's documented response omits scope. If it supplies one, don't silently
        # accept missing permissions or a broader grant than our observability app needs.
        if "scope" not in body:
            return True
        return isinstance(body["scope"], str) and set(body["scope"].split()) == set(self.scopes)

    def organizations(self, body: Any) -> list[Any] | None:
        return body if isinstance(body, list) else None

    def parse_organization(self, organization: dict[str, Any]) -> SeerContextOrganization | None:
        slug = organization.get("slug")
        name = organization.get("name")
        if not isinstance(slug, str) or not slug or not isinstance(name, str) or not name:
            return None
        return {"external_id": slug, "name": name}

    def organization_metadata(self, organizations: list[SeerContextOrganization]) -> dict[str, Any]:
        # A Supabase grant covers one organization.
        [organization] = organizations
        return {"organization_slug": organization["external_id"]}

    def revoke_request(
        self, refresh_token: str, client_id: str, client_secret: str
    ) -> dict[str, Any]:
        return {
            "json": {
                "client_id": client_id,
                "client_secret": client_secret,
                "refresh_token": refresh_token,
            }
        }


SUPABASE = SupabaseOAuthApp()
