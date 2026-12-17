import pytest
import responses

from sentry.integrations.custom_mcp.oauth import begin, discover
from sentry.shared_integrations.exceptions import IntegrationConfigurationError
from sentry.testutils.cases import TestCase
from sentry.testutils.silo import control_silo_test


@control_silo_test
class CustomMcpOAuthTest(TestCase):
    @responses.activate
    def test_discovery_rejects_redirects_and_unrelated_resources(self) -> None:
        url = "https://docs.example.org/mcp"
        discovery = "https://docs.example.org/.well-known/oauth-protected-resource/mcp"
        responses.get(discovery, status=302, headers={"Location": "https://unrelated.example.org"})
        responses.get(
            discovery,
            json={
                "resource": "https://unrelated.example.org",
                "authorization_servers": ["https://login.example.org"],
            },
        )
        for _ in range(2):
            with pytest.raises(IntegrationConfigurationError):
                discover(url, None, "")

    @responses.activate
    def test_secret_is_not_sent_to_an_unrelated_issuer(self) -> None:
        issuer = "https://docs.example.org"
        responses.get(
            issuer + "/.well-known/oauth-protected-resource/mcp",
            json={"resource": issuer + "/mcp", "authorization_servers": [issuer]},
        )
        responses.get(
            issuer + "/.well-known/oauth-authorization-server",
            json={"issuer": issuer, "token_endpoint": "https://unrelated.example.org/token"},
        )
        with pytest.raises(IntegrationConfigurationError, match="issuer"):
            begin(
                {
                    "url": issuer + "/mcp",
                    "auth": "client_credentials",
                    "issuer": issuer,
                    "clientId": "id",
                    "clientSecret": "private",
                    "scope": "",
                },
                None,
            )
