"""What the shared Seer Context tests need to know about each provider's OAuth app."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import responses
from responses import matchers

from sentry.integrations.linear.client import LINEAR
from sentry.integrations.linear.integration import LinearIntegration, LinearIntegrationProvider
from sentry.integrations.planetscale.client import PLANETSCALE
from sentry.integrations.planetscale.integration import (
    PlanetScaleIntegration,
    PlanetScaleIntegrationProvider,
)
from sentry.integrations.seer_context.integration import (
    SeerContextIntegration,
    SeerContextIntegrationProvider,
)
from sentry.integrations.seer_context.oauth import SeerContextOAuthApp
from sentry.integrations.supabase.client import SUPABASE
from sentry.integrations.supabase.integration import (
    SupabaseIntegration,
    SupabaseIntegrationProvider,
)
from sentry.integrations.vercelseer.client import VERCEL_SEER
from sentry.integrations.vercelseer.integration import (
    VercelSeerIntegration,
    VercelSeerIntegrationProvider,
)

CLIENT_ID = "sentry-app-id"
CLIENT_SECRET = "sentry-app-secret"
ORGANIZATION_NAME = "Example"


@dataclass(frozen=True)
class ProviderSpec:
    app: SeerContextOAuthApp
    integration_cls: type[SeerContextIntegration]
    provider_cls: type[SeerContextIntegrationProvider]
    # The organization field that becomes the integration's external id.
    organization_id_field: str
    organization_metadata: dict[str, Any]
    wrap_organizations: Callable[[list[Any]], Any]
    # Client authentication sent to the token endpoint.
    token_client_params: dict[str, str]
    token_client_headers: dict[str, str]
    revoke_status: int
    revoke_matcher: Callable[[str], Any]
    token_status: int = 200
    token_response_extra: dict[str, Any] = field(default_factory=dict)
    # Set this if the provider's organization ids have a fixed format.
    organization_id: str | None = None
    # The request a provider makes to check that the grant covers an organization, if any.
    grant_check_url: Callable[[str], str] | None = None

    def __str__(self) -> str:
        return self.app.key

    @property
    def key(self) -> str:
        return self.app.key

    @property
    def external_id(self) -> str:
        return self.organization_id or f"{self.key}-org"

    @property
    def settings(self) -> dict[str, str]:
        return {
            self.app.client_id_setting: CLIENT_ID,
            self.app.client_secret_setting: CLIENT_SECRET,
        }

    @property
    def organizations_method(self) -> str:
        return self.app.organizations_request()["method"]

    @property
    def redirect_path(self) -> str:
        return f"/extensions/{self.key}/setup/"

    def organization(
        self, external_id: str | None = None, name: str = ORGANIZATION_NAME
    ) -> dict[str, str]:
        if external_id is None:
            external_id = self.external_id
        return {self.organization_id_field: external_id, "name": name}

    def organizations_body(self, *organizations: Any) -> Any:
        return self.wrap_organizations(list(organizations or [self.organization()]))

    def mock_grant_check(
        self, organization_name: str = ORGANIZATION_NAME, status: int = 200
    ) -> None:
        """Mock the provider's check that the grant covers the organization, if it has one."""
        if self.grant_check_url is not None:
            responses.add(
                responses.GET, self.grant_check_url(organization_name), status=status, json={}
            )

    def token_response(self, **overrides: Any) -> dict[str, Any]:
        return {
            "access_token": f"{self.key}-access-token",
            "refresh_token": f"{self.key}-refresh-token",
            "expires_in": 3600,
            "token_type": "Bearer",
            **self.token_response_extra,
            **overrides,
        }


SUPABASE_SPEC = ProviderSpec(
    app=SUPABASE,
    integration_cls=SupabaseIntegration,
    provider_cls=SupabaseIntegrationProvider,
    organization_id_field="slug",
    organization_metadata={"organization_slug": "supabase-org"},
    wrap_organizations=lambda organizations: organizations,
    token_client_params={},
    token_client_headers={"Authorization": "Basic c2VudHJ5LWFwcC1pZDpzZW50cnktYXBwLXNlY3JldA=="},
    token_status=201,
    revoke_status=204,
    revoke_matcher=lambda refresh_token: matchers.json_params_matcher(
        {"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET, "refresh_token": refresh_token}
    ),
)


def _linear_organizations(organizations: list[Any]) -> Any:
    # Linear's GraphQL query returns one workspace. Several, which a grant can't cover, are
    # given as a list, which Linear's app rejects like any other malformed response.
    organization = organizations[0] if len(organizations) == 1 else organizations or None
    return {"data": {"organization": organization}}


LINEAR_SPEC = ProviderSpec(
    app=LINEAR,
    integration_cls=LinearIntegration,
    provider_cls=LinearIntegrationProvider,
    organization_id_field="id",
    organization_metadata={"workspace_id": "linear-org"},
    wrap_organizations=_linear_organizations,
    token_client_params={"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET},
    token_client_headers={"Accept": "application/json"},
    token_response_extra={"scope": "read write"},
    revoke_status=200,
    revoke_matcher=lambda refresh_token: matchers.urlencoded_params_matcher(
        {"token": refresh_token, "token_type_hint": "refresh_token"}
    ),
)


PLANETSCALE_SPEC = ProviderSpec(
    app=PLANETSCALE,
    integration_cls=PlanetScaleIntegration,
    provider_cls=PlanetScaleIntegrationProvider,
    organization_id_field="id",
    organization_metadata={"organization_names": [ORGANIZATION_NAME]},
    wrap_organizations=lambda organizations: {"data": organizations},
    token_client_params={"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET},
    token_client_headers={},
    token_response_extra={"scope": " ".join(PLANETSCALE.scopes)},
    grant_check_url=lambda name: f"{PLANETSCALE.organizations_url}/{name}/databases",
    revoke_status=200,
    revoke_matcher=lambda refresh_token: matchers.urlencoded_params_matcher(
        {"token": refresh_token, "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET}
    ),
)

VERCEL_SEER_SPEC = ProviderSpec(
    app=VERCEL_SEER,
    integration_cls=VercelSeerIntegration,
    provider_cls=VercelSeerIntegrationProvider,
    organization_id_field="id",
    organization_id="team_example",
    organization_metadata={"team_id": "team_example"},
    wrap_organizations=lambda teams: {
        "teams": teams,
        "pagination": {"count": len(teams), "next": None, "prev": None},
    },
    token_client_params={"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET},
    token_client_headers={"Accept": "application/json"},
    token_response_extra={"scope": "openid offline_access"},
    # The team is a query parameter, so every team is checked at one URL.
    grant_check_url=lambda name: f"{VERCEL_SEER.api_url}/v10/projects",
    revoke_status=200,
    revoke_matcher=lambda refresh_token: matchers.urlencoded_params_matcher(
        {"token": refresh_token}
    ),
)

SPECS = [SUPABASE_SPEC, LINEAR_SPEC, PLANETSCALE_SPEC, VERCEL_SEER_SPEC]
