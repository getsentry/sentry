from __future__ import annotations

from unittest.mock import MagicMock, patch
from uuid import uuid4

import responses
from django.http import HttpRequest, HttpResponse
from django.http.response import HttpResponseBase
from django.test import RequestFactory, override_settings
from django.urls import reverse

from sentry.hybridcloud.models.webhookpayload import WebhookPayload
from sentry.hybridcloud.tasks.deliver_webhooks import perform_cell_request
from sentry.integrations.atlassian_forge.invocation_token import (
    ForgeInvocation,
    ForgeInvocationTokenError,
)
from sentry.integrations.middleware.hybrid_cloud.parser import SHED_INBOUND_KILLSWITCH
from sentry.integrations.models.integration import Integration
from sentry.middleware.integrations.parsers.bitbucket import BitbucketRequestParser
from sentry.models.organizationmapping import OrganizationMapping
from sentry.silo.base import SiloMode
from sentry.silo.util import WEBHOOK_DELIVERY_SIGNATURE_HEADER, verify_webhook_delivery_signature
from sentry.testutils.cases import TestCase
from sentry.testutils.cell import override_cells
from sentry.testutils.helpers.options import override_options
from sentry.testutils.outbox import assert_no_webhook_payloads, assert_webhook_payloads_for_mailbox
from sentry.testutils.silo import control_silo_test
from sentry.types.cell import Cell
from sentry.utils import json

cell = Cell("us", 1, "http://us.testserver")
cell_config = (cell,)


@control_silo_test
class BitbucketRequestParserTest(TestCase):
    def get_response(self, req: HttpRequest) -> HttpResponse:
        return HttpResponse(status=200, content="passthrough")

    factory = RequestFactory()
    cell = Cell("us", 1, "https://us.testserver")
    cell_config = (cell,)

    def get_integration(self) -> Integration:
        return self.create_integration(
            organization=self.organization, external_id="bitbucket:1", provider="bitbucket"
        )

    @override_settings(SILO_MODE=SiloMode.CONTROL)
    @override_cells(cell_config)
    def test_routing_endpoints(self) -> None:
        self.get_integration()
        control_routes = [
            reverse("sentry-extensions-bitbucket-descriptor"),
            reverse("sentry-extensions-bitbucket-installed"),
            reverse("sentry-extensions-bitbucket-uninstalled"),
        ]
        for route in control_routes:
            request = self.factory.post(route)
            parser = BitbucketRequestParser(request=request, response_handler=self.get_response)
            response = parser.get_response()

            assert isinstance(response, HttpResponse)
            assert response.status_code == 200
            assert response.content == b"passthrough"
            assert_no_webhook_payloads()

    @override_settings(SILO_MODE=SiloMode.CONTROL)
    @override_cells(cell_config)
    def test_routing_webhook_no_cells(self) -> None:
        cell_route = reverse(
            "sentry-extensions-bitbucket-webhook", kwargs={"organization_id": self.organization.id}
        )
        request = self.factory.post(cell_route)
        parser = BitbucketRequestParser(request=request, response_handler=self.get_response)

        # Missing cell
        OrganizationMapping.objects.get(organization_id=self.organization.id).update(cell_name="eu")
        response = parser.get_response()

        assert isinstance(response, HttpResponse)
        assert response.status_code == 200
        assert response.content == b"passthrough"
        assert_no_webhook_payloads()

    @override_settings(SILO_MODE=SiloMode.CONTROL)
    @override_cells(cell_config)
    def test_routing_webhook_with_cells(self) -> None:
        self.get_integration()
        cell_route = reverse(
            "sentry-extensions-bitbucket-webhook", kwargs={"organization_id": self.organization.id}
        )
        request = self.factory.post(cell_route)
        parser = BitbucketRequestParser(request=request, response_handler=self.get_response)

        response = parser.get_response()
        assert isinstance(response, HttpResponse)
        assert response.status_code == 202
        assert response.content == b""
        assert_webhook_payloads_for_mailbox(
            request=request,
            mailbox_name=f"bitbucket:{self.organization.id}",
            cell_names=[self.cell.name],
        )


WORKSPACE_UUID = "{11111111-2222-3333-4444-555555555555}"
INSTALLATION_ID = "ari:cloud:ecosystem::installation/test"
PUSH_EVENT = {
    "workspace": {"uuid": WORKSPACE_UUID.strip("{}")},
    "repository": {"uuid": "66666666-7777-8888-9999-000000000000"},
    "push": {"commits": []},
}


@control_silo_test
@override_settings(SENTRY_SUBNET_SECRET="secret")
@patch("sentry.integrations.atlassian_forge.invocation_token.verify_forge_invocation_token")
class BitbucketForgePushParserTest(TestCase):
    factory = RequestFactory()

    def setUp(self) -> None:
        super().setUp()
        self.path = reverse("sentry-extensions-bitbucket-forge-push")
        self.enterContext(override_cells(cell_config))
        self.organization = self.create_organization(owner=self.user, cell="us")
        self.integration = self.create_integration(
            organization=self.organization,
            external_id=WORKSPACE_UUID,
            provider="bitbucket",
            metadata={"forge": {"installation_id": INSTALLATION_ID}},
        )

    def post(self, mock_verify: MagicMock, **invocation: str) -> HttpResponseBase:
        mock_verify.return_value = ForgeInvocation(
            app_id="ari:cloud:ecosystem::app/test",
            installation_id=invocation.get("installation_id", INSTALLATION_ID),
            api_base_url="https://api.bitbucket.org",
            cloud_id=None,
            environment_type="DEVELOPMENT",
            module_key=invocation.get("module_key", "repository-push"),
            principal=None,
            workspace_id=invocation.get("workspace_id", WORKSPACE_UUID.strip("{}")),
        )
        request = self.factory.post(
            path=self.path,
            data=PUSH_EVENT,
            content_type="application/json",
            headers={
                "Authorization": "Bearer fit",
                "X-Forge-OAuth-System": "system-token",
                WEBHOOK_DELIVERY_SIGNATURE_HEADER: "v0=forged",
            },
        )
        return BitbucketRequestParser(request, lambda _: HttpResponse(status=200)).get_response()

    @responses.activate
    def test_delivers_signed_event_without_forge_tokens(self, mock_verify: MagicMock) -> None:
        assert self.post(mock_verify).status_code == 202

        payload = WebhookPayload.objects.get()
        assert payload.mailbox_name == f"bitbucket:us:forge-{self.integration.id}"

        responses.add(responses.POST, f"http://us.testserver{self.path}", status=202)
        perform_cell_request(cell, payload)

        delivered = responses.calls[0].request
        headers = delivered.headers
        assert json.loads(delivered.body) == PUSH_EVENT
        assert verify_webhook_delivery_signature(
            self.path,
            headers["Authorization"],
            delivered.body,
            headers[WEBHOOK_DELIVERY_SIGNATURE_HEADER],
        )
        assert "X-Forge-OAuth-System" not in headers

    @override_options({SHED_INBOUND_KILLSWITCH: [{"provider": "bitbucket"}]})
    def test_shed_answers_202_so_forge_does_not_retry(self, mock_verify: MagicMock) -> None:
        assert self.post(mock_verify).status_code == 202
        mock_verify.assert_not_called()
        assert_no_webhook_payloads()

    def test_shed_for_one_integration_answers_202(self, mock_verify: MagicMock) -> None:
        shed = [{"provider": "bitbucket", "integration_id": str(self.integration.id)}]
        with override_options({SHED_INBOUND_KILLSWITCH: shed}):
            assert self.post(mock_verify).status_code == 202
        assert_no_webhook_payloads()

    @override_settings(SENTRY_SUBNET_SECRET="")
    def test_asks_forge_to_retry_when_it_cannot_sign(self, mock_verify: MagicMock) -> None:
        assert self.post(mock_verify).status_code == 503
        assert_no_webhook_payloads()

    def test_drops_unverified_or_unowned_events(self, mock_verify: MagicMock) -> None:
        mock_verify.side_effect = ForgeInvocationTokenError("bad")
        assert self.post(mock_verify).status_code == 401
        mock_verify.side_effect = None

        # Another module of the app.
        assert self.post(mock_verify, module_key="installation").status_code == 403
        # Another app installed on the same workspace.
        assert self.post(mock_verify, installation_id="other").status_code == 202
        # A workspace with no Forge-backed integration.
        assert self.post(mock_verify, workspace_id=str(uuid4())).status_code == 202
        # A token that doesn't name a workspace, even if the unsigned body does.
        assert self.post(mock_verify, workspace_id="").status_code == 202
        assert_no_webhook_payloads()
