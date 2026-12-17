from __future__ import annotations

from typing import Any

from sentry.integrations.seer_context.oauth import SeerContextOAuthApp, SeerContextOrganization
from sentry.integrations.types import IntegrationProviderSlug

LINEAR_GRAPHQL_URL = "https://api.linear.app/graphql"
LINEAR_TOKEN_URL = "https://api.linear.app/oauth/token"
# This endpoint only exposes read tools, whatever the token itself is allowed to do.
# See https://linear.app/docs/mcp.
LINEAR_MCP_URL = "https://mcp.linear.app/mcp/readonly"

_WORKSPACE_QUERY = "query SentrySeerConnectionCheck { organization { id name } }"

# In priority order: reauthorizing also fixes a permissions problem, so ask for it first.
_ERROR_STATUSES = {"AUTHENTICATION_ERROR": 401, "FORBIDDEN": 403}


def _errors(body: Any) -> list[Any]:
    errors = body.get("errors") if isinstance(body, dict) else None
    return errors if isinstance(errors, list) else []


class LinearOAuthApp(SeerContextOAuthApp):
    key = IntegrationProviderSlug.LINEAR.value
    name = "Linear"
    api_url = LINEAR_MCP_URL
    authorize_url = "https://linear.app/oauth/authorize"
    token_url = LINEAR_TOKEN_URL
    revoke_url = "https://api.linear.app/oauth/revoke"
    organizations_url = LINEAR_GRAPHQL_URL
    scopes = ("read", "write")
    client_id_setting = "LINEAR_CLIENT_ID"
    client_secret_setting = "LINEAR_CLIENT_SECRET"
    organization_noun = "workspace"
    permissions_error = (
        "The app can't read your Linear workspace. Check its access in Linear's application "
        "settings."
    )
    # Linear returns 400 when the token has already been revoked.
    revoke_success_statuses = frozenset({200, 400})

    @property
    def authorization_error(self) -> str:
        return "Linear authorization failed. Authorize your workspace again."

    def authorize_params(self) -> dict[str, str]:
        return {
            # Linear expects a comma-separated scope list.
            "scope": ",".join(self.scopes),
            # The grant belongs to the workspace's app user, not the person who authorizes it.
            "actor": "app",
            "prompt": "consent",
        }

    def token_request(
        self, params: dict[str, str], client_id: str, client_secret: str
    ) -> dict[str, Any]:
        return {
            "data": {**params, "client_id": client_id, "client_secret": client_secret},
            "headers": {"Accept": "application/json"},
        }

    def scope_is_valid(self, body: dict[str, Any]) -> bool:
        scope = body.get("scope")
        # Older Linear apps return scopes as an array rather than a space-separated string.
        scopes = scope.replace(",", " ").split() if isinstance(scope, str) else scope
        return (
            isinstance(scopes, list)
            and all(isinstance(s, str) for s in scopes)
            and sorted(scopes) == sorted(self.scopes)
        )

    def organizations_request(self) -> dict[str, Any]:
        return {"method": "POST", "json": {"query": _WORKSPACE_QUERY}}

    def organizations_error_status(self, body: Any) -> int | None:
        codes = set()
        for error in _errors(body):
            extensions = error.get("extensions") if isinstance(error, dict) else None
            codes.add(extensions.get("code") if isinstance(extensions, dict) else None)
        return next((status for code, status in _ERROR_STATUSES.items() if code in codes), None)

    def organizations(self, body: Any) -> list[Any] | None:
        # The query reads a single object, so any error means the check didn't pass.
        if not isinstance(body, dict) or _errors(body):
            return None
        data = body.get("data")
        organization = data.get("organization") if isinstance(data, dict) else None
        # A grant covers exactly one workspace, so Linear never lists several.
        return [organization] if isinstance(organization, dict) else None

    def parse_organization(self, organization: dict[str, Any]) -> SeerContextOrganization | None:
        workspace_id = organization.get("id")
        name = organization.get("name")
        if not isinstance(workspace_id, str) or not workspace_id:
            return None
        if not isinstance(name, str) or not name:
            return None
        return {"external_id": workspace_id, "name": name}

    def organization_metadata(self, organizations: list[SeerContextOrganization]) -> dict[str, Any]:
        # A Linear grant covers one workspace.
        [organization] = organizations
        return {"workspace_id": organization["external_id"]}

    def revoke_request(
        self, refresh_token: str, client_id: str, client_secret: str
    ) -> dict[str, Any]:
        return {"data": {"token": refresh_token, "token_type_hint": "refresh_token"}}


LINEAR = LinearOAuthApp()
