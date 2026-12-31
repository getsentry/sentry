from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from django.http.request import HttpRequest

from sentry.auth.exceptions import IdentityNotValid
from sentry.auth.providers.oauth2 import OAuth2Callback, OAuth2Login, OAuth2Provider
from sentry.auth.services.auth.model import RpcAuthProvider
from sentry.auth.view import AuthView
from sentry.integrations.types import IntegrationProviderSlug
from sentry.models.authidentity import AuthIdentity
from sentry.organizations.services.organization.model import RpcOrganization
from sentry.plugins.base.response import DeferredResponse

from .client import GitHubApiError, GitHubClient
from .constants import ACCESS_TOKEN_URL, AUTHORIZE_URL, CLIENT_ID, CLIENT_SECRET, SCOPE
from .views import FetchUser, SelectOrganization, github_configure_view


class GitHubOAuth2Provider(OAuth2Provider):
    access_token_url = ACCESS_TOKEN_URL
    authorize_url = AUTHORIZE_URL
    name = "GitHub"
    key = IntegrationProviderSlug.GITHUB.value

    def get_client_id(self) -> str:
        assert isinstance(CLIENT_ID, str)
        return CLIENT_ID

    def get_client_secret(self) -> str:
        assert isinstance(CLIENT_SECRET, str)
        return CLIENT_SECRET

    def __init__(self, org: RpcOrganization | dict[str, Any] | None = None, **config: Any) -> None:
        super().__init__(**config)
        self.org = org

    def get_configure_view(
        self,
    ) -> Callable[[HttpRequest, RpcOrganization, RpcAuthProvider], DeferredResponse]:
        return github_configure_view

    def get_auth_pipeline(self) -> list[AuthView]:
        return [
            OAuth2Login(
                authorize_url=self.authorize_url, client_id=self.get_client_id(), scope=SCOPE
            ),
            OAuth2Callback(
                access_token_url=self.access_token_url,
                client_id=self.get_client_id(),
                client_secret=self.get_client_secret(),
            ),
            FetchUser(org=self.org),
        ]

    def get_setup_pipeline(self) -> list[AuthView]:
        pipeline = self.get_auth_pipeline()
        pipeline.append(SelectOrganization())
        return pipeline

    def get_refresh_token_url(self) -> str:
        return ACCESS_TOKEN_URL

    def build_config(self, state: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
        """
        On configuration, we determine which provider organization to configure SSO for
        This configuration is then stored and passed into the pipeline instances during SSO
        to determine whether the Auth'd user has the appropriate access to the provider org
        """
        return {"org": {"id": state["org"]["id"], "name": state["org"]["login"]}}

    def build_identity(self, state: Mapping[str, Any]) -> Mapping[str, Any]:
        data = state["data"]
        user_data = state["user"]
        return {
            "id": user_data["id"],
            "email": user_data["email"],
            "email_verified": user_data.get("email_verified", False),
            "name": user_data["name"],
            "data": self.get_oauth_data(data),
        }

    def refresh_identity(self, auth_identity: AuthIdentity) -> None:
        with GitHubClient(auth_identity.data["access_token"]) as client:
            try:
                if not self.org:
                    raise IdentityNotValid
                org_id = self.org.id if isinstance(self.org, RpcOrganization) else self.org["id"]
                if not client.is_org_member(org_id):
                    raise IdentityNotValid
            except GitHubApiError as e:
                # GitHub didn't answer (0), throttled us, or had an outage. That says nothing
                # about the user, so let the caller treat it as a failed check.
                if e.is_rate_limited or e.status == 0 or e.status >= 500:
                    raise
                raise IdentityNotValid(e)
