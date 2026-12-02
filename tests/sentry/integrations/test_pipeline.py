from __future__ import annotations

from collections.abc import Generator
from datetime import UTC, datetime
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
import responses
from botocore.exceptions import ClientError
from cryptography.fernet import Fernet
from django.http.response import HttpResponse
from django.test import override_settings
from django.urls import reverse
from rest_framework.exceptions import ValidationError
from urllib3.response import HTTPResponse

from sentry import options
from sentry.integrations.aws.client import (
    AWS_NOT_CONFIGURED_MESSAGE,
    AWS_ROLE_ACCESS_MESSAGE,
    AWS_ROLE_ARN_MESSAGE,
)
from sentry.integrations.aws.integration import AwsIntegration, AwsIntegrationProvider
from sentry.integrations.base import IntegrationData
from sentry.integrations.example import AliasedIntegrationProvider, ExampleIntegrationProvider
from sentry.integrations.gitlab.integration import GitlabIntegrationProvider
from sentry.integrations.models.integration import Integration
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.integrations.pipeline import IntegrationPipeline, ensure_integration
from sentry.integrations.types import EventLifecycleOutcome
from sentry.models.organizationmember import OrganizationMember
from sentry.organizations.absolute_url import generate_organization_url
from sentry.organizations.services.organization.serial import serialize_rpc_organization
from sentry.pipeline.types import PipelineStepAction
from sentry.shared_integrations.exceptions import IntegrationConfigurationError, IntegrationError
from sentry.silo.base import SiloMode
from sentry.testutils.asserts import assert_count_of_metric, assert_success_metric
from sentry.testutils.cases import APITestCase, IntegrationTestCase
from sentry.testutils.helpers import override_options
from sentry.testutils.helpers.datetime import freeze_time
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
            == "The provided Slack account is linked to a different Sentry user. To continue linking the current Sentry user, please use a different Slack account."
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
                "sentry.integrations.source_code_management.sync_repos.sync_repos_for_org.delay"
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
        sync.assert_called_once_with(organization_integration_id=org_integration.id)

    def test_failed_install_does_not_schedule_repo_sync_or_webhook_update(self, *args: Any) -> None:
        with (
            patch.object(
                self.pipeline, "_install_integration", side_effect=IntegrationError("Deleting")
            ),
            patch("sentry.integrations.gitlab.tasks.update_all_project_webhooks.delay") as schedule,
            patch(
                "sentry.integrations.source_code_management.sync_repos.sync_repos_for_org.delay"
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


@control_silo_test
class AwsApiPipelineTest(APITestCase):
    method = "post"
    role_arn = "arn:aws:iam::123456789012:role/sentry-seer/SentrySeer"
    principal_arn = "arn:aws:iam::987654321098:role/SeerWorkload"

    @property
    def endpoint(self) -> str:
        return "sentry-api-0-organization-pipeline"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)
        self.enterContext(self.options({"aws-seer.principal-arn": self.principal_arn}))
        self.enterContext(self.feature("organizations:integrations-aws"))

    def _step(
        self, *, status_code: int = 200, org_slug: str | None = None, **data: Any
    ) -> dict[str, Any]:
        response = self.get_response(
            org_slug or self.organization.slug, "integration_pipeline", **data
        )
        assert response.status_code == status_code, response.content
        return response.data

    def _initialize(self, *, status_code: int = 200, org_slug: str | None = None) -> dict[str, Any]:
        return self._step(
            action="initialize", provider="aws", status_code=status_code, org_slug=org_slug
        )

    def _submit_role(self, **fields: Any) -> dict[str, Any]:
        return self._step(roleArn=self.role_arn, region="us-east-1", **fields)

    def _org_integration(self) -> OrganizationIntegration:
        return OrganizationIntegration.objects.select_related("integration").get(
            organization_id=self.organization.id,
            integration__provider="aws",
            integration__external_id=str(self.organization.id),
        )

    def _verification_receipt(self, role_arn: str, *, assumable: bool = True) -> str:
        """Verify through the cell endpoint, faking only AWS and Seer."""
        url = reverse(
            "sentry-api-0-organization-monitoring-provider-aws-verify-connection",
            args=[self.organization.slug],
        )
        principal_arn = options.get("aws-seer.principal-arn")
        workload = f"{principal_arn.split(':')[4]}:assumed-role/{principal_arn.rsplit('/', 1)[1]}"
        denied = ClientError({"Error": {"Code": "AccessDenied"}}, "AssumeRole")
        session = {
            "Credentials": {
                "AccessKeyId": "ASIATEMPORARYEXAMPLE1",
                "SecretAccessKey": "synthetic-secret-key",
                "SessionToken": "synthetic-session-token",
                "Expiration": datetime(2030, 1, 1, tzinfo=UTC),
            }
        }
        sts = MagicMock()
        sts.get_caller_identity.return_value = {"Arn": f"arn:aws:sts::{workload}/cell"}
        # Only the stored external ID is accepted, as the trust policy requires.
        sts.assume_role.side_effect = [session, denied, denied] if assumable else [denied]
        with (
            assume_test_silo_mode(SiloMode.CELL),
            override_settings(SEER_GHE_ENCRYPT_KEY=Fernet.generate_key().decode()),
            patch("sentry.integrations.aws.client.boto3.client", return_value=sts),
            responses.RequestsMock(assert_all_requests_are_fired=False) as signin,
            patch(
                "sentry.integrations.aws.client.make_signed_seer_api_request",
                return_value=HTTPResponse(status=200, body=b'{"connection_status":"connected"}'),
            ),
        ):
            signin.post(
                "https://us-east-1.oauth.signin.aws/v1/token?x-amz-client-auth-method=iam",
                json={"access_token": "mcp-token", "token_type": "Bearer", "expires_in": 880},
            )
            response = self.client.post(
                url, data={"roleArn": role_arn, "region": "us-east-1"}, format="json"
            )
        assert response.status_code == 200, response.content
        return response.data["verificationReceipt"]

    def test_unconfigured_cell_returns_actionable_error(self) -> None:
        with self.options({"aws-seer.principal-arn": ""}):
            assert self._initialize(status_code=404)["detail"] == AWS_NOT_CONFIGURED_MESSAGE

    def test_setup_external_id_is_stable_and_server_generated(self) -> None:
        step = self._initialize()
        assert step["step"] == "aws_role"
        setup = step["data"]
        external_id = setup["externalId"]
        assert external_id
        trust = setup["cloudFormationTemplate"]["Resources"]["SeerRole"]["Properties"][
            "AssumeRolePolicyDocument"
        ]
        assert trust["Statement"][0]["Condition"]["StringEquals"]["sts:ExternalId"] == external_id

        assert self._step(method="get")["data"]["externalId"] == external_id
        # Reinitialization discards the pipeline state, but not the deployed trust policy.
        assert self._initialize()["data"]["externalId"] == external_id

    def test_setup_external_id_is_organization_bound(self) -> None:
        other_org = self.create_organization(owner=self.user)
        external_id = self._initialize()["data"]["externalId"]
        assert self._initialize(org_slug=other_org.slug)["data"]["externalId"] != external_id

    def test_install_records_verification_from_cell_endpoint(self) -> None:
        external_id = self._initialize()["data"]["externalId"]
        step = self._submit_role()
        assert step["step"] == "aws_verification"
        assert step["data"] == {
            "roleArn": self.role_arn,
            "region": "us-east-1",
            "externalId": external_id,
        }
        assert not Integration.objects.filter(provider="aws").exists()

        other_receipt = self._verification_receipt(
            "arn:aws:iam::123456789012:role/sentry-seer/Other"
        )
        # Even an authentic receipt is not valid for a different role.
        error = self._submit_role(
            status_code=400, verificationReceipt=other_receipt, connectionStatus="connected"
        )
        assert "verify" in error["data"]["detail"]

        with freeze_time("2024-01-01T00:00:00Z"):
            expired = self._verification_receipt(self.role_arn)
        for invalid in [expired, other_receipt + "invalid"]:
            self._step(status_code=400, verificationReceipt=invalid)
        assert not Integration.objects.filter(provider="aws").exists()

        # The verification step records the outcome of the cell-silo verify-connection
        # endpoint; a customer-controlled external ID in the body is ignored.
        step = self._submit_role(
            verificationReceipt=self._verification_receipt(self.role_arn),
            connectionStatus="connected",
            externalId="customer-controlled-value",
        )
        assert step["status"] == "complete"
        org_integration = self._org_integration()
        assert org_integration.integration.metadata == {}
        config = org_integration.config
        assert config == {
            **step["data"]["configData"],
            "verified_principal_arn": self.principal_arn,
        }
        assert config["last_verified_at"] is not None
        del config["last_verified_at"]
        assert config == {
            "role_arn": self.role_arn,
            "region": "us-east-1",
            "external_id": external_id,
            "verified_principal_arn": self.principal_arn,
            "connection_status": "connected",
            "error_detail": None,
        }

    def test_install_completes_with_failed_verification_recorded(self) -> None:
        self._initialize()
        self._submit_role()
        step = self._submit_role(
            verificationReceipt=self._verification_receipt(self.role_arn, assumable=False),
            connectionStatus="connected",
            errorDetail=None,
        )
        assert step["status"] == "complete"
        config = self._org_integration().config
        assert config["last_verified_at"] is not None
        assert config["connection_status"] == "error"
        assert config["error_detail"] == AWS_ROLE_ACCESS_MESSAGE
        assert config == {
            **step["data"]["configData"],
            "verified_principal_arn": self.principal_arn,
        }

    def test_receipt_requires_the_current_cell_principal(self) -> None:
        self._initialize()
        self._submit_role()
        receipt = self._verification_receipt(self.role_arn)
        replacement = "arn:aws:iam::987654321098:role/ReplacementWorkload"
        with self.options({"aws-seer.principal-arn": replacement}):
            error = self._step(status_code=400, verificationReceipt=receipt)
            assert "workload role changed" in error["data"]["detail"]
            assert not Integration.objects.filter(provider="aws").exists()

            step = self._step(verificationReceipt=self._verification_receipt(self.role_arn))
            assert step["data"]["configData"]["connection_status"] == "connected"
            assert self._org_integration().config["verified_principal_arn"] == replacement

        # Settings are served from control, but the effective status follows the cell.
        installation = self._org_integration().integration.get_installation(self.organization.id)
        assert installation.get_config_data()["connection_status"] == "unverified"

    def test_verification_step_requires_cell_receipt(self) -> None:
        self._initialize()
        self._submit_role()
        error = self._submit_role(status_code=400, connectionStatus="connected")
        assert list(error) == ["verificationReceipt"]
        assert not Integration.objects.filter(provider="aws").exists()

    def test_rejects_invalid_role_configuration(self) -> None:
        self._initialize()
        for data, field in [
            ({"roleArn": "arn:aws:iam::123456789012:root", "region": "us-east-1"}, "roleArn"),
            ({"roleArn": self.role_arn, "region": "us-east-1.example.com"}, "region"),
        ]:
            with self.subTest(data=data):
                assert list(self._step(status_code=400, **data)) == [field]
        error = self._step(status_code=400, roleArn="not-an-arn", region="us-east-1")
        assert error == {"roleArn": [AWS_ROLE_ARN_MESSAGE]}
        assert not Integration.objects.filter(provider="aws").exists()

    def _install_connected(self) -> AwsIntegration:
        config = {
            "role_arn": self.role_arn,
            "region": "us-east-1",
            "external_id": "11111111-1111-4111-8111-111111111111",
            "verified_principal_arn": self.principal_arn,
            "connection_status": "connected",
            "error_detail": None,
            "last_verified_at": "2024-01-01T00:00:00+00:00",
        }
        integration = self.create_integration(
            organization=self.organization,
            provider="aws",
            external_id=str(self.organization.id),
            oi_params={"config": config},
        )
        installation = integration.get_installation(organization_id=self.organization.id)
        assert isinstance(installation, AwsIntegration)
        return installation

    def test_settings_preserve_external_id_and_mark_unverified(self) -> None:
        installation = self._install_connected()
        org_integration = self._org_integration()
        external_id = org_integration.config["external_id"]
        installation.update_organization_config(
            {"region": "eu-west-1", "external_id": "customer-controlled-value"}
        )
        org_integration.refresh_from_db()
        assert org_integration.config == {
            "role_arn": self.role_arn,
            "region": "eu-west-1",
            "external_id": external_id,
            "connection_status": "unverified",
            "error_detail": None,
            "last_verified_at": None,
        }

        with pytest.raises(ValidationError):
            installation.update_organization_config({"role_arn": "not-an-arn"})
        org_integration.refresh_from_db()
        assert org_integration.config["region"] == "eu-west-1"

    def test_settings_noop_does_not_reset_verification(self) -> None:
        installation = self._install_connected()
        config = self._org_integration().config
        installation.update_organization_config({"region": "us-east-1"})
        assert self._org_integration().config == config

    def test_install_requires_feature_flag(self) -> None:
        with self.feature({"organizations:integrations-aws": False}):
            error = self._initialize(status_code=404)
        assert error["detail"] == "This integration is not available for your organization."


@control_silo_test
class AwsIntegrationProviderTest(IntegrationTestCase):
    @property
    def provider(self) -> type[AwsIntegrationProvider]:
        return AwsIntegrationProvider

    def test_missing_verification_is_not_timestamped(self) -> None:
        integration = self.create_integration(
            organization=self.organization, provider="aws", external_id=str(self.organization.id)
        )
        self.provider().post_install(integration, self.pipeline.organization, extra={"config": {}})
        oi = OrganizationIntegration.objects.get(
            organization_id=self.organization.id, integration=integration
        )
        assert oi.config == {
            "connection_status": "error",
            "error_detail": "Verification failed to run during setup.",
            "last_verified_at": None,
        }

    def test_build_requires_server_generated_external_id(self) -> None:
        provider = self.provider()
        provider.set_pipeline(self.pipeline)
        for state in [{}, {"config": {"region": "us-east-1"}}]:
            with (
                self.subTest(state=state),
                pytest.raises(
                    IntegrationConfigurationError, match="Missing AWS role configuration"
                ),
            ):
                provider.build_integration(state)
