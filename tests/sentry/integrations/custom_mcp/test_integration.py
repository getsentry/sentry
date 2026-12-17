from unittest.mock import patch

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

    def start(self) -> None:
        res = self.client.post(
            self.url, {"action": "initialize", "provider": "custom-mcp"}, format="json"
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

        self.start()
        integration_id = connections[0].integration_id
        edit = {**self.data, "integrationId": integration_id, "token": ""}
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
