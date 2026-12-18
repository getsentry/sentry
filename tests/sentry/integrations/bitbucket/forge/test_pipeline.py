from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock
from urllib.parse import parse_qs, urlparse

import pytest
from django.urls import reverse

from sentry.integrations.bitbucket.forge.configure_link_endpoint import (
    FORGE_CONFIGURE_LINK_SALT,
    build_forge_configure_link,
)
from sentry.integrations.bitbucket.forge.pipeline import (
    BitbucketForgeConfirmInstallStep,
    BitbucketInitialDataSerializer,
)
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.integrations.pipeline import IntegrationPipeline
from sentry.pipeline.types import PipelineStepAction
from sentry.testutils.cases import APITestCase, TestCase
from sentry.testutils.silo import control_silo_test
from sentry.utils.signing import sign

WORKSPACE_UUID = "{b7ea02c9-0871-4858-a2a6-a190d7de977c}"


@control_silo_test
class BitbucketInitialDataSerializerTest(TestCase):
    def validate(self, data: dict[str, Any]) -> dict[str, Any]:
        serializer = BitbucketInitialDataSerializer(data=data)
        serializer.is_valid(raise_exception=True)
        return dict(serializer.validated_data)

    def test_connect_installs_send_no_link(self) -> None:
        assert self.validate({}) == {}

    def test_binds_forge_integration_from_link(self) -> None:
        metadata = {"domain_name": "bitbucket.org/acme", "forge": {"installation_id": "abc"}}
        self.create_provider_integration(
            provider="bitbucket", external_id=WORKSPACE_UUID, metadata=metadata
        )
        signed_params = build_forge_configure_link(WORKSPACE_UUID).split("signed_params=")[1]

        # Only the workspace name is kept, not the Forge token.
        assert self.validate({"signedParams": signed_params}) == {
            "external_id": WORKSPACE_UUID,
            "metadata": {"domain_name": "bitbucket.org/acme"},
            "forge_link": True,
        }

    def test_rejects_bad_links(self) -> None:
        # Not a Forge integration.
        self.create_provider_integration(
            provider="bitbucket", external_id=WORKSPACE_UUID, metadata={}
        )
        signed = sign(salt=FORGE_CONFIGURE_LINK_SALT, external_id=WORKSPACE_UUID)
        for signed_params in (signed, "tampered", sign(salt="other", external_id=WORKSPACE_UUID)):
            with pytest.raises(Exception):
                self.validate({"signedParams": signed_params})


@control_silo_test
class BitbucketForgeConfirmInstallStepTest(TestCase):
    def setUp(self) -> None:
        self.integration = self.create_provider_integration(
            provider="bitbucket",
            external_id=WORKSPACE_UUID,
            metadata={"domain_name": "bitbucket.org/acme", "forge": {"installation_id": "abc"}},
        )

    def confirm(self, external_id: str = WORKSPACE_UUID, state: str = "sig") -> bool:
        pipeline = MagicMock(signature="sig", organization=self.organization)
        pipeline.fetch_state.side_effect = {"external_id": external_id}.get
        result = BitbucketForgeConfirmInstallStep().handle_post(
            {"state": state}, pipeline, MagicMock()
        )
        return result.action == PipelineStepAction.ADVANCE

    def test_links_an_unlinked_workspace(self) -> None:
        assert self.confirm()

    def test_relinks_to_the_same_organization(self) -> None:
        self.create_organization_integration(
            organization_id=self.organization.id, integration=self.integration
        )
        assert self.confirm()

    def test_rejects_a_workspace_linked_to_another_organization(self) -> None:
        other = self.create_organization()
        self.create_organization_integration(organization_id=other.id, integration=self.integration)
        assert not self.confirm()

    def test_rejects_bad_state_and_missing_integrations(self) -> None:
        assert not self.confirm(state="other")
        assert not self.confirm(external_id="{11111111-2222-3333-4444-555555555555}")


@control_silo_test
class BitbucketForgeLinkPipelineTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)
        self.metadata = {
            "domain_name": "bitbucket.org/acme",
            "forge": {"installation_id": "abc", "system_token": "token"},
        }
        self.integration = self.create_provider_integration(
            provider="bitbucket", external_id=WORKSPACE_UUID, name="acme", metadata=self.metadata
        )

    def post(self, data: dict[str, Any]) -> Any:
        url = reverse(
            "sentry-api-0-organization-pipeline",
            args=[self.organization.slug, IntegrationPipeline.pipeline_name],
        )
        return self.client.post(url, data=data, format="json")

    def initialize(self) -> Any:
        query = parse_qs(urlparse(build_forge_configure_link(WORKSPACE_UUID)).query)
        return self.post(
            {
                "action": "initialize",
                "provider": "bitbucket",
                "initialData": {"signedParams": query["signed_params"][0]},
            }
        )

    def test_links_the_organization_to_the_forge_integration(self) -> None:
        resp = self.initialize()
        assert resp.status_code == 200, resp.data
        assert resp.data["step"] == "bitbucket_forge_confirm_install"
        assert resp.data["totalSteps"] == 1
        assert resp.data["data"]["workspace"] == "bitbucket.org/acme"
        assert resp.data["data"]["organization"] == self.organization.name

        resp = self.post({"state": resp.data["data"]["state"]})
        assert resp.status_code == 200, resp.data
        assert resp.data["status"] == "complete"

        org_integration = OrganizationIntegration.objects.get(integration=self.integration)
        assert org_integration.organization_id == self.organization.id
        # Linking must not overwrite what the Forge installation stored.
        self.integration.refresh_from_db()
        assert self.integration.metadata == self.metadata
        assert self.integration.name == "acme"

    def test_does_not_link_a_workspace_connected_to_another_organization(self) -> None:
        resp = self.initialize()
        other = self.create_organization()
        self.create_organization_integration(organization_id=other.id, integration=self.integration)

        resp = self.post({"state": resp.data["data"]["state"]})
        assert resp.status_code == 400
        org_integration = OrganizationIntegration.objects.get(integration=self.integration)
        assert org_integration.organization_id == other.id
