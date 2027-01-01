from __future__ import annotations

from base64 import b64encode
from collections.abc import Mapping
from typing import Any

from requests import RequestException

from sentry.exceptions import RestrictedIPAddress
from sentry.http import safe_urlopen
from sentry.integrations.seer_context.oauth import SeerContextOAuthApp, SeerContextOrganization
from sentry.integrations.types import IntegrationProviderSlug
from sentry.shared_integrations.exceptions import IntegrationConfigurationError

VERCEL_API_URL = "https://api.vercel.com"
TEAMS_PER_PAGE = 100


class VercelSeerOAuthApp(SeerContextOAuthApp):
    """The Vercel App that gives Seer read-only access to one team.

    It shares nothing with the `vercel` integration, whose token can write environment
    variables.
    """

    key = IntegrationProviderSlug.VERCEL_SEER.value
    name = "Vercel"
    api_url = VERCEL_API_URL
    # https://vercel.com/docs/sign-in-with-vercel/authorization-server-api
    authorize_url = "https://vercel.com/oauth/authorize"
    token_url = f"{VERCEL_API_URL}/login/oauth/token"
    revoke_url = f"{VERCEL_API_URL}/login/oauth/token/revoke"
    organizations_url = f"{VERCEL_API_URL}/v2/teams"
    # Only the OpenID scopes are requested. API permissions are set on the Vercel App.
    scopes = ("openid", "offline_access")
    client_id_setting = "VERCEL_FOR_SEER_CLIENT_ID"
    client_secret_setting = "VERCEL_FOR_SEER_CLIENT_SECRET"
    organization_noun = "team"
    permissions_error = (
        "Vercel did not grant the access Seer needs. In the Vercel App settings, turn on "
        "offline_access and set every API permission to Read Only. Save the changes, then "
        "connect again."
    )
    # Vercel lists no teams, rather than returning an error, when the app has no API permissions.
    no_organizations_error = (
        "Vercel didn't share a team with Sentry. If the Vercel authorization screen asked for a "
        "team, select one you belong to, then connect again. If it didn't, the Vercel App is "
        "missing its API permissions."
    )
    no_granted_organizations_error = (
        "Seer can't read projects in any of your Vercel teams. On the Vercel authorization "
        "screen, select a team whose projects you can access, then connect again."
    )
    multiple_organizations_error = (
        "Seer can connect to one Vercel team, but this authorization covers several. On the "
        "Vercel authorization screen, select one team, then connect again."
    )
    too_many_organizations_error = (
        "Your Vercel user belongs to too many teams for Sentry to check which one you "
        "selected. Connect with a Vercel user that belongs to fewer teams."
    )

    def authorize_params(self) -> dict[str, str]:
        return {
            "scope": " ".join(self.scopes),
            # Vercel otherwise skips the screen where the user selects a team when they have
            # already authorized the app.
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
        # Vercel doesn't document whether the response lists API permissions. Its API
        # reference names them like "read:project" and "read-write:project", so refuse any
        # that isn't clearly read-only.
        scope = body.get("scope")
        if not isinstance(scope, str):
            return False
        granted = set(scope.split())
        required = set(self.scopes)
        return required <= granted and all(s.startswith("read:") for s in granted - required)

    def organizations(self, body: Any) -> list[Any] | None:
        teams = body.get("teams") if isinstance(body, dict) else None
        return teams if isinstance(teams, list) else None

    def organizations_error_status(self, body: Any) -> int | None:
        # Vercel rejects an invalid token with a 403, the status of a missing permission.
        error = body.get("error") if isinstance(body, dict) else None
        return 401 if isinstance(error, dict) and error.get("invalidToken") is True else None

    def organizations_query(self, previous_body: Any | None) -> dict[str, Any] | None:
        if previous_body is None:
            return {"limit": TEAMS_PER_PAGE}
        pagination = previous_body.get("pagination") if isinstance(previous_body, dict) else None
        if not isinstance(pagination, dict):
            raise IntegrationConfigurationError(self.response_error)
        # The timestamp to list the next, older teams from.
        until = pagination.get("next")
        if until is None:
            return None
        if type(until) is not int:
            raise IntegrationConfigurationError(self.response_error)
        return {"limit": TEAMS_PER_PAGE, "until": until}

    def parse_organization(self, organization: dict[str, Any]) -> SeerContextOrganization | None:
        team_id = organization.get("id")
        # A team without a name still has a slug.
        name = organization.get("name") or organization.get("slug")
        if (
            not isinstance(team_id, str)
            # Seer refuses a connection whose team id has any other form.
            or not team_id.startswith("team_")
            or not isinstance(name, str)
            or not name
        ):
            return None
        return {"external_id": team_id, "name": name}

    def granted_organizations(
        self, access_token: str, organizations: list[SeerContextOrganization]
    ) -> list[SeerContextOrganization]:
        # The list is documented as every team the user belongs to, not only the one
        # selected on the authorization screen.
        return [
            team
            for team in organizations
            if self._can_read_projects(access_token, team["external_id"])
        ]

    def _can_read_projects(self, access_token: str, team_id: str) -> bool:
        try:
            response = safe_urlopen(
                f"{self.api_url}/v10/projects",
                params={"teamId": team_id, "limit": 1},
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
        # A connection covers one team.
        [team] = organizations
        return {"team_id": team["external_id"]}

    def granted_organization_names(self, metadata: Mapping[str, Any]) -> list[str] | None:
        # Vercel's API addresses a team by id. Without one, an empty list makes Seer refuse
        # the connection, whereas None would mean no limit.
        team_id = metadata.get("team_id")
        return [team_id] if isinstance(team_id, str) and team_id else []

    def revoke_request(
        self, refresh_token: str, client_id: str, client_secret: str
    ) -> dict[str, Any]:
        credentials = b64encode(f"{client_id}:{client_secret}".encode()).decode()
        return {
            "data": {"token": refresh_token},
            "headers": {"Authorization": f"Basic {credentials}"},
        }


VERCEL_SEER = VercelSeerOAuthApp()
