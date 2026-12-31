from collections.abc import Iterator
from typing import Any

import pytest
import responses
from django.test import override_settings

from sentry.integrations.linear.client import LINEAR
from sentry.integrations.models.integration import Integration
from sentry.shared_integrations.exceptions import IntegrationConfigurationError
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.silo import control_silo_test
from tests.sentry.integrations.seer_context.test_base import LINEAR_SPEC

# Shared OAuth behaviour is tested in tests/sentry/integrations/seer_context/.


@pytest.fixture(autouse=True)
def linear_settings() -> Iterator[None]:
    with override_settings(**LINEAR_SPEC.settings):
        yield


def test_endpoints() -> None:
    # The shared tests read URLs from the app, so a wrong URL would only fail here.
    assert LINEAR.api_url == "https://mcp.linear.app/mcp/readonly"
    assert LINEAR.authorize_url == "https://linear.app/oauth/authorize"
    assert LINEAR.token_url == "https://api.linear.app/oauth/token"
    assert LINEAR.revoke_url == "https://api.linear.app/oauth/revoke"
    assert LINEAR.organizations_url == "https://api.linear.app/graphql"


def test_messages_call_the_organization_a_workspace() -> None:
    assert LINEAR.organization_noun == "workspace"
    assert LINEAR.authorization_error == (
        "Linear authorization failed. Authorize your workspace again."
    )


def test_requests_read_write_workspace_app_authorization() -> None:
    assert LINEAR.authorize_params() == {
        "scope": "read,write",
        "actor": "app",
        "prompt": "consent",
    }


@responses.activate
@pytest.mark.parametrize("scope", ["read write", "write,read", "read, write", ["write", "read"]])
def test_accepts_read_write_scopes_in_any_format(scope: Any) -> None:
    responses.add(responses.POST, LINEAR.token_url, json=LINEAR_SPEC.token_response(scope=scope))
    assert LINEAR.refresh_access_token("refresh-token").access_token.get_secret_value() == (
        "linear-access-token"
    )


@responses.activate
@pytest.mark.parametrize(
    "scope",
    [
        None,
        "",
        "read",
        "write",
        "read write admin",
        ["read"],
        ["read", "write", "admin"],
        ["read", 1],
        [None, "write"],
    ],
)
def test_rejects_other_scopes(scope: Any) -> None:
    responses.add(responses.POST, LINEAR.token_url, json=LINEAR_SPEC.token_response(scope=scope))
    with pytest.raises(IntegrationConfigurationError) as excinfo:
        LINEAR.refresh_access_token("refresh-token")
    assert str(excinfo.value) == LINEAR.permissions_error


@responses.activate
def test_reads_the_workspace_with_a_graphql_query() -> None:
    responses.add(
        responses.POST,
        LINEAR.organizations_url,
        json={"data": {"organization": {"id": "ws", "name": "Example"}}},
    )
    assert LINEAR.fetch_organizations("token") == [{"external_id": "ws", "name": "Example"}]
    request = responses.calls[0].request
    assert request.headers["Authorization"] == "Bearer token"
    assert b"organization { id name }" in request.body


@responses.activate
# Linear reports GraphQL errors in the body with a 200 or a 400.
@pytest.mark.parametrize("status", [200, 400])
@pytest.mark.parametrize(
    ("code", "message"),
    [
        ("AUTHENTICATION_ERROR", "authorization_error"),
        ("FORBIDDEN", "permissions_error"),
        ("INTERNAL_SERVER_ERROR", "response_error"),
    ],
)
def test_reads_errors_from_the_graphql_response_body(status: int, code: str, message: str) -> None:
    responses.add(
        responses.POST,
        LINEAR.organizations_url,
        status=status,
        json={
            "data": {"organization": {"id": "ws", "name": "Example"}},
            "errors": [{"message": "Do not expose provider details", "extensions": {"code": code}}],
        },
    )
    with pytest.raises(IntegrationConfigurationError) as excinfo:
        LINEAR.fetch_organizations("token")
    assert str(excinfo.value) == getattr(LINEAR, message)


@responses.activate
def test_authorization_error_wins_over_permissions_error() -> None:
    errors = [
        {"extensions": {"code": "FORBIDDEN"}},
        {"extensions": {"code": "AUTHENTICATION_ERROR"}},
    ]
    responses.add(responses.POST, LINEAR.organizations_url, json={"errors": errors})
    with pytest.raises(IntegrationConfigurationError) as excinfo:
        LINEAR.fetch_organizations("token")
    assert str(excinfo.value) == LINEAR.authorization_error


@control_silo_test
@override_settings(**LINEAR_SPEC.settings)
@freeze_time("2025-01-01T00:00:00Z")
class ExistingInstallationTest(TestCase):
    """Installations created before Linear used the shared Seer Context code."""

    def create_legacy_grant(self) -> Integration:
        return self.create_integration(
            organization=self.organization,
            provider="linear",
            external_id="ws",
            name="Linear (Example)",
            metadata={
                "workspace_id": "ws",
                "app_user_id": "app-user-id",
                "access_token": "app-token",
                "refresh_token": "app-refresh-token",
                "expires_at": "2025-01-01T00:04:00+00:00",
                "scopes": ["read", "write"],
            },
        )

    @responses.activate
    def test_refresh_keeps_legacy_metadata(self) -> None:
        integration = self.create_legacy_grant()
        responses.add(responses.POST, LINEAR.token_url, json=LINEAR_SPEC.token_response())
        installation = integration.get_installation(organization_id=self.organization.id)

        token = installation.get_client().get_access_token()

        assert token is not None
        assert token["access_token"] == "linear-access-token"
        integration.refresh_from_db()
        assert integration.metadata["workspace_id"] == "ws"
        assert integration.metadata["app_user_id"] == "app-user-id"
        assert integration.metadata["refresh_token"] == "linear-refresh-token"

    @responses.activate
    def test_uninstall_revokes_with_the_stored_refresh_token(self) -> None:
        integration = self.create_legacy_grant()
        responses.add(
            responses.POST,
            LINEAR.revoke_url,
            match=[LINEAR_SPEC.revoke_matcher("app-refresh-token")],
        )

        integration.get_installation(organization_id=self.organization.id).uninstall()

        integration.refresh_from_db()
        assert len(responses.calls) == 1
        assert "access_token" not in integration.metadata
        assert "refresh_token" not in integration.metadata
        assert integration.metadata["workspace_id"] == "ws"
