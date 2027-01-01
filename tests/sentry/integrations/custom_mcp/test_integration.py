from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import responses
from django.urls import reverse
from django.utils import timezone
from requests import PreparedRequest
from urllib3.response import HTTPResponse

from sentry.constants import ObjectStatus
from sentry.integrations.custom_mcp.client import FLAG
from sentry.integrations.custom_mcp.integration import CustomMcpOrgMonitoringProvider
from sentry.integrations.models.integration import Integration
from sentry.integrations.services.integration import integration_service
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
        for attempt in range(4):
            redirect = self.client.post(self.url, {"name": "Docs", "url": resource}, format="json")
            assert redirect.data["status"] == "stay", redirect.data
            query = parse_qs(urlsplit(redirect.data["data"]["oauthUrl"]).query)
            assert query["client_id"] == ["registered"]
            assert query["resource"] == [resource]
            assert query["code_challenge_method"] == ["S256"]
            if attempt < 3:
                payload = [
                    {"state": "forged", "iss": issuer},
                    {"state": query["state"][0]},
                    {"state": query["state"][0], "iss": "https://other.example.org"},
                ][attempt]
                bad = self.client.post(self.url, {"code": "unused", **payload}, format="json")
                assert not any(call.request.url == issuer + "/token" for call in responses.calls)
                assert bad.status_code == 400
                assert not Integration.objects.filter(provider="custom-mcp").exists()
        self.verify.return_value = HTTPResponse(body=b'{"tool_count":7}', status=200)
        saved = self.client.post(
            self.url, {"code": "ok", "state": query["state"][0], "iss": issuer}, format="json"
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
        stale = self.client.post(
            self.url, {"code": "new", "state": state, "iss": issuer}, format="json"
        )
        assert stale.status_code == 400
        installation.refresh_from_db()
        assert installation.metadata["revision"] == "edited"

    def install_oauth(self) -> Integration:
        return self.create_integration(
            organization=self.organization,
            external_id="docs",
            name="Docs",
            provider="custom-mcp",
            metadata={
                "name": "Docs",
                "description": "",
                "url": self.data["url"],
                "headers": {},
                "auth": "oauth",
                "revision": "original",
                "expires": 1,
                "scope": "",
                "token": "old",
                "refresh_token": "rotate",
                "clientId": "registered",
                "clientSecret": "",
                "issuer": "https://login.example.com",
                "token_url": "https://login.example.com/token",
            },
        )

    @responses.activate
    def test_edit_refreshes_before_requesting_consent(self) -> None:
        server = self.install_oauth()
        self.start(server.id)
        responses.post(
            server.metadata["token_url"],
            json={"access_token": "fresh", "refresh_token": "rotated", "expires_in": 3600},
        )
        self.verify.side_effect = [
            HTTPResponse(body=b'{"error":"auth"}', status=200),
            HTTPResponse(body=b'{"tool_count":4}', status=200),
        ]
        result = self.client.post(
            self.url,
            {
                "url": self.data["url"],
                "name": "Updated",
                "auth": "oauth",
                "issuer": server.metadata["issuer"],
                "clientId": "registered",
            },
            format="json",
        )
        assert result.status_code == 200, result.data
        assert len(responses.calls) == 1
        assert "refresh_token=rotate" in responses.calls[0].request.body
        server.refresh_from_db()
        assert server.metadata["refresh_token"] == "rotated"
        assert server.metadata["token"] == "fresh"
        assert server.name == "Updated"
        assert "rotated" not in str(result.data)

    @responses.activate
    def test_only_permanent_grant_failure_requires_reconnection(self) -> None:
        server = self.install_oauth()

        def refresh() -> dict[str, str] | None:
            return integration_service.get_custom_mcp_headers(
                organization_id=self.organization.id,
                integration_id=server.id,
                revision="original",
                url=self.data["url"],
                force_refresh=True,
            )

        for status, expected in [(503, ObjectStatus.ACTIVE), (400, ObjectStatus.DISABLED)]:
            responses.post(
                server.metadata["token_url"], status=status, json={"error": "invalid_grant"}
            )
            assert refresh() is None
            server.refresh_from_db()
            assert server.status == expected
        assert refresh() is None
        assert len(responses.calls) == 2
        assert not CustomMcpOrgMonitoringProvider().build_connection(self.organization)
        self.start(server.id)
        self.verify.return_value = HTTPResponse(body=b'{"tool_count":2}', status=200)
        result = self.client.post(self.url, self.data, format="json")
        assert result.status_code == 200, result.data
        server.refresh_from_db()
        assert server.status == ObjectStatus.ACTIVE
        assert server.metadata["auth"] == "bearer"
        assert "refresh_token" not in server.metadata

    @responses.activate
    def test_rejected_old_grant_does_not_disable_reconnected_installation(self) -> None:
        server = self.install_oauth()

        def reconnect(request: PreparedRequest) -> tuple[int, dict[str, str], str]:
            server.update(
                metadata={**server.metadata, "revision": "new"}, date_updated=timezone.now()
            )
            return 400, {}, '{"error":"invalid_grant"}'

        responses.add_callback(responses.POST, server.metadata["token_url"], callback=reconnect)
        assert (
            integration_service.get_custom_mcp_headers(
                organization_id=self.organization.id,
                integration_id=server.id,
                revision="original",
                url=self.data["url"],
                force_refresh=True,
            )
            is None
        )
        server.refresh_from_db()
        assert server.status == ObjectStatus.ACTIVE
        assert server.metadata["revision"] == "new"
