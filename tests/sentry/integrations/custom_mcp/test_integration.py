from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import responses
from django.urls import reverse
from urllib3.response import HTTPResponse

from sentry.integrations.custom_mcp.client import FLAG
from sentry.integrations.custom_mcp.integration import CustomMcpOrgMonitoringProvider
from sentry.integrations.models.integration import Integration
from sentry.seer.sentry_data_models import MonitoringProviderConnectionsResponse
from sentry.testutils.cases import APITestCase
from sentry.testutils.silo import control_silo_test


@control_silo_test
class CustomMcpTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)
        self.url = reverse(
            "sentry-api-0-organization-pipeline",
            args=[self.organization.slug, "integration_pipeline"],
        )
        self.data = {
            "name": "Docs",
            "url": "https://docs.example.com/mcp",
            "auth": "bearer",
            "token": "secret-value",
        }
        self.enterContext(self.feature(FLAG))
        self.enterContext(
            patch(
                "sentry.integrations.custom_mcp.client.encrypt_access_token_for_seer",
                return_value="encrypted",
            )
        )
        self.verify = self.enterContext(
            patch("sentry.integrations.custom_mcp.client.make_signed_seer_api_request")
        )

    def start(self, integration_id: int | None = None) -> None:
        res = self.client.post(
            self.url,
            {
                "action": "initialize",
                "provider": "custom-mcp",
                "initialData": {"integrationId": integration_id} if integration_id else {},
            },
            format="json",
        )
        assert res.status_code == 200, res.data

    def test_retry_and_isolation(self) -> None:
        self.start()
        for body in (b'{"error":"auth"}', b'{"error":"connection"}'):
            self.verify.return_value = HTTPResponse(body=body, status=200)
            failed = self.client.post(self.url, self.data, format="json")
            assert failed.status_code == 400
            assert not Integration.objects.filter(provider="custom-mcp").exists()
        self.verify.return_value = HTTPResponse(body=b'{"tool_count":2}', status=200)
        for token in ("secret-value", "new-secret"):
            response = self.client.post(self.url, {**self.data, "token": token}, format="json")
            assert response.status_code == 200, response.data
            assert response.data["data"]["configData"]["toolCount"] == 2
            assert token not in str(response.data)
            assert token.encode() not in self.verify.call_args.kwargs["body"]
            if token == "secret-value":
                self.start()
        provider = CustomMcpOrgMonitoringProvider()
        connections = provider.build_connection(self.organization)
        assert len({c.integration_id for c in connections}) == 2
        wire = MonitoringProviderConnectionsResponse(connections=list(connections)).dict()
        assert all(
            not c["encrypted_auth_headers"] and c["custom_mcp"]["name"] == "Docs"
            for c in wire["connections"]
        )
        assert not provider.build_connection(self.create_organization())

        integration_id = connections[0].integration_id
        self.start(integration_id)
        edit = {**self.data, "token": ""}
        mismatch = self.client.post(
            self.url, {**edit, "integrationId": connections[1].integration_id}, format="json"
        )
        assert mismatch.status_code == 400
        moved = self.client.post(
            self.url, {**edit, "url": "https://different.example.com/mcp"}, format="json"
        )
        assert moved.status_code == 400
        renamed = self.client.post(self.url, {**edit, "name": "Handbook"}, format="json")
        assert renamed.status_code == 200
        servers = {
            c.integration_id: c.custom_mcp for c in provider.build_connection(self.organization)
        }
        assert len(servers) == 2
        assert servers[integration_id]["name"] == "Handbook"
        assert servers[integration_id]["initial_name"] == "Docs"

    def test_create_cannot_target_an_existing_installation(self) -> None:
        self.start()
        response = self.client.post(self.url, {**self.data, "integrationId": 123}, format="json")
        assert response.status_code == 400
        self.verify.assert_not_called()

    @responses.activate
    def test_automatic_authorization_and_retry(self) -> None:
        self.start()
        resource = self.data["url"]
        issuer = "https://login.example.com"
        responses.get(
            "https://docs.example.com/.well-known/oauth-protected-resource/mcp",
            json={"resource": resource, "authorization_servers": [issuer]},
        )
        responses.get(
            issuer + "/.well-known/oauth-authorization-server",
            json={
                "issuer": issuer,
                "authorization_endpoint": issuer + "/start",
                "registration_endpoint": issuer + "/new",
                "token_endpoint": issuer + "/token",
                "code_challenge_methods_supported": ["S256"],
            },
        )
        responses.post(issuer + "/new", json={"client_id": "registered"})
        responses.post(
            issuer + "/token",
            json={"access_token": "never-public", "refresh_token": "rotate", "expires_in": 300},
        )
        self.verify.return_value = HTTPResponse(body=b'{"error":"auth"}', status=200)
        for attempt in range(2):
            redirect = self.client.post(self.url, {"name": "Docs", "url": resource}, format="json")
            assert redirect.data["status"] == "stay", redirect.data
            query = parse_qs(urlsplit(redirect.data["data"]["oauthUrl"]).query)
            assert query["client_id"] == ["registered"]
            assert query["resource"] == [resource]
            assert query["code_challenge_method"] == ["S256"]
            if not attempt:
                bad = self.client.post(
                    self.url, {"code": "unused", "state": "forged"}, format="json"
                )
                assert bad.status_code == 400
                assert not Integration.objects.filter(provider="custom-mcp").exists()
        self.verify.return_value = HTTPResponse(body=b'{"tool_count":7}', status=200)
        saved = self.client.post(
            self.url, {"code": "ok", "state": query["state"][0]}, format="json"
        )
        assert saved.status_code == 200, saved.data
        assert "never-public" not in str(saved.data)
        assert "rotate" not in str(saved.data)
        installation = Integration.objects.get(provider="custom-mcp")
        assert installation.metadata["refresh_token"] == "rotate"

        self.start(installation.id)
        redirect = self.client.post(
            self.url,
            {
                "integrationId": installation.id,
                "name": "Docs",
                "url": resource,
                "auth": "oauth",
                "clientId": "registered",
                "issuer": issuer,
                "reconnect": True,
            },
            format="json",
        )
        state = parse_qs(urlsplit(redirect.data["data"]["oauthUrl"]).query)["state"][0]
        installation.update(metadata={**installation.metadata, "revision": "edited"})
        stale = self.client.post(self.url, {"code": "new", "state": state}, format="json")
        assert stale.status_code == 400
        installation.refresh_from_db()
        assert installation.metadata["revision"] == "edited"
