from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, Mock, patch
from urllib.parse import parse_qs, urlparse

import meteorjson as orjson
import pytest
import responses
from django.http import HttpRequest
from django.urls import reverse

from fixtures.vsts import CREATE_SUBSCRIPTION, VstsIntegrationTestCase
from sentry.identity.vsts.provider import VSTSNewIdentityProvider
from sentry.integrations.models.integration import Integration
from sentry.integrations.models.integration_external_project import IntegrationExternalProject
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.integrations.pipeline import IntegrationPipeline, ensure_integration
from sentry.integrations.vsts import VstsIntegration, VstsIntegrationProvider
from sentry.models.repository import Repository
from sentry.shared_integrations.exceptions import IntegrationError, IntegrationProviderError
from sentry.silo.base import SiloMode
from sentry.testutils.asserts import assert_halt_metric
from sentry.testutils.silo import assume_test_silo_mode, control_silo_test
from sentry.users.models.identity import Identity

FULL_SCOPES = ["vso.code", "vso.graph", "vso.serviceendpoint_manage", "vso.work_write"]
LIMITED_SCOPES = ["vso.graph", "vso.serviceendpoint_manage", "vso.work_write"]


@control_silo_test
class VstsIntegrationMigrationTest(VstsIntegrationTestCase):
    # Test regular install still works
    @patch(
        "sentry.integrations.vsts.VstsIntegrationProvider.get_scopes",
        return_value=VstsIntegrationProvider.NEW_SCOPES,
    )
    @patch(
        "sentry.identity.pipeline.IdentityPipeline._get_provider",
        return_value=VSTSNewIdentityProvider(),
    )
    def test_original_installation_still_works(
        self, mock_get_scopes: MagicMock, mock_get_provider: MagicMock
    ) -> None:
        self.pipeline = Mock()
        self.pipeline.organization = self.organization
        self.assert_installation()
        integration = Integration.objects.get(provider="vsts")
        assert integration.external_id == self.vsts_account_id
        assert integration.name == self.vsts_account_name

        metadata = integration.metadata
        assert set(metadata["scopes"]) == set(VstsIntegrationProvider.NEW_SCOPES)
        assert metadata["subscription"]["id"] == CREATE_SUBSCRIPTION["id"]
        assert metadata["domain_name"] == self.vsts_base_url

    # Test that install second time doesn't have the metadata and updates the integration object
    # Assert that the Integration object now has the migrated metadata
    @patch(
        "sentry.integrations.vsts.VstsIntegrationProvider.get_scopes",
        return_value=VstsIntegrationProvider.NEW_SCOPES,
    )
    def test_migration(self, mock_get_scopes: MagicMock) -> None:
        state = {
            "account": {"accountName": self.vsts_account_name, "accountId": self.vsts_account_id},
            "base_url": self.vsts_base_url,
            "oauth_data": {
                "access_token": self.access_token,
                "expires_in": "3600",
                "refresh_token": self.refresh_token,
                "token_type": "jwt-bearer",
            },
        }

        external_id = self.vsts_account_id
        # Create the integration with old integration metadata
        old_integraton_obj = self.create_provider_integration(
            metadata=state, provider="vsts", external_id=external_id
        )
        assert old_integraton_obj.metadata.get("subscription", None) is None

        provider = VstsIntegrationProvider()
        pipeline = Mock()
        pipeline.organization = self.organization
        provider.set_pipeline(pipeline)

        data = provider.build_integration(
            {
                "account": {"accountName": self.vsts_account_name, "accountId": external_id},
                "base_url": self.vsts_base_url,
                "oauth_data": {
                    "access_token": "new_access_token",
                    "expires_in": "3600",
                    "refresh_token": "new_refresh_token",
                    "token_type": "bearer",
                },
            }
        )
        assert external_id == data["external_id"]
        subscription = data["metadata"]["subscription"]
        assert subscription["id"] is not None and subscription["secret"] is not None
        metadata = data.get("metadata")
        assert metadata is not None
        assert set(metadata["scopes"]) == set(VstsIntegrationProvider.NEW_SCOPES)
        assert metadata["integration_migration_version"] == 1

        # Make sure the integration object is updated
        # ensure_integration will be called in _finish_pipeline
        new_integration_obj = ensure_integration("vsts", data)
        assert new_integration_obj.metadata["integration_migration_version"] == 1
        assert set(new_integration_obj.metadata["scopes"]) == set(
            VstsIntegrationProvider.NEW_SCOPES
        )

    # Test that on reinstall of new migration, we keep the migration version
    @patch(
        "sentry.integrations.vsts.VstsIntegrationProvider.get_scopes",
        return_value=VstsIntegrationProvider.NEW_SCOPES,
    )
    def test_migration_after_reinstall(self, mock_get_scopes: MagicMock) -> None:
        state = {
            "account": {"accountName": self.vsts_account_name, "accountId": self.vsts_account_id},
            "base_url": self.vsts_base_url,
            "oauth_data": {
                "access_token": self.access_token,
                "expires_in": "3600",
                "refresh_token": self.refresh_token,
                "token_type": "jwt-bearer",
            },
            "integration_migration_version": 1,
            "subscription": {
                "id": "123",
                "secret": "456",
            },
        }

        external_id = self.vsts_account_id

        # Create the integration with old integration metadata
        integration = self.create_provider_integration(
            metadata=state, provider="vsts", external_id=external_id
        )
        self.create_organization_integration(
            integration_id=integration.id,
            organization_id=self.organization.id,
        )

        provider = VstsIntegrationProvider()
        pipeline = Mock()
        pipeline.organization = self.organization
        provider.set_pipeline(pipeline)

        data = provider.build_integration(
            {
                "account": {"accountName": self.vsts_account_name, "accountId": external_id},
                "base_url": self.vsts_base_url,
                "oauth_data": {
                    "access_token": "new_access_token",
                    "expires_in": "3600",
                    "refresh_token": "new_refresh_token",
                    "token_type": "bearer",
                },
                "subscription": {
                    "id": "123",
                    "secret": "456",
                },
                "integration_migration_version": 1,
            }
        )
        assert external_id == data["external_id"]
        subscription = data["metadata"]["subscription"]
        assert subscription["id"] is not None and subscription["secret"] is not None
        metadata = data.get("metadata")
        assert metadata is not None
        assert set(metadata["scopes"]) == set(VstsIntegrationProvider.NEW_SCOPES)
        assert metadata["integration_migration_version"] == 1

        # Make sure the integration object is updated
        # ensure_integration will be called in _finish_pipeline
        new_integration_obj = ensure_integration("vsts", data)
        assert new_integration_obj.metadata["integration_migration_version"] == 1
        assert set(new_integration_obj.metadata["scopes"]) == set(
            VstsIntegrationProvider.NEW_SCOPES
        )


@control_silo_test
class VstsIntegrationProviderTest(VstsIntegrationTestCase):
    # Test data setup in ``VstsIntegrationTestCase``

    def test_basic_flow(self) -> None:
        self.assert_installation()

        integration = Integration.objects.get(provider="vsts")

        assert integration.external_id == self.vsts_account_id
        assert integration.name == self.vsts_account_name

        metadata = integration.metadata
        assert set(metadata["scopes"]) == set(VstsIntegrationProvider.NEW_SCOPES)
        assert metadata["subscription"]["id"] == CREATE_SUBSCRIPTION["id"]
        assert metadata["domain_name"] == self.vsts_base_url

    def test_migrate_repositories(self) -> None:
        with assume_test_silo_mode(SiloMode.CELL):
            accessible_repo = Repository.objects.create(
                organization_id=self.organization.id,
                name=self.project_a["name"],
                url=f"{self.vsts_base_url}/_git/{self.repo_name}",
                provider="visualstudio",
                external_id=self.repo_id,
                config={"name": self.project_a["name"], "project": self.project_a["name"]},
            )

            inaccessible_repo = Repository.objects.create(
                organization_id=self.organization.id,
                name="NotReachable",
                url="https://randoaccount.visualstudio.com/Product/_git/NotReachable",
                provider="visualstudio",
                external_id="123456789",
                config={"name": "NotReachable", "project": "NotReachable"},
            )

        with self.tasks():
            self.assert_installation()
        integration = Integration.objects.get(provider="vsts")

        with assume_test_silo_mode(SiloMode.CELL):
            assert Repository.objects.get(id=accessible_repo.id).integration_id == integration.id
            assert Repository.objects.get(id=inaccessible_repo.id).integration_id is None

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_accounts_list_failure(self, mock_record: MagicMock) -> None:
        responses.replace(
            responses.GET,
            "https://app.vssps.visualstudio.com/_apis/accounts?memberId=%s&api-version=4.1"
            % self.vsts_user_id,
            status=403,
            json={"$id": 1, "message": "Your account is not good"},
        )
        pipeline_url = self._pipeline_url()

        resp: Any = self.client.post(
            pipeline_url, data={"action": "initialize", "provider": "vsts"}, format="json"
        )
        assert resp.status_code == 200, resp.content
        state = parse_qs(urlparse(resp.data["data"]["oauthUrl"]).query)["state"][0]

        # Advancing to the account selection step surfaces no accounts and
        # records a single halt. The advance response already carries the step
        # data, so we assert on it directly rather than re-fetching (a second
        # GET would invoke get_step_data again and record a duplicate halt).
        resp = self.client.post(
            pipeline_url, data={"code": "oauth-code", "state": state}, format="json"
        )
        assert resp.status_code == 200, resp.content
        assert resp.data["step"] == "account_selection"
        assert resp.data["data"]["accounts"] == []

        assert_halt_metric(mock_record, "no_accounts")

    @patch(
        "sentry.integrations.vsts.VstsIntegrationProvider.get_scopes",
        return_value=VstsIntegrationProvider.NEW_SCOPES,
    )
    def test_webhook_subscription_created_once(self, mock_get_scopes: MagicMock) -> None:
        self.assert_installation()

        state = {
            "account": {"accountName": self.vsts_account_name, "accountId": self.vsts_account_id},
            "base_url": self.vsts_base_url,
            "oauth_data": {
                "access_token": self.access_token,
                "expires_in": "3600",
                "refresh_token": self.refresh_token,
                "token_type": "jwt-bearer",
            },
        }

        # The above already created the Webhook, so subsequent calls to
        # ``build_integration`` should omit that data.
        provider = VstsIntegrationProvider()
        pipeline = Mock()
        pipeline.organization = self.organization
        provider.set_pipeline(pipeline)
        data = provider.build_integration(state)
        assert "subscription" in data["metadata"]
        assert (
            Integration.objects.get(provider="vsts").metadata["subscription"]
            == data["metadata"]["subscription"]
        )

    @patch(
        "sentry.integrations.vsts.VstsIntegrationProvider.get_scopes",
        return_value=VstsIntegrationProvider.NEW_SCOPES,
    )
    def test_fix_subscription(self, mock_get_scopes: MagicMock) -> None:
        external_id = self.vsts_account_id
        self.create_provider_integration(metadata={}, provider="vsts", external_id=external_id)
        provider = VstsIntegrationProvider()
        pipeline = Mock()
        pipeline.organization = self.organization
        provider.set_pipeline(pipeline)
        data = provider.build_integration(
            {
                "account": {"accountName": self.vsts_account_name, "accountId": external_id},
                "base_url": self.vsts_base_url,
                "oauth_data": {
                    "access_token": self.access_token,
                    "expires_in": "3600",
                    "refresh_token": self.refresh_token,
                    "token_type": "jwt-bearer",
                },
            }
        )
        assert external_id == data["external_id"]
        subscription = data["metadata"]["subscription"]
        assert subscription["id"] is not None and subscription["secret"] is not None


@control_silo_test
class VstsIntegrationApiPipelineTest(VstsIntegrationTestCase):
    def _get_pipeline_url(self) -> str:
        return reverse(
            "sentry-api-0-organization-pipeline",
            kwargs={
                "organization_id_or_slug": self.organization.slug,
                "pipeline_name": "integration_pipeline",
            },
        )

    def _initialize_pipeline(self) -> Any:
        return self.client.post(
            self._get_pipeline_url(),
            data={"action": "initialize", "provider": "vsts"},
            format="json",
        )

    def _initialize_with_initial_data(self, initial_data: dict[str, Any]) -> Any:
        # Nested initialData must be sent as real JSON; the Django test client
        # ignores format="json" and would form-encode it.
        return self.client.post(
            self._get_pipeline_url(),
            data=orjson.dumps(
                {"action": "initialize", "provider": "vsts", "initialData": initial_data}
            ),
            content_type="application/json",
        )

    def _advance_step(self, data: dict[str, Any]) -> Any:
        return self.client.post(self._get_pipeline_url(), data=data, format="json")

    def _get_step_info(self) -> Any:
        return self.client.get(self._get_pipeline_url())

    def _get_pipeline_signature(self, init_resp: Any) -> str:
        oauth_url = init_resp.data["data"]["oauthUrl"]
        if not isinstance(oauth_url, str):
            raise TypeError("VSTS pipeline response carries no OAuth URL")
        return parse_qs(urlparse(oauth_url).query)["state"][0]

    def test_initialize_pipeline(self) -> None:
        resp = self._initialize_pipeline()
        assert resp.status_code == 200
        assert resp.data["step"] == "oauth_login"
        assert resp.data["stepIndex"] == 0
        assert resp.data["totalSteps"] == 2
        assert resp.data["provider"] == "vsts"
        assert "oauthUrl" in resp.data["data"]

    def test_get_oauth_step_info(self) -> None:
        self._initialize_pipeline()
        resp = self._get_step_info()
        assert resp.status_code == 200
        assert resp.data["step"] == "oauth_login"
        oauth_url = resp.data["data"]["oauthUrl"]
        assert "login.microsoftonline.com/common/oauth2/v2.0/authorize" in oauth_url
        assert "client_id=" in oauth_url

    def test_oauth_step_advance(self) -> None:
        resp = self._initialize_pipeline()
        pipeline_signature = self._get_pipeline_signature(resp)

        resp = self._advance_step({"code": "oauth-code", "state": pipeline_signature})
        assert resp.status_code == 200
        assert resp.data["status"] == "advance"
        assert resp.data["step"] == "account_selection"
        assert resp.data["stepIndex"] == 1

    def test_oauth_step_invalid_state(self) -> None:
        self._initialize_pipeline()
        resp = self._advance_step({"code": "oauth-code", "state": "invalid-state"})
        assert resp.status_code == 400
        assert resp.data["status"] == "error"
        assert resp.data["data"]["detail"] == "An error occurred while validating your request."

    def test_account_selection_get(self) -> None:
        resp = self._initialize_pipeline()
        pipeline_signature = self._get_pipeline_signature(resp)
        resp = self._advance_step({"code": "oauth-code", "state": pipeline_signature})
        assert resp.data["step"] == "account_selection"

        resp = self._get_step_info()
        assert resp.status_code == 200
        assert resp.data["step"] == "account_selection"
        assert resp.data["data"]["accounts"] == [
            {"accountId": self.vsts_account_id, "accountName": self.vsts_account_name}
        ]

    def test_account_selection_invalid_account(self) -> None:
        resp = self._initialize_pipeline()
        pipeline_signature = self._get_pipeline_signature(resp)
        self._advance_step({"code": "oauth-code", "state": pipeline_signature})

        resp = self._advance_step({"account": "invalid-account"})
        assert resp.status_code == 400
        assert resp.data["status"] == "error"
        assert resp.data["data"]["detail"] == "Invalid Azure DevOps account"

    def test_full_api_pipeline_flow(self) -> None:
        resp = self._initialize_pipeline()
        pipeline_signature = self._get_pipeline_signature(resp)

        resp = self._advance_step({"code": "oauth-code", "state": pipeline_signature})
        assert resp.status_code == 200
        assert resp.data["status"] == "advance"
        assert resp.data["step"] == "account_selection"

        resp = self._advance_step({"account": self.vsts_account_id})
        assert resp.status_code == 200
        assert resp.data["status"] == "complete"
        assert "data" in resp.data

        integration = Integration.objects.get(provider="vsts")
        assert integration.external_id == self.vsts_account_id
        assert integration.name == self.vsts_account_name

        assert OrganizationIntegration.objects.filter(
            organization_id=self.organization.id,
            integration=integration,
        ).exists()

    def test_marketplace_install_auto_advances_account_selection(self) -> None:
        # Marketplace installs supply the account up front as initialData. Since
        # the user is a member of it, the account-selection step signals
        # auto-advance with the pre-selected account.
        resp = self._initialize_with_initial_data({"targetId": self.vsts_account_id})
        assert resp.status_code == 200, resp.content
        pipeline_signature = self._get_pipeline_signature(resp)

        resp = self._advance_step({"code": "oauth-code", "state": pipeline_signature})
        assert resp.status_code == 200, resp.content
        assert resp.data["step"] == "account_selection"
        # The pre-selected account is surfaced so the frontend can advance
        # without prompting; its presence is the auto-advance signal.
        assert resp.data["data"]["account"] == self.vsts_account_id

        # The pre-selected account still goes through the normal verification.
        resp = self._advance_step({"account": self.vsts_account_id})
        assert resp.status_code == 200, resp.content
        assert resp.data["status"] == "complete"

        integration = Integration.objects.get(provider="vsts")
        assert integration.external_id == self.vsts_account_id
        assert integration.name == self.vsts_account_name
        assert OrganizationIntegration.objects.filter(
            organization_id=self.organization.id,
            integration=integration,
        ).exists()

    def test_marketplace_install_does_not_trust_unverified_account(self) -> None:
        # A targetId the user is not a member of must not auto-advance, and must
        # be rejected if submitted -- the supplied account is only a hint, never
        # trusted without membership verification.
        resp = self._initialize_with_initial_data(
            {"targetId": "00000000-0000-0000-0000-000000000000"}
        )
        assert resp.status_code == 200, resp.content
        pipeline_signature = self._get_pipeline_signature(resp)

        resp = self._advance_step({"code": "oauth-code", "state": pipeline_signature})
        assert resp.status_code == 200, resp.content
        assert resp.data["step"] == "account_selection"
        # No pre-selected account is surfaced, so the frontend shows the picker.
        assert "account" not in resp.data["data"]

        resp = self._advance_step({"account": "00000000-0000-0000-0000-000000000000"})
        assert resp.status_code == 400, resp.content
        assert resp.data["data"]["detail"] == "Invalid Azure DevOps account"

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_account_selection_get_with_no_accounts(self, mock_record: MagicMock) -> None:
        responses.replace(
            responses.GET,
            "https://app.vssps.visualstudio.com/_apis/accounts?memberId=%s&api-version=4.1"
            % self.vsts_user_id,
            status=403,
            json={"$id": 1, "message": "Your account is not good"},
        )

        resp = self._initialize_pipeline()
        pipeline_signature = self._get_pipeline_signature(resp)
        resp = self._advance_step({"code": "oauth-code", "state": pipeline_signature})
        assert resp.status_code == 200
        assert resp.data["step"] == "account_selection"

        # Reset so we only capture lifecycle events from the GET step
        mock_record.reset_mock()

        resp = self._get_step_info()
        assert resp.status_code == 200
        assert resp.data["data"]["accounts"] == []

        assert_halt_metric(mock_record, "no_accounts")

    def test_build_integration_uses_oauth_data_state(self) -> None:
        provider = VstsIntegrationProvider()
        pipeline = Mock()
        pipeline.organization = self.organization
        provider.set_pipeline(pipeline)

        data = provider.build_integration(
            {
                "account": {
                    "accountName": self.vsts_account_name,
                    "accountId": self.vsts_account_id,
                },
                "oauth_data": {
                    "access_token": self.access_token,
                    "expires_in": "3600",
                    "refresh_token": self.refresh_token,
                    "token_type": "bearer",
                },
            }
        )

        assert data["external_id"] == self.vsts_account_id
        assert data["name"] == self.vsts_account_name

    def test_initialize_binds_pipeline_state(self) -> None:
        resp = self._initialize_pipeline()
        assert resp.status_code == 200

        request = HttpRequest()
        request.session = self.client.session
        request.user = self.user

        pipeline = IntegrationPipeline.get_for_request(request)
        assert pipeline is not None
        assert pipeline.provider.key == "vsts"

    @responses.activate
    def test_source_url_matches(self) -> None:
        self.assert_installation()
        integration, installation = self._get_integration_and_install()

        test_cases = [
            (
                "https://MyVSTSAccount.visualstudio.com/sentry-backend-monitoring/_git/sentry-backend-monitoring?path=%2Fmyapp%2Fviews.py&version=GBmaster&_a=contents",
                True,
            ),
            (
                "https://MyVSTSAccount.visualstudio.com/DefaultCollection/sentry-backend-monitoring/_git/sentry-backend-monitoring?path=%2Fmyapp%2Fviews.py&version=GBmaster&_a=contents",
                True,
            ),
            (
                "https://MyVSTSAccount.visualstudio.com/sentry-backend-monitoring/_git/sentry-backend-monitoring?path=%2Fmyapp%2Fviews.py&version=GBmaster&_a=contents",
                True,
            ),
            (
                "https://MyVSTSAccount.notvisualstudio.com/sentry-backend-monitoring/_git/sentry-backend-monitoring?path=%2Fmyapp%2Fviews.py&version=GBmaster&_a=contents",
                False,
            ),
            (
                "https://MyVSTSAccount.notvisualstudio.com/DefaultCollection/sentry-backend-monitoring/_git/sentry-backend-monitoring?path=%2Fmyapp%2Fviews.py&version=GBmaster&_a=contents",
                False,
            ),
            ("https://jianyuan.io", False),
        ]
        for source_url, matches in test_cases:
            assert installation.source_url_matches(source_url) == matches

    @responses.activate
    def test_extract_branch_from_source_url(self) -> None:
        self.assert_installation()
        integration, installation = self._get_integration_and_install()

        with assume_test_silo_mode(SiloMode.CELL):
            repo = Repository.objects.create(
                organization_id=self.organization.id,
                name=self.project_a["name"],
                url=f"{self.vsts_base_url}/_git/{self.repo_name}",
                provider="visualstudio",
                external_id=self.repo_id,
                config={"name": self.project_a["name"], "project": self.project_a["name"]},
            )

        test_cases = [
            f"{self.vsts_base_url}/{self.project_a['name']}/_git/{self.repo_name}?path=%2Fmyapp%2Fviews.py&version=GBmaster&_a=contents",
            f"{self.vsts_base_url}/DefaultCollection/_git/{self.repo_name}?path=%2Fmyapp%2Fviews.py&version=GBmaster&_a=contents",
            f"{self.vsts_base_url}/_git/{self.repo_name}?path=%2Fmyapp%2Fviews.py&version=GBmaster&_a=contents",
        ]
        for source_url in test_cases:
            assert installation.extract_branch_from_source_url(repo, source_url) == "master"

    @responses.activate
    def test_extract_source_path_from_source_url(self) -> None:
        self.assert_installation()
        integration, installation = self._get_integration_and_install()

        with assume_test_silo_mode(SiloMode.CELL):
            repo = Repository.objects.create(
                organization_id=self.organization.id,
                name=self.project_a["name"],
                url=f"{self.vsts_base_url}/_git/{self.repo_name}",
                provider="visualstudio",
                external_id=self.repo_id,
                config={"name": self.project_a["name"], "project": self.project_a["name"]},
            )

        test_cases = [
            f"{self.vsts_base_url}/{self.project_a['name']}/_git/{self.repo_name}?path=%2Fmyapp%2Fviews.py&version=GBmaster&_a=contents",
            f"{self.vsts_base_url}/DefaultCollection/_git/{self.repo_name}?path=%2Fmyapp%2Fviews.py&version=GBmaster&_a=contents",
            f"{self.vsts_base_url}/_git/{self.repo_name}?path=%2Fmyapp%2Fviews.py&version=GBmaster&_a=contents",
        ]
        for source_url in test_cases:
            assert (
                installation.extract_source_path_from_source_url(repo, source_url)
                == "myapp/views.py"
            )


@control_silo_test
class VstsIntegrationProviderBuildIntegrationTest(VstsIntegrationTestCase):
    @patch(
        "sentry.integrations.vsts.VstsIntegrationProvider.get_scopes",
        return_value=VstsIntegrationProvider.NEW_SCOPES,
    )
    def test_success(self, mock_get_scopes: MagicMock) -> None:
        state = {
            "account": {"accountName": self.vsts_account_name, "accountId": self.vsts_account_id},
            "base_url": self.vsts_base_url,
            "oauth_data": {
                "access_token": self.access_token,
                "expires_in": "3600",
                "refresh_token": self.refresh_token,
                "token_type": "jwt-bearer",
            },
        }

        integration = VstsIntegrationProvider()
        pipeline = Mock()
        pipeline.organization = self.organization
        integration.set_pipeline(pipeline)
        integration_dict = integration.build_integration(state)

        assert integration_dict["name"] == self.vsts_account_name
        assert integration_dict["external_id"] == self.vsts_account_id
        assert integration_dict["metadata"]["domain_name"] == self.vsts_base_url

        assert integration_dict["user_identity"]["type"] == "vsts"
        assert integration_dict["user_identity"]["external_id"] == self.vsts_account_id
        assert set(integration_dict["user_identity"]["scopes"]) == set(
            VstsIntegrationProvider.NEW_SCOPES
        )

    @patch(
        "sentry.integrations.vsts.VstsIntegrationProvider.get_scopes",
        return_value=VstsIntegrationProvider.NEW_SCOPES,
    )
    def test_create_subscription_forbidden(self, mock_get_scopes: MagicMock) -> None:
        responses.replace(
            responses.POST,
            f"https://{self.vsts_account_name.lower()}.visualstudio.com/_apis/hooks/subscriptions",
            status=403,
            json={
                "$id": 1,
                "message": "The user bob is does not have permission to access this resource",
                "typeKey": "UnauthorizedRequestException",
                "errorCode": 0,
                "eventId": 3000,
            },
        )
        state = {
            "account": {"accountName": self.vsts_account_name, "accountId": self.vsts_account_id},
            "base_url": self.vsts_base_url,
            "oauth_data": {
                "access_token": self.access_token,
                "expires_in": "3600",
                "refresh_token": self.refresh_token,
                "token_type": "jwt-bearer",
            },
        }

        integration = VstsIntegrationProvider()
        pipeline = Mock()
        pipeline.organization = self.organization
        integration.set_pipeline(pipeline)
        with pytest.raises(IntegrationProviderError) as err:
            integration.build_integration(state)
        assert "Azure DevOps organization" in str(err) and "Please ensu" in str(err)

    @patch(
        "sentry.integrations.vsts.VstsIntegrationProvider.get_scopes",
        return_value=VstsIntegrationProvider.NEW_SCOPES,
    )
    def test_create_subscription_unauthorized(self, mock_get_scopes: MagicMock) -> None:
        responses.replace(
            responses.POST,
            f"https://{self.vsts_account_name.lower()}.visualstudio.com/_apis/hooks/subscriptions",
            status=401,
            json={
                "$id": 1,
                "message": "The user bob is not authorized to access this resource",
                "typeKey": "UnauthorizedRequestException",
                "errorCode": 0,
                "eventId": 3000,
            },
        )
        state = {
            "account": {"accountName": self.vsts_account_name, "accountId": self.vsts_account_id},
            "base_url": self.vsts_base_url,
            "oauth_data": {
                "access_token": self.access_token,
                "expires_in": "3600",
                "refresh_token": self.refresh_token,
                "token_type": "jwt-bearer",
            },
        }

        integration = VstsIntegrationProvider()
        pipeline = Mock()
        pipeline.organization = self.organization
        integration.set_pipeline(pipeline)
        with pytest.raises(IntegrationProviderError) as err:
            integration.build_integration(state)
        assert "Azure DevOps organization" in str(err) and "Please ensu" in str(err)


@control_silo_test
class VstsIntegrationTest(VstsIntegrationTestCase):
    def test_format_source_url_with_spaces(self) -> None:
        """Test that format_source_url correctly handles project names with spaces."""
        self.assert_installation()
        integration, installation = self._get_integration_and_install()

        with assume_test_silo_mode(SiloMode.CELL):
            # Create a repository with spaces in the project name
            repo = Repository.objects.create(
                organization_id=self.organization.id,
                name="sentry-sdk",
                url=f"{self.vsts_base_url}/_git/sentry-sdk",
                provider="visualstudio",
                external_id="123456",
                config={
                    "name": "sentry-sdk",
                    "project": "Sentry Error Monitoring",  # Project name with spaces
                },
                integration_id=integration.id,
            )

            # Test with normal project name
            source_url = installation.format_source_url(repo, "src/sentry.js", "master")

            # Verify the URL is correctly encoded (spaces as %20, not double-encoded as %2520)
            assert "Sentry%20Error%20Monitoring" in source_url
            assert "%2520" not in source_url

            # Test with already encoded project name
            repo.config["project"] = "Sentry%20Error%20Monitoring"  # Already encoded project name
            repo.save()

            source_url = installation.format_source_url(repo, "src/sentry.js", "master")

            # Verify the URL is still correctly encoded (not double-encoded)
            assert "Sentry%20Error%20Monitoring" in source_url
            assert "%2520" not in source_url


@control_silo_test
class NewVstsIntegrationTest(VstsIntegrationTestCase):
    def test_get_organization_config(self) -> None:
        self.assert_installation()
        integration, installation = self._get_integration_and_install()

        fields = installation.get_organization_config()

        assert [field["name"] for field in fields] == [
            "sync_status_forward",
            "sync_forward_assignment",
            "sync_comments",
            "sync_status_reverse",
            "sync_reverse_assignment",
        ]

    def test_get_organization_config_failure(self) -> None:
        self.assert_installation()
        integration, installation = self._get_integration_and_install()

        # Set the `default_identity` property and force token expiration
        installation.get_client()
        assert installation.default_identity is not None
        identity = Identity.objects.get(id=installation.default_identity.id)
        identity.data["expires"] = 1566851050
        identity.save()

        # Mock both legacy and new OAuth token endpoints to ensure failure regardless of which is used
        responses.replace(
            responses.POST,
            "https://app.vssps.visualstudio.com/oauth2/token",
            status=400,
            json={"error": "invalid_grant", "message": "The provided authorization grant failed"},
        )
        responses.replace(
            responses.POST,
            "https://login.microsoftonline.com/common/oauth2/v2.0/token",
            status=400,
            json={"error": "invalid_grant", "message": "The provided authorization grant failed"},
        )
        fields = installation.get_organization_config()
        assert fields[0]["disabled"], "Fields should be disabled"

    def test_update_organization_config_remove_all(self) -> None:
        self.assert_installation()

        model = Integration.objects.get(provider="vsts")
        integration = VstsIntegration(model, self.organization.id)

        org_integration = OrganizationIntegration.objects.get(organization_id=self.organization.id)

        data = {"sync_status_forward": {}, "other_option": "hello"}
        IntegrationExternalProject.objects.create(
            organization_integration_id=org_integration.id,
            external_id=1,
            resolved_status="ResolvedStatus1",
            unresolved_status="UnresolvedStatus1",
        )
        IntegrationExternalProject.objects.create(
            organization_integration_id=org_integration.id,
            external_id=2,
            resolved_status="ResolvedStatus2",
            unresolved_status="UnresolvedStatus2",
        )
        IntegrationExternalProject.objects.create(
            organization_integration_id=org_integration.id,
            external_id=3,
            resolved_status="ResolvedStatus3",
            unresolved_status="UnresolvedStatus3",
        )

        integration.update_organization_config(data)

        external_projects = IntegrationExternalProject.objects.all().values_list(
            "external_id", flat=True
        )

        assert list(external_projects) == []

        config = OrganizationIntegration.objects.get(
            organization_id=org_integration.organization_id,
            integration_id=org_integration.integration_id,
        ).config

        assert config == {"sync_status_forward": False, "other_option": "hello"}

    def test_update_organization_config(self) -> None:
        self.assert_installation()

        org_integration = OrganizationIntegration.objects.get(organization_id=self.organization.id)

        model = Integration.objects.get(provider="vsts")
        integration = VstsIntegration(model, self.organization.id)

        # test validation
        data: dict[str, Any] = {
            "sync_status_forward": {1: {"on_resolve": "", "on_unresolve": "UnresolvedStatus1"}}
        }
        with pytest.raises(IntegrationError):
            integration.update_organization_config(data)

        data = {
            "sync_status_forward": {
                1: {"on_resolve": "ResolvedStatus1", "on_unresolve": "UnresolvedStatus1"},
                2: {"on_resolve": "ResolvedStatus2", "on_unresolve": "UnresolvedStatus2"},
                4: {"on_resolve": "ResolvedStatus4", "on_unresolve": "UnresolvedStatus4"},
            },
            "other_option": "hello",
        }
        IntegrationExternalProject.objects.create(
            organization_integration_id=org_integration.id,
            external_id=1,
            resolved_status="UpdateMe",
            unresolved_status="UpdateMe",
        )
        IntegrationExternalProject.objects.create(
            organization_integration_id=org_integration.id,
            external_id=2,
            resolved_status="ResolvedStatus2",
            unresolved_status="UnresolvedStatus2",
        )
        IntegrationExternalProject.objects.create(
            organization_integration_id=org_integration.id,
            external_id=3,
            resolved_status="ResolvedStatus3",
            unresolved_status="UnresolvedStatus3",
        )

        integration.update_organization_config(data)

        external_projects = IntegrationExternalProject.objects.all().order_by("external_id")

        assert external_projects[0].external_id == "1"
        assert external_projects[0].resolved_status == "ResolvedStatus1"
        assert external_projects[0].unresolved_status == "UnresolvedStatus1"

        assert external_projects[1].external_id == "2"
        assert external_projects[1].resolved_status == "ResolvedStatus2"
        assert external_projects[1].unresolved_status == "UnresolvedStatus2"

        assert external_projects[2].external_id == "4"
        assert external_projects[2].resolved_status == "ResolvedStatus4"
        assert external_projects[2].unresolved_status == "UnresolvedStatus4"

        config = OrganizationIntegration.objects.get(
            organization_id=org_integration.organization_id,
            integration_id=org_integration.integration_id,
        ).config

        assert config == {"sync_status_forward": True, "other_option": "hello"}

    def test_update_domain_name(self) -> None:
        account_name = "MyVSTSAccount.visualstudio.com"
        account_uri = "https://MyVSTSAccount.visualstudio.com/"

        self.assert_installation()

        model = Integration.objects.get(provider="vsts")
        model.metadata["domain_name"] = account_name
        model.save()

        integration = VstsIntegration(model, self.organization.id)
        integration.get_client()

        model.refresh_from_db()

        domain_name = model.metadata["domain_name"]
        assert domain_name == account_uri
        assert Integration.objects.get(provider="vsts").metadata["domain_name"] == account_uri

    def test_get_repositories(self) -> None:
        self.assert_installation()
        integration, installation = self._get_integration_and_install()

        result = installation.get_repositories()
        assert len(result) == 1
        assert {
            "name": "ProjectA/cool-service",
            "repo_name": "cool-service",
            "identifier": str(self.repo_id),
            "external_id": str(self.repo_id),
            "url": f"https://{self.vsts_account_name.lower()}.visualstudio.com/_git/{self.repo_name}",
            "instance": self.vsts_base_url,
            "project": "ProjectA",
        } == result[0]

    def test_get_repositories_identity_error(self) -> None:
        self.assert_installation()
        integration, installation = self._get_integration_and_install()

        # Set the `default_identity` property and force token expiration
        installation.get_client()
        assert installation.default_identity is not None
        identity = Identity.objects.get(id=installation.default_identity.id)
        identity.data["expires"] = 1566851050
        identity.save()

        # Mock both legacy and new OAuth token endpoints to ensure failure regardless of which is used
        responses.replace(
            responses.POST,
            "https://app.vssps.visualstudio.com/oauth2/token",
            status=400,
            json={"error": "invalid_grant", "message": "The provided authorization grant failed"},
        )
        responses.replace(
            responses.POST,
            "https://login.microsoftonline.com/common/oauth2/v2.0/token",
            status=400,
            json={"error": "invalid_grant", "message": "The provided authorization grant failed"},
        )
        with pytest.raises(IntegrationError):
            installation.get_repositories()


class RegionVstsIntegrationTest(VstsIntegrationTestCase):
    def setUp(self) -> None:
        super().setUp()
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.assert_installation()
            _, self.installation = self._get_integration_and_install()
            self.user.name = "Sentry Admin"
            self.user.save()

    @patch("sentry.integrations.vsts.client.VstsApiClient.update_work_item")
    def test_create_comment(self, mock_update_work_item: MagicMock) -> None:
        comment_text = "hello world\nThis is a comment.\n\n\n    Glad it's quoted"
        comment = Mock()
        comment.data = {"text": comment_text}

        work_item = self.installation.create_comment("1", self.user.id, comment)

        assert work_item and work_item["id"]
        assert (
            mock_update_work_item.call_args[1]["comment"]
            == "Sentry Admin wrote:\n\n<blockquote>%s</blockquote>" % comment_text
        )

    def test_update_comment(self) -> None:
        group_note = Mock()
        comment = "hello world\nThis is a comment.\n\n\n    I've changed it"
        group_note.data = {"text": comment, "external_id": "123"}

        # Does nothing.
        self.installation.update_comment("1", self.user.id, group_note)
