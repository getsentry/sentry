from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse

import responses
from django.urls import reverse

from sentry.integrations.atlassian_forge.invocation_token import (
    ForgeInvocation,
    ForgeInvocationTokenError,
)
from sentry.integrations.bitbucket.forge.configure_link_endpoint import FORGE_CONFIGURE_LINK_SALT
from sentry.models.organization import OrganizationStatus
from sentry.models.organizationmapping import OrganizationMapping
from sentry.testutils.cases import APITestCase
from sentry.testutils.silo import control_silo_test
from sentry.utils.signing import unsign

WORKSPACE_UUID = "{b7ea02c9-0871-4858-a2a6-a190d7de977c}"
INSTALLATION_ID = "ari:cloud:ecosystem::installation/test"
PERMISSION_URL = f"https://api.bitbucket.org/2.0/user/workspaces/{WORKSPACE_UUID}/permission"


def _mock_permission(permission: str) -> None:
    responses.add(
        responses.GET,
        PERMISSION_URL,
        json={
            "type": "workspace_membership",
            "permission": permission,
            "workspace": {"type": "workspace", "uuid": WORKSPACE_UUID, "slug": "acme"},
        },
    )


def _invocation(**overrides: str | None) -> ForgeInvocation:
    fields: dict[str, str | None] = {
        "app_id": "ari:cloud:ecosystem::app/test",
        "installation_id": INSTALLATION_ID,
        "api_base_url": "https://api.bitbucket.org",
        "cloud_id": None,
        "environment_type": "DEVELOPMENT",
        "module_key": "sentry-settings",
        "principal": "admin-account-id",
        "workspace_id": WORKSPACE_UUID,
    }
    fields.update(overrides)
    return ForgeInvocation(**fields)  # type: ignore[arg-type]


@control_silo_test
@patch("sentry.integrations.atlassian_forge.invocation_token.verify_forge_invocation_token")
class BitbucketForgeConfigureLinkEndpointTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.url = reverse("sentry-extensions-bitbucket-forge-configure-link")
        self.headers = {"Authorization": "Bearer fit", "X-Forge-OAuth-User": "user-token"}
        self.body = {"organizationSlug": self.organization.slug}

    def request(
        self, body: dict[str, str] | None = None, headers: dict[str, str] | None = None
    ) -> Any:
        return self.client.post(
            self.url,
            data=self.body if body is None else body,
            format="json",
            headers=self.headers if headers is None else headers,
        )

    def create_forge_integration(self, installation_id: str = INSTALLATION_ID) -> None:
        self.create_provider_integration(
            provider="bitbucket",
            external_id=WORKSPACE_UUID,
            metadata={"forge": {"installation_id": installation_id}},
        )

    @responses.activate
    def test_returns_signed_link_for_workspace_admin(self, mock_verify: MagicMock) -> None:
        self.create_forge_integration()
        mock_verify.return_value = _invocation()
        _mock_permission("owner")

        response = self.request()

        assert response.status_code == 200
        # Asked as the caller, not as the app.
        assert responses.calls[0].request.headers["Authorization"] == "Bearer user-token"
        link = urlparse(response.data["link"])
        assert link.path == "/extensions/bitbucket/link/"
        query = parse_qs(link.query)
        assert query["organization"] == [self.organization.slug]
        signed_params = query["signed_params"][0]
        assert unsign(signed_params, salt=FORGE_CONFIGURE_LINK_SALT) == {
            "external_id": WORKSPACE_UUID,
            "organization_id": self.organization.id,
        }
        assert response.data["organization"] == {"slug": self.organization.slug}

    @responses.activate
    def test_requires_an_organization(self, mock_verify: MagicMock) -> None:
        self.create_forge_integration()
        mock_verify.return_value = _invocation()
        _mock_permission("owner")

        assert self.request(body={}).status_code == 400
        assert self.request(body={"organizationSlug": ""}).status_code == 400

        response = self.request(body={"organizationSlug": "does-not-exist"})
        assert response.status_code == 404
        assert response.data["detail"] == "Sentry organization not found"

        OrganizationMapping.objects.filter(organization_id=self.organization.id).update(
            status=OrganizationStatus.PENDING_DELETION
        )
        assert self.request().status_code == 404

    @responses.activate
    def test_requires_a_workspace_admin(self, mock_verify: MagicMock) -> None:
        self.create_forge_integration()
        mock_verify.return_value = _invocation()

        _mock_permission("member")
        assert self.request().status_code == 403

        assert self.request(headers={"Authorization": "Bearer fit"}).status_code == 403

        # Someone outside the workspace.
        responses.replace(responses.GET, PERMISSION_URL, status=404)
        assert self.request().status_code == 403

        responses.replace(responses.GET, PERMISSION_URL, status=500)
        assert self.request().status_code == 502
        responses.replace(responses.GET, PERMISSION_URL, body="<html>", status=200)
        assert self.request().status_code == 502

    @responses.activate
    def test_rejects_bad_requests(self, mock_verify: MagicMock) -> None:
        mock_verify.side_effect = ForgeInvocationTokenError("bad")
        assert self.request().status_code == 401
        mock_verify.side_effect = None

        mock_verify.return_value = _invocation(module_key="installation")
        assert self.request().status_code == 403

        mock_verify.return_value = _invocation(principal=None)
        assert self.request().status_code == 403

        mock_verify.return_value = _invocation(workspace_id=None)
        assert self.request().status_code == 400

        mock_verify.return_value = _invocation(api_base_url="https://attacker.example.com")
        assert self.request().status_code == 400

        # Not installed yet, or installed by another app or an earlier installation.
        mock_verify.return_value = _invocation()
        _mock_permission("owner")
        assert self.request().status_code == 404
        self.create_forge_integration(installation_id="ari:cloud:ecosystem::installation/old")
        assert self.request().status_code == 404
