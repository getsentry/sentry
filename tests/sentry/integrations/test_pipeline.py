from __future__ import annotations

import logging
from collections.abc import Generator
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from django.http.response import HttpResponse

from sentry.constants import ObjectStatus
from sentry.integrations.base import IntegrationData
from sentry.integrations.example import AliasedIntegrationProvider, ExampleIntegrationProvider
from sentry.integrations.gitlab.integration import GitlabIntegrationProvider
from sentry.integrations.models.integration import Integration
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.integrations.pipeline import (
    IntegrationPipeline,
    ensure_integration,
    install_integration,
)
from sentry.integrations.types import EventLifecycleOutcome
from sentry.models.organizationmember import OrganizationMember
from sentry.organizations.absolute_url import generate_organization_url
from sentry.organizations.services.organization.serial import serialize_rpc_organization
from sentry.pipeline.types import PipelineStepAction
from sentry.shared_integrations.exceptions import IntegrationError
from sentry.silo.base import SiloMode
from sentry.testutils.asserts import assert_count_of_metric, assert_success_metric
from sentry.testutils.cases import IntegrationTestCase, TestCase
from sentry.testutils.helpers import override_options
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import assume_test_silo_mode, assume_test_silo_mode_of, control_silo_test
from sentry.users.models.identity import Identity


def naive_build_integration(data: Any) -> Any:
    return data


@control_silo_test
@patch(
    "sentry.integrations.example.ExampleIntegrationProvider.build_integration",
    side_effect=naive_build_integration,
)
class FinishPipelineTestCase(IntegrationTestCase):
    provider = ExampleIntegrationProvider
    external_id = "dummy_id-123"

    @pytest.fixture(autouse=True)
    def _modify_provider(self) -> Generator[None]:
        with patch.multiple(
            self.provider,
            needs_default_identity=False,
        ):
            yield

    def test_with_data(self, *args: Any) -> None:
        data = {
            "external_id": self.external_id,
            "name": "Name",
            "metadata": {"url": "https://example.com"},
        }
        self.pipeline.state.data = data
        resp = self.pipeline.finish_pipeline()

        assert isinstance(resp, HttpResponse)
        self.assertDialogSuccess(resp)
        assert b"document.origin);" in resp.content

        integration = Integration.objects.get(
            provider=self.provider.key, external_id=self.external_id
        )
        assert integration.name == data["name"]
        assert integration.metadata == data["metadata"]
        assert OrganizationIntegration.objects.filter(
            organization_id=self.organization.id, integration_id=integration.id
        ).exists()

    def test_does_not_log_the_config(self, *args: Any) -> None:
        integration = self.create_provider_integration(
            provider=self.provider.key, external_id=self.external_id, name="Name"
        )
        self.create_organization_integration(
            organization_id=self.organization.id,
            integration=integration,
            config={"integration_key": "secret-key"},
        )
        self.pipeline.state.data = {
            "external_id": self.external_id,
            "name": "Name",
            "metadata": {"url": "https://example.com"},
        }

        with self.assertLogs(f"sentry.integration.{self.provider.key}", logging.INFO) as logs:
            resp = self.pipeline.finish_pipeline()

        self.assertDialogSuccess(resp)
        assert "dialog_response" in [record.getMessage() for record in logs.records]
        assert "secret-key" not in repr([record.__dict__ for record in logs.records])

    def test_with_customer_domain(self, *args: Any) -> None:
        with self.feature({"system:multi-region": True}):
            data = {
                "external_id": self.external_id,
                "name": "Name",
                "metadata": {"url": "https://example.com"},
            }
            self.pipeline.state.data = data
            resp = self.pipeline.finish_pipeline()

            assert isinstance(resp, HttpResponse)
            self.assertDialogSuccess(resp)
            assert (
                f', "{generate_organization_url(self.organization.slug)}");'.encode()
                in resp.content
            )

            integration = Integration.objects.get(
                provider=self.provider.key, external_id=self.external_id
            )
            assert integration.name == data["name"]
            assert integration.metadata == data["metadata"]
            assert OrganizationIntegration.objects.filter(
                organization_id=self.organization.id, integration_id=integration.id
            ).exists()

    def test_aliased_integration_key(self, *args: Any) -> None:
        self.provider = AliasedIntegrationProvider
        self.setUp()

        data = {
            "external_id": self.external_id,
            "name": "Name",
            "metadata": {"url": "https://example.com"},
        }
        self.pipeline.state.data = data
        resp = self.pipeline.finish_pipeline()

        self.assertDialogSuccess(resp)

        # Creates the Integration using ``integration_key`` instead of ``key``
        assert Integration.objects.filter(
            provider=self.provider.integration_key, external_id=self.external_id
        ).exists()

    def test_with_expect_exists(self, *args: Any) -> None:
        old_integration = self.create_provider_integration(
            provider=self.provider.key, external_id=self.external_id, name="Tester"
        )
        self.pipeline.state.data = {"expect_exists": True, "external_id": self.external_id}
        resp = self.pipeline.finish_pipeline()

        self.assertDialogSuccess(resp)
        integration = Integration.objects.get(
            provider=self.provider.key, external_id=self.external_id
        )
        assert integration.name == old_integration.name
        assert OrganizationIntegration.objects.filter(
            organization_id=self.organization.id, integration_id=integration.id
        ).exists()

    def test_expect_exists_does_not_update(self, *args: Any) -> None:
        old_integration = self.create_provider_integration(
            provider=self.provider.key,
            external_id=self.external_id,
            name="Tester",
            metadata={"url": "https://example.com"},
        )
        self.pipeline.state.data = {
            "expect_exists": True,
            "external_id": self.external_id,
            "name": "Should Not Update",
            "metadata": {"url": "https://wrong.com"},
        }
        resp = self.pipeline.finish_pipeline()

        self.assertDialogSuccess(resp)
        integration = Integration.objects.get(
            provider=self.provider.key, external_id=self.external_id
        )
        assert integration.name == old_integration.name
        assert integration.metadata == old_integration.metadata
        assert OrganizationIntegration.objects.filter(
            organization_id=self.organization.id, integration_id=integration.id
        ).exists()

    def test_reinstall_bumps_date_updated(self, *args: Any) -> None:
        old_integration = self.create_provider_integration(
            provider=self.provider.key,
            external_id=self.external_id,
            name="Tester",
            metadata={"access_token": "old-token"},
        )
        original_date_updated = old_integration.date_updated

        data: IntegrationData = {
            "external_id": self.external_id,
            "name": "Tester",
            "metadata": {"access_token": "new-token"},
        }
        integration = ensure_integration(self.provider.key, data)

        # Token-refresh code uses date_updated as a version stamp to detect concurrent
        # reauthorizations, so a reinstall that overwrites credentials must bump it.
        assert integration.id == old_integration.id
        assert integration.metadata == {"access_token": "new-token"}
        assert integration.date_updated > original_date_updated

    def test_with_default_id(self, *args: Any) -> None:
        self.provider.needs_default_identity = True
        data = {
            "external_id": self.external_id,
            "name": "Name",
            "metadata": {"url": "https://example.com"},
            "user_identity": {
                "type": "plugin",
                "external_id": "AccountId",
                "scopes": [],
                "data": {
                    "access_token": "token12345",
                    "expires_in": "123456789",
                    "refresh_token": "refresh12345",
                    "token_type": "typetype",
                },
            },
        }
        self.pipeline.state.data = data
        resp = self.pipeline.finish_pipeline()

        self.assertDialogSuccess(resp)

        integration = Integration.objects.get(
            provider=self.provider.key, external_id=self.external_id
        )
        org_integration = OrganizationIntegration.objects.get(
            organization_id=self.organization.id, integration_id=integration.id
        )
        assert org_integration.default_auth_id is not None
        assert Identity.objects.filter(id=org_integration.default_auth_id).exists()

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_default_identity_does_update(self, mock_record: MagicMock, *args: Any) -> None:
        self.provider.needs_default_identity = True
        old_identity_id = 234567
        integration = self.create_provider_integration(
            provider=self.provider.key,
            external_id=self.external_id,
            metadata={"url": "https://example.com"},
        )
        self.create_organization_integration(
            organization_id=self.organization.id,
            integration=integration,
            default_auth_id=old_identity_id,
        )
        self.pipeline.state.data = {
            "external_id": self.external_id,
            "name": "Name",
            "metadata": {"url": "https://example.com"},
            "user_identity": {
                "type": "plugin",
                "external_id": "AccountId",
                "scopes": [],
                "data": {
                    "access_token": "token12345",
                    "expires_in": "123456789",
                    "refresh_token": "refresh12345",
                    "token_type": "typetype",
                },
            },
        }

        resp = self.pipeline.finish_pipeline()
        self.assertDialogSuccess(resp)

        org_integration = OrganizationIntegration.objects.get(
            organization_id=self.organization.id, integration_id=integration.id
        )
        identity = Identity.objects.get(external_id="AccountId")
        assert org_integration.default_auth_id == identity.id

        # SLO assertions
        assert_success_metric(mock_record)

        assert_count_of_metric(
            mock_record=mock_record, outcome=EventLifecycleOutcome.STARTED, outcome_count=1
        )
        assert_count_of_metric(
            mock_record=mock_record, outcome=EventLifecycleOutcome.SUCCESS, outcome_count=1
        )

    def test_existing_identity_becomes_default_auth_on_new_orgintegration(self, *args: Any) -> None:
        # The reinstall flow will result in an existing identity provider, identity
        # and integration records. Ensure that the new organizationintegration gets
        # a default_auth_id set.
        self.provider.needs_default_identity = True
        integration = self.create_provider_integration(
            provider=self.provider.key,
            external_id=self.external_id,
            metadata={"url": "https://example.com"},
        )
        identity_provider = self.create_identity_provider(
            external_id=self.external_id, type="plugin"
        )
        identity = Identity.objects.create(
            idp_id=identity_provider.id, external_id="AccountId", user_id=self.user.id
        )
        self.pipeline.state.data = {
            "external_id": self.external_id,
            "name": "Name",
            "metadata": {"url": "https://example.com"},
            "user_identity": {
                "type": "plugin",
                "external_id": "AccountId",
                "scopes": [],
                "data": {
                    "access_token": "token12345",
                    "expires_in": "123456789",
                    "refresh_token": "refresh12345",
                    "token_type": "typetype",
                },
            },
        }
        resp = self.pipeline.finish_pipeline()
        self.assertDialogSuccess(resp)

        org_integration = OrganizationIntegration.objects.get(
            organization_id=self.organization.id, integration_id=integration.id
        )
        assert org_integration.default_auth_id == identity.id

    def test_new_external_id_same_user(self, *args: Any) -> None:
        # we need to make sure any other org_integrations have the same
        # identity that we use for the new one
        self.provider.needs_default_identity = True
        integration = self.create_provider_integration(
            provider=self.provider.key,
            external_id=self.external_id,
            metadata={"url": "https://example.com"},
        )
        identity_provider = self.create_identity_provider(
            external_id=self.external_id, type="plugin"
        )
        identity = Identity.objects.create(
            idp_id=identity_provider.id, external_id="AccountId", user_id=self.user.id
        )
        org2 = self.create_organization(owner=self.user)
        integration.add_organization(org2, default_auth_id=identity.id)
        self.pipeline.state.data = {
            "external_id": self.external_id,
            "name": "Name",
            "metadata": {"url": "https://example.com"},
            "user_identity": {
                "type": "plugin",
                "external_id": "new_external_id",
                "scopes": [],
                "data": {
                    "access_token": "token12345",
                    "expires_in": "123456789",
                    "refresh_token": "refresh12345",
                    "token_type": "typetype",
                },
            },
        }
        resp = self.pipeline.finish_pipeline()
        self.assertDialogSuccess(resp)

        org_integrations = OrganizationIntegration.objects.filter(integration_id=integration.id)
        identity = Identity.objects.get(idp_id=identity_provider.id, external_id="new_external_id")
        for org_integration in org_integrations:
            assert org_integration.default_auth_id == identity.id

    def test_different_user_same_external_id_no_default_needed(self, *args: Any) -> None:
        new_user = self.create_user()
        integration = self.create_provider_integration(
            provider=self.provider.key,
            external_id=self.external_id,
            metadata={"url": "https://example.com"},
        )
        identity_provider = self.create_identity_provider(
            external_id=self.external_id, type=self.provider.key
        )
        Identity.objects.create(
            idp_id=identity_provider.id, external_id="AccountId", user_id=new_user.id
        )
        self.pipeline.state.data = {
            "external_id": self.external_id,
            "name": "Name",
            "metadata": {"url": "https://example.com"},
            "user_identity": {
                "type": self.provider.key,
                "external_id": "AccountId",
                "scopes": [],
                "data": {},
            },
        }
        resp = self.pipeline.finish_pipeline()
        self.assertDialogSuccess(resp)
        assert OrganizationIntegration.objects.filter(
            integration_id=integration.id, organization_id=self.organization.id
        ).exists()

    @patch("sentry.integrations.pipeline.logger")
    def test_disallow_with_no_permission(self, mock_logger: MagicMock, *args: Any) -> None:
        member_user = self.create_user()
        self.create_member(user=member_user, organization=self.organization, role="member")
        self.login_as(member_user)

        # partially copied from IntegrationTestCase.setUp()
        # except the user is not an owner
        with assume_test_silo_mode(SiloMode.CELL):
            rpc_organization = serialize_rpc_organization(self.organization)

        self.request = self.make_request(member_user)

        self.pipeline = IntegrationPipeline(
            request=self.request,
            organization=rpc_organization,
            provider_key=self.provider.key,
        )
        self.pipeline.initialize()
        self.save_session()

        data = {
            "external_id": self.external_id,
            "name": "Name",
            "metadata": {"url": "https://example.com"},
        }
        self.pipeline.state.data = data

        # attempt to finish pipeline with no 'org:integrations' scope
        resp = self.pipeline.finish_pipeline()
        assert isinstance(resp, HttpResponse)
        assert (
            "You must be an organization owner, manager or admin to install this integration."
            in resp.content.decode()
        )

        extra = {
            "error_message": "You must be an organization owner, manager or admin to install this integration.",
            "organization_id": self.organization.id,
            "user_id": member_user.id,
            "provider_key": "example",
        }
        mock_logger.info.assert_called_with("build-integration.permission_error", extra=extra)

    def test_allow_with_superuser(self, *args: Any) -> None:
        member_user = self.create_user(is_superuser=True)
        self.create_member(user=member_user, organization=self.organization, role="member")
        self.login_as(member_user, superuser=True)

        with assume_test_silo_mode(SiloMode.CELL):
            rpc_organization = serialize_rpc_organization(self.organization)

        self.request = self.make_request(member_user, is_superuser=True)

        self.pipeline = IntegrationPipeline(
            request=self.request,
            organization=rpc_organization,
            provider_key=self.provider.key,
        )
        self.pipeline.initialize()
        self.save_session()

        data = {
            "external_id": self.external_id,
            "name": "Name",
            "metadata": {"url": "https://example.com"},
        }
        self.pipeline.state.data = data

        # should be allowed to install integration because of superuser
        resp = self.pipeline.finish_pipeline()
        self.assertDialogSuccess(resp)

    @override_options({"superuser.read-write.ga-rollout": True})
    def test_allow_with_superuser_su_split(self, *args: Any) -> None:
        member_user = self.create_user(is_superuser=True)
        self.create_member(user=member_user, organization=self.organization, role="member")
        self.login_as(member_user, superuser=True)

        with assume_test_silo_mode(SiloMode.CELL):
            rpc_organization = serialize_rpc_organization(self.organization)

        self.request = self.make_request(member_user, is_superuser=True)

        self.pipeline = IntegrationPipeline(
            request=self.request,
            organization=rpc_organization,
            provider_key=self.provider.key,
        )
        self.pipeline.initialize()
        self.save_session()

        data = {
            "external_id": self.external_id,
            "name": "Name",
            "metadata": {"url": "https://example.com"},
        }
        self.pipeline.state.data = data

        # should be allowed to install integration because of superuser
        resp = self.pipeline.finish_pipeline()
        self.assertDialogSuccess(resp)

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    @patch("sentry.integrations.pipeline.logger")
    def test_disallow_with_removed_membership(
        self, mock_logger: MagicMock, mock_record: MagicMock, *args: Any
    ) -> None:
        member_user = self.create_user()
        om = self.create_member(user=member_user, organization=self.organization, role="manager")
        self.login_as(member_user)

        # partially copied from IntegrationTestCase.setUp()
        # except the user is not an owner
        with assume_test_silo_mode(SiloMode.CELL):
            rpc_organization = serialize_rpc_organization(self.organization)

        self.request = self.make_request(member_user)

        self.pipeline = IntegrationPipeline(
            request=self.request,
            organization=rpc_organization,
            provider_key=self.provider.key,
        )
        self.pipeline.initialize()
        self.save_session()

        data = {
            "external_id": self.external_id,
            "name": "Name",
            "metadata": {"url": "https://example.com"},
        }
        self.pipeline.state.data = data
        with outbox_runner(), assume_test_silo_mode_of(OrganizationMember):
            om.delete()

        # attempt to finish pipeline without org membership
        resp = self.pipeline.finish_pipeline()
        assert isinstance(resp, HttpResponse)
        assert (
            "You must be an organization owner, manager or admin to install this integration."
            in resp.content.decode()
        )

        extra = {
            "error_message": "You must be an organization owner, manager or admin to install this integration.",
            "organization_id": self.organization.id,
            "user_id": member_user.id,
            "provider_key": "example",
        }
        mock_logger.info.assert_called_with("build-integration.permission_error", extra=extra)

        # SLO assertions
        assert_success_metric(mock_record)

        assert_count_of_metric(
            mock_record=mock_record, outcome=EventLifecycleOutcome.STARTED, outcome_count=1
        )
        assert_count_of_metric(
            mock_record=mock_record, outcome=EventLifecycleOutcome.SUCCESS, outcome_count=1
        )


@control_silo_test
@patch(
    "sentry.integrations.example.ExampleIntegrationProvider.build_integration",
    side_effect=naive_build_integration,
)
class ApiFinishPipelineTestCase(IntegrationTestCase):
    provider = ExampleIntegrationProvider
    external_id = "dummy_id-123"

    @pytest.fixture(autouse=True)
    def _modify_provider(self) -> Generator[None]:
        with patch.multiple(
            self.provider,
            needs_default_identity=False,
        ):
            yield

    def test_api_finish_pipeline_success(self, *args: Any) -> None:
        data = {
            "external_id": self.external_id,
            "name": "Name",
            "metadata": {"url": "https://example.com"},
        }
        self.pipeline.state.data = data
        result = self.pipeline.api_finish_pipeline()

        assert result.action == PipelineStepAction.COMPLETE
        assert result.data["id"] is not None

        integration = Integration.objects.get(
            provider=self.provider.key, external_id=self.external_id
        )
        assert integration.name == data["name"]
        assert OrganizationIntegration.objects.filter(
            organization_id=self.organization.id, integration_id=integration.id
        ).exists()

    def test_api_finish_pipeline_disallow_with_no_permission(self, *args: Any) -> None:
        member_user = self.create_user()
        self.create_member(user=member_user, organization=self.organization, role="member")
        self.login_as(member_user)

        with assume_test_silo_mode(SiloMode.CELL):
            rpc_organization = serialize_rpc_organization(self.organization)

        self.request = self.make_request(member_user)

        self.pipeline = IntegrationPipeline(
            request=self.request,
            organization=rpc_organization,
            provider_key=self.provider.key,
        )
        self.pipeline.initialize()
        self.save_session()

        data = {
            "external_id": self.external_id,
            "name": "Name",
            "metadata": {"url": "https://example.com"},
        }
        self.pipeline.state.data = data

        result = self.pipeline.api_finish_pipeline()
        assert result.action == PipelineStepAction.ERROR
        assert (
            result.data["detail"]
            == "You must be an organization owner, manager or admin to install this integration."
        )

    def test_api_finish_pipeline_disallow_with_removed_membership(self, *args: Any) -> None:
        member_user = self.create_user()
        om = self.create_member(user=member_user, organization=self.organization, role="manager")
        self.login_as(member_user)

        with assume_test_silo_mode(SiloMode.CELL):
            rpc_organization = serialize_rpc_organization(self.organization)

        self.request = self.make_request(member_user)

        self.pipeline = IntegrationPipeline(
            request=self.request,
            organization=rpc_organization,
            provider_key=self.provider.key,
        )
        self.pipeline.initialize()
        self.save_session()

        data = {
            "external_id": self.external_id,
            "name": "Name",
            "metadata": {"url": "https://example.com"},
        }
        self.pipeline.state.data = data
        with outbox_runner(), assume_test_silo_mode_of(OrganizationMember):
            om.delete()

        result = self.pipeline.api_finish_pipeline()
        assert result.action == PipelineStepAction.ERROR
        assert (
            result.data["detail"]
            == "You must be an organization owner, manager or admin to install this integration."
        )

    def test_api_finish_pipeline_disallow_with_no_org_context(self, *args: Any) -> None:
        data = {
            "external_id": self.external_id,
            "name": "Name",
            "metadata": {"url": "https://example.com"},
        }
        self.pipeline.state.data = data

        with patch(
            "sentry.integrations.pipeline.organization_service.get_organization_by_id",
            return_value=None,
        ):
            result = self.pipeline.api_finish_pipeline()

        assert result.action == PipelineStepAction.ERROR
        assert (
            result.data["detail"]
            == "You must be an organization owner, manager or admin to install this integration."
        )

    def test_api_finish_pipeline_identity_conflict(self, *args: Any) -> None:
        self.provider.needs_default_identity = True
        new_user = self.create_user()
        integration = self.create_provider_integration(
            provider=self.provider.key,
            external_id=self.external_id,
            metadata={"url": "https://example.com"},
        )
        identity_provider = self.create_identity_provider(
            external_id=self.external_id, type="slack"
        )
        Identity.objects.create(
            idp_id=identity_provider.id, external_id="AccountId", user_id=new_user.id
        )
        self.pipeline.state.data = {
            "external_id": self.external_id,
            "name": "Name",
            "metadata": {"url": "https://example.com"},
            "user_identity": {
                "type": "slack",
                "external_id": "AccountId",
                "scopes": [],
                "data": {},
            },
        }

        result = self.pipeline.api_finish_pipeline()
        assert result.action == PipelineStepAction.ERROR
        assert (
            result.data["detail"]
            == "The provided Example account is linked to a different Sentry user. To continue linking the current Sentry user, please use a different Example account."
        )
        assert not OrganizationIntegration.objects.filter(integration_id=integration.id).exists()

    def test_api_finish_pipeline_add_organization_integrity_error(self, *args: Any) -> None:
        data = {
            "external_id": self.external_id,
            "name": "Name",
            "metadata": {"url": "https://example.com"},
        }
        self.pipeline.state.data = data

        with patch.object(Integration, "add_organization", return_value=None):
            result = self.pipeline.api_finish_pipeline()

        assert result.action == PipelineStepAction.ERROR
        assert result.data["detail"] == "Could not create the integration for this organization."


@control_silo_test
class InstallIntegrationTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        with assume_test_silo_mode(SiloMode.CELL):
            self.rpc_organization = serialize_rpc_organization(self.organization)

    def test_installs_without_a_pipeline(self) -> None:
        integration, org_integration = install_integration(
            provider=AliasedIntegrationProvider(),
            data={"external_id": "dummy_id-123", "name": "Name", "metadata": {"key": "value"}},
            organization=self.rpc_organization,
            user=self.user,
        )

        integration.refresh_from_db()
        assert integration.provider == AliasedIntegrationProvider().integration_key
        assert integration.name == "Name"
        assert integration.metadata == {"key": "value"}
        assert org_integration.organization_id == self.organization.id
        assert org_integration.integration_id == integration.id

    def test_rejects_pending_deletion(self) -> None:
        integration = self.create_provider_integration(
            provider="gitlab", external_id="dummy_id-123", name="Old name"
        )
        self.create_organization_integration(
            organization_id=self.organization.id,
            integration=integration,
            status=ObjectStatus.PENDING_DELETION,
        )

        with pytest.raises(IntegrationError, match="already being removed"):
            install_integration(
                provider=GitlabIntegrationProvider(),
                data={
                    "external_id": "dummy_id-123",
                    "name": "New name",
                    "user_identity": {
                        "type": "gitlab",
                        "external_id": "AccountId",
                        "scopes": [],
                        "data": {},
                    },
                },
                organization=self.rpc_organization,
                user=self.user,
            )

        # The whole install is rolled back.
        integration.refresh_from_db()
        assert integration.name == "Old name"
        assert not Identity.objects.filter(external_id="AccountId").exists()


@control_silo_test
@patch(
    "sentry.integrations.gitlab.integration.GitlabIntegrationProvider.build_integration",
    side_effect=naive_build_integration,
)
class GitlabFinishPipelineTest(IntegrationTestCase):
    provider = GitlabIntegrationProvider
    external_id = "dummy_id-123"

    def test_install_schedules_repo_sync_and_webhook_update(self, *args: Any) -> None:
        self.pipeline.state.data = {
            "external_id": self.external_id,
            "name": "GitLab",
            "metadata": {},
            "user_identity": {
                "type": self.provider.key,
                "external_id": "AccountId",
                "scopes": [],
                "data": {},
            },
        }
        with (
            patch("sentry.integrations.gitlab.tasks.update_all_project_webhooks.delay") as schedule,
            patch(
                "sentry.integrations.source_code_management.sync_repos.sync_repos_for_org.apply_async"
            ) as sync,
        ):
            response = self.pipeline.finish_pipeline()

        self.assertDialogSuccess(response)
        integration = Integration.objects.get(
            provider=self.provider.key, external_id=self.external_id
        )
        schedule.assert_called_once_with(
            organization_id=self.organization.id, integration_id=integration.id, force=True
        )
        org_integration = OrganizationIntegration.objects.get(
            organization_id=self.organization.id, integration=integration
        )
        sync.assert_called_once_with(
            kwargs={"organization_integration_id": org_integration.id, "track_status": True},
            countdown=None,
        )

    def test_failed_install_does_not_schedule_repo_sync_or_webhook_update(self, *args: Any) -> None:
        with (
            patch.object(
                self.pipeline, "_install_integration", side_effect=IntegrationError("Deleting")
            ),
            patch("sentry.integrations.gitlab.tasks.update_all_project_webhooks.delay") as schedule,
            patch(
                "sentry.integrations.source_code_management.sync_repos.sync_repos_for_org.apply_async"
            ) as sync,
        ):
            response = self.pipeline.finish_pipeline()

        assert isinstance(response, HttpResponse)
        assert b"Deleting" in response.content
        schedule.assert_not_called()
        sync.assert_not_called()

    def test_different_user_same_external_id(self, *args: Any) -> None:
        new_user = self.create_user()
        self.setUp()
        integration = self.create_provider_integration(
            provider=self.provider.key,
            external_id=self.external_id,
            metadata={"url": "https://example.com"},
        )
        identity_provider = self.create_identity_provider(
            external_id=self.external_id, type=self.provider.key
        )
        Identity.objects.create(
            idp_id=identity_provider.id, external_id="AccountId", user_id=new_user.id
        )
        self.pipeline.state.data = {
            "external_id": self.external_id,
            "name": "Name",
            "metadata": {"url": "https://example.com"},
            "user_identity": {
                "type": self.provider.key,
                "external_id": "AccountId",
                "scopes": [],
                "data": {},
            },
        }
        resp = self.pipeline.finish_pipeline()
        assert isinstance(resp, HttpResponse)
        assert not OrganizationIntegration.objects.filter(integration_id=integration.id)
        assert "account is linked to a different Sentry user" in resp.content.decode()
