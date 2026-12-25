from typing import Any

import pytest
import responses
from cryptography.fernet import Fernet
from django.test import override_settings
from django.urls import reverse

from sentry.constants import ObjectStatus
from sentry.integrations.cloudflare.client import (
    CLOUDFLARE_INVALID_ACCOUNT_ID_MESSAGE,
    CLOUDFLARE_INVALID_TOKEN_MESSAGE,
    CLOUDFLARE_MISSING_TELEMETRY_PERMISSION_MESSAGE,
)
from sentry.integrations.cloudflare.integration import (
    CloudflareIntegration,
    CloudflareIntegrationProvider,
)
from sentry.integrations.models.integration import Integration
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.seer.agent.monitoring_providers import (
    get_monitoring_provider_connections,
    refresh_monitoring_provider_integration_token,
)
from sentry.seer.sentry_data_models import RefreshMonitoringProviderTokenErrorResponse
from sentry.shared_integrations.exceptions import IntegrationConfigurationError
from sentry.testutils.cases import APITestCase, IntegrationTestCase, TestCase
from sentry.testutils.helpers import with_feature
from sentry.testutils.silo import control_silo_test
from tests.sentry.integrations.cloudflare.test_client import (
    ACCOUNT_ID,
    AUTHENTICATION_ERROR,
    KEYS_URL,
    VERIFY_URL,
    mock_cloudflare,
)

OTHER_ACCOUNT_ID = "f" * 32
TEST_FERNET_KEY = Fernet.generate_key().decode("utf-8")


def reject_token() -> None:
    responses.add(responses.GET, VERIFY_URL, status=401, json=AUTHENTICATION_ERROR)


@control_silo_test
class CloudflareIntegrationProviderTest(IntegrationTestCase):
    provider = CloudflareIntegrationProvider

    def _provider(self) -> CloudflareIntegrationProvider:
        provider = self.provider()
        provider.set_pipeline(self.pipeline)
        return provider

    def _create_integration(self) -> Integration:
        return self.create_integration(
            organization=self.organization,
            provider="cloudflare",
            external_id=str(self.organization.id),
            name=f"Cloudflare ({ACCOUNT_ID})",
            metadata={"token": "cfat_old"},
            oi_params={"config": {"account_id": ACCOUNT_ID}},
        )

    def _installation(self, integration: Integration) -> CloudflareIntegration:
        installation = integration.get_installation(organization_id=self.organization.id)
        assert isinstance(installation, CloudflareIntegration)
        return installation

    def _org_integration_config(self, integration: Integration) -> dict[str, Any]:
        return OrganizationIntegration.objects.get(
            organization_id=self.organization.id, integration_id=integration.id
        ).config

    def test_provider_is_single_install_and_flagged(self) -> None:
        provider = self.provider()
        assert provider.key == "cloudflare"
        assert provider.name == "Cloudflare for Seer"
        assert provider.allow_multiple is False
        assert provider.requires_feature_flag is True

    def test_build_integration_keeps_token_out_of_config(self) -> None:
        result = self._provider().build_integration(
            {"config": {"account_id": ACCOUNT_ID, "token": "cfat_token"}}
        )

        assert result == {
            "external_id": str(self.organization.id),
            "name": f"Cloudflare ({ACCOUNT_ID})",
            "metadata": {"token": "cfat_token"},
            "post_install_data": {"config": {"account_id": ACCOUNT_ID}},
        }

    def test_build_integration_raises_when_config_is_missing(self) -> None:
        with pytest.raises(IntegrationConfigurationError):
            self._provider().build_integration({})

    @responses.activate
    def test_update_replaces_token(self) -> None:
        integration = self._create_integration()
        mock_cloudflare()

        self._installation(integration).update_organization_config(
            {"account_id": ACCOUNT_ID, "token": " cfat_new "}
        )

        integration.refresh_from_db()
        assert integration.metadata == {"token": "cfat_new"}
        assert self._org_integration_config(integration) == {"account_id": ACCOUNT_ID}
        assert responses.calls[0].request.headers["Authorization"] == "Bearer cfat_new"

    @responses.activate
    def test_update_with_blank_token_rechecks_stored_token(self) -> None:
        integration = self._create_integration()
        reject_token()

        with pytest.raises(IntegrationConfigurationError, match="rejected the token"):
            self._installation(integration).update_organization_config(
                {"account_id": ACCOUNT_ID, "token": ""}
            )

        assert responses.calls[0].request.headers["Authorization"] == "Bearer cfat_old"

    @responses.activate
    def test_update_changes_account(self) -> None:
        integration = self._create_integration()
        account_url = f"https://api.cloudflare.com/client/v4/accounts/{OTHER_ACCOUNT_ID}"
        responses.add(
            responses.GET,
            f"{account_url}/tokens/verify",
            json={"success": True, "result": {"status": "active"}},
        )
        responses.add(
            responses.POST,
            f"{account_url}/workers/observability/telemetry/keys",
            json={"success": True, "result": []},
        )
        responses.add(
            responses.GET, f"{account_url}/workers/workers", json={"success": True, "result": []}
        )

        self._installation(integration).update_organization_config(
            {"account_id": OTHER_ACCOUNT_ID, "token": "cfat_other"}
        )

        integration.refresh_from_db()
        assert integration.name == f"Cloudflare ({OTHER_ACCOUNT_ID})"
        assert integration.metadata == {"token": "cfat_other"}
        assert self._org_integration_config(integration) == {"account_id": OTHER_ACCOUNT_ID}

    @responses.activate
    def test_failed_update_keeps_current_connection(self) -> None:
        integration = self._create_integration()
        reject_token()

        with pytest.raises(IntegrationConfigurationError):
            self._installation(integration).update_organization_config({"token": "cfat_bad"})

        integration.refresh_from_db()
        assert integration.metadata == {"token": "cfat_old"}
        assert self._org_integration_config(integration) == {"account_id": ACCOUNT_ID}

    def test_uninstall_removes_token(self) -> None:
        integration = self._create_integration()

        self._installation(integration).uninstall()

        integration.refresh_from_db()
        assert integration.metadata == {}


@control_silo_test
class CloudflareApiPipelineTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)
        self.url = reverse(
            "sentry-api-0-organization-pipeline",
            args=[self.organization.slug, "integration_pipeline"],
        )

    def _initialize_pipeline(self) -> Any:
        return self.client.post(
            self.url, data={"action": "initialize", "provider": "cloudflare"}, format="json"
        )

    def _submit(self, **data: str) -> Any:
        return self.client.post(
            self.url, data={"accountId": ACCOUNT_ID, "token": "cfat_token", **data}, format="json"
        )

    def test_requires_feature_flag(self) -> None:
        assert self._initialize_pipeline().status_code == 404

    @responses.activate
    @with_feature("organizations:integrations-cloudflare")
    def test_retry_after_rejected_credentials(self) -> None:
        response = self._initialize_pipeline()
        assert response.status_code == 200
        assert response.data["step"] == "cloudflare_credentials"

        response = self._submit(accountId="my-account")
        assert response.status_code == 400
        assert response.data["data"]["detail"] == CLOUDFLARE_INVALID_ACCOUNT_ID_MESSAGE
        assert len(responses.calls) == 0

        reject_token()
        response = self._submit(token="cfat_bad")
        assert response.status_code == 400
        assert response.data["data"]["detail"] == CLOUDFLARE_INVALID_TOKEN_MESSAGE

        responses.reset()
        mock_cloudflare()
        responses.replace(responses.POST, KEYS_URL, status=403, json=AUTHENTICATION_ERROR)
        response = self._submit()
        assert response.status_code == 400
        assert response.data["data"]["detail"] == CLOUDFLARE_MISSING_TELEMETRY_PERMISSION_MESSAGE
        assert not Integration.objects.filter(provider="cloudflare").exists()

        responses.reset()
        mock_cloudflare()
        response = self._submit(accountId=f" {ACCOUNT_ID.upper()} ")
        assert response.status_code == 200
        assert response.data["status"] == "complete"
        assert "cfat_token" not in response.content.decode()
        integration = Integration.objects.get(
            provider="cloudflare", external_id=str(self.organization.id)
        )
        assert integration.metadata == {"token": "cfat_token"}
        assert OrganizationIntegration.objects.get(
            organization_id=self.organization.id, integration_id=integration.id
        ).config == {"account_id": ACCOUNT_ID}

    @responses.activate
    def test_settings_api_never_returns_token(self) -> None:
        integration = self.create_integration(
            organization=self.organization,
            provider="cloudflare",
            external_id=str(self.organization.id),
            metadata={"token": "cfat_old"},
            oi_params={"config": {"account_id": ACCOUNT_ID}},
        )
        url = reverse(
            "sentry-api-0-organization-integration-details",
            args=[self.organization.slug, integration.id],
        )
        mock_cloudflare()

        update = self.client.post(url, data={"token": "cfat_new"}, format="json")
        details = self.client.get(url)

        assert update.status_code == 200
        assert details.status_code == 200
        assert details.data["configData"] == {"account_id": ACCOUNT_ID}
        assert "cfat_" not in update.content.decode() + details.content.decode()


@override_settings(SEER_GHE_ENCRYPT_KEY=TEST_FERNET_KEY)
@with_feature("organizations:seer-infra-telemetry")
@with_feature("organizations:integrations-cloudflare")
class CloudflareOrgMonitoringProviderTest(TestCase):
    def _create_integration(
        self,
        *,
        metadata: dict[str, str] | None = None,
        config: dict[str, str] | None = None,
        status: int = ObjectStatus.ACTIVE,
        org_integration_status: int = ObjectStatus.ACTIVE,
    ) -> Integration:
        return self.create_integration(
            organization=self.organization,
            provider="cloudflare",
            external_id=str(self.organization.id),
            metadata={"token": "cfat_token"} if metadata is None else metadata,
            status=status,
            oi_params={
                "status": org_integration_status,
                "config": {"account_id": ACCOUNT_ID} if config is None else config,
            },
        )

    def test_connection_is_limited_to_the_account(self) -> None:
        integration = self._create_integration()

        [connection] = get_monitoring_provider_connections(self.organization, None)

        assert connection["provider_key"] == "cloudflare"
        assert connection["url"] == "https://api.cloudflare.com/client/v4"
        assert connection["integration_id"] == integration.id
        assert connection["auth_method"] == "account_token"
        assert connection["refreshable"] is False
        assert connection["provider_organizations"] == [ACCOUNT_ID]
        authorization = connection["encrypted_auth_headers"]["Authorization"]
        decrypted = Fernet(TEST_FERNET_KEY.encode()).decrypt(authorization.encode()).decode()
        assert decrypted == "Bearer cfat_token"

    @with_feature({"organizations:integrations-cloudflare": False})
    def test_no_connection_without_provider_flag(self) -> None:
        self._create_integration()

        assert get_monitoring_provider_connections(self.organization, None) == []

    def test_no_connection_when_integration_is_not_active(self) -> None:
        self._create_integration(status=ObjectStatus.DISABLED)

        assert get_monitoring_provider_connections(self.organization, None) == []

    def test_no_connection_after_uninstall(self) -> None:
        self._create_integration(org_integration_status=ObjectStatus.PENDING_DELETION)

        assert get_monitoring_provider_connections(self.organization, None) == []

    def test_no_connection_without_token(self) -> None:
        self._create_integration(metadata={})

        assert get_monitoring_provider_connections(self.organization, None) == []

    def test_no_connection_without_account_id(self) -> None:
        # Seer would otherwise accept any account.
        self._create_integration(config={})

        assert get_monitoring_provider_connections(self.organization, None) == []

    def test_token_cannot_be_refreshed(self) -> None:
        integration = self._create_integration()

        assert refresh_monitoring_provider_integration_token(
            organization_id=self.organization.id, integration_id=integration.id
        ) == RefreshMonitoringProviderTokenErrorResponse(error="integration_not_found")
