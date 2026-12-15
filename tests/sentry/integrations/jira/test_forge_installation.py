from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import MagicMock, patch

import meteorjson as orjson
import pytest
import responses
from cryptography.fernet import Fernet
from django.core.cache import cache
from django.urls import reverse

from sentry.constants import ObjectStatus
from sentry.integrations.atlassian_forge.installation import (
    FORGE_SYSTEM_TOKEN_MIN_TTL,
    FORGE_UNINSTALLED_AT_KEY,
    uninstalled_cache_key,
)
from sentry.integrations.atlassian_forge.invocation_token import (
    ForgeInvocation,
    ForgeInvocationTokenError,
    ForgeSigningKeysUnavailableError,
)
from sentry.integrations.jira.forge.client import CONNECT_CLIENT_KEY_PROPERTY
from sentry.integrations.jira.tasks import record_forge_uninstall, sync_forge_installation
from sentry.integrations.models.integration import Integration
from sentry.shared_integrations.exceptions import ApiError
from sentry.testutils.cases import APITestCase, TestCase
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.helpers.options import override_options
from sentry.testutils.silo import control_silo_test

CLOUD_ID = "11111111-2222-3333-4444-555555555555"
API_BASE_URL = f"https://api.atlassian.com/ex/jira/{CLOUD_ID}"
INSTALLATION_ID = "ari:cloud:ecosystem::installation/test-installation"
APP_ID = "ari:cloud:ecosystem::app/test"
SYSTEM_TOKEN_EXPIRES_AT = 1900000000
# Atlassian requires system tokens to be treated as opaque.
SYSTEM_TOKEN = "opaque-system-token"


def _invocation(**overrides: str | None) -> ForgeInvocation:
    fields: dict[str, str | None] = {
        "app_id": "ari:cloud:ecosystem::app/test",
        "installation_id": INSTALLATION_ID,
        "api_base_url": API_BASE_URL,
        "cloud_id": CLOUD_ID,
        "environment_type": "DEVELOPMENT",
        "module_key": "jira-forge-installed",
        "principal": None,
    }
    fields.update(overrides)
    return ForgeInvocation(**fields)  # type: ignore[arg-type]


@control_silo_test
@patch("sentry.integrations.jira.webhooks.forge_installation.sync_forge_installation")
@patch("sentry.integrations.atlassian_forge.invocation_token.verify_forge_invocation_token")
class JiraForgeInstallationWebhookTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.url = reverse("sentry-extensions-jira-forge-installation")
        self.headers = {"Authorization": "Bearer fit", "X-Forge-OAuth-System": SYSTEM_TOKEN}

    def test_queues_encrypted_installation(
        self, mock_verify: MagicMock, mock_task: MagicMock
    ) -> None:
        mock_verify.return_value = _invocation()
        fernet = Fernet(Fernet.generate_key())

        with patch(
            "sentry.utils.security.encrypted_field_key_store.FernetKeyStore.get_primary_fernet",
            return_value=("key", fernet),
        ):
            response = self.client.post(self.url, headers=self.headers)

        assert response.status_code == 202
        mock_verify.assert_called_once_with("fit", app_ids=[])
        kwargs = mock_task.delay.call_args.kwargs
        assert SYSTEM_TOKEN not in kwargs["encrypted_payload"]
        with (
            patch(
                "sentry.integrations.atlassian_forge.installation.FernetKeyStore.get_fernet_for_key_id",
                return_value=fernet,
            ),
            patch(
                "sentry.integrations.jira.tasks.ForgeInstallationClient.get_connect_client_key",
                return_value="connect-client-key",
            ) as mock_get_key,
            pytest.raises(Integration.DoesNotExist),
        ):
            sync_forge_installation(**kwargs)
        mock_get_key.assert_called_once_with()

    @freeze_time("2025-01-01 00:00:00")
    def test_takes_site_from_api_base_url(
        self, mock_verify: MagicMock, mock_task: MagicMock
    ) -> None:
        # Backend invocations like lifecycle events can have an empty `context`.
        mock_verify.return_value = _invocation(cloud_id=None)
        fernet = Fernet(Fernet.generate_key())

        with patch(
            "sentry.utils.security.encrypted_field_key_store.FernetKeyStore.get_primary_fernet",
            return_value=("key", fernet),
        ):
            response = self.client.post(self.url, headers=self.headers)

        assert response.status_code == 202
        payload = orjson.loads(
            fernet.decrypt(mock_task.delay.call_args.kwargs["encrypted_payload"])
        )
        assert payload["cloud_id"] == CLOUD_ID
        # Two hours from receipt, the token's guaranteed minimum lifetime.
        assert payload["system_token_expires_at"] == 1735689600 + 2 * 60 * 60

    @patch("sentry.integrations.jira.webhooks.forge_installation.record_forge_uninstall")
    def test_records_pre_uninstall(
        self, mock_uninstall: MagicMock, mock_verify: MagicMock, mock_task: MagicMock
    ) -> None:
        mock_verify.return_value = _invocation(module_key="pre-uninstall")

        # preUninstall calls carry no system token.
        response = self.client.post(self.url, headers={"Authorization": "Bearer fit"})

        assert response.status_code == 202
        mock_uninstall.assert_called_once_with(cloud_id=CLOUD_ID, installation_id=INSTALLATION_ID)
        assert not mock_task.delay.called

    def test_rejects_bad_requests(self, mock_verify: MagicMock, mock_task: MagicMock) -> None:
        mock_verify.side_effect = ForgeInvocationTokenError("bad")
        assert self.client.post(self.url, headers=self.headers).status_code == 401
        assert self.client.post(self.url).status_code == 401
        mock_verify.side_effect = ForgeSigningKeysUnavailableError("down")
        assert self.client.post(self.url, headers=self.headers).status_code == 503

        mock_verify.side_effect = None
        # The system token is sent to api_base_url, so it must be Atlassian's API for the site.
        mock_verify.return_value = _invocation(api_base_url="https://attacker.example.com")
        assert self.client.post(self.url, headers=self.headers).status_code == 400
        mock_verify.return_value = _invocation(api_base_url=f"{API_BASE_URL}/extra")
        assert self.client.post(self.url, headers=self.headers).status_code == 400
        mock_verify.return_value = _invocation(cloud_id="99999999-2222-3333-4444-555555555555")
        assert self.client.post(self.url, headers=self.headers).status_code == 400
        mock_verify.return_value = _invocation()
        response = self.client.post(self.url, headers={"Authorization": "Bearer fit"})
        assert response.status_code == 400

        assert not mock_task.delay.called


@control_silo_test
class SyncForgeInstallationTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.fernet = Fernet(Fernet.generate_key())
        self.property_url = (
            f"{API_BASE_URL}/rest/atlassian-connect/1/addons/testserver.jira/properties/"
            f"{CONNECT_CLIENT_KEY_PROPERTY}"
        )
        self.server_info_url = f"{API_BASE_URL}/rest/api/3/serverInfo"

    def sync(
        self,
        installation_id: str = INSTALLATION_ID,
        system_token_expires_at: int = SYSTEM_TOKEN_EXPIRES_AT,
    ) -> None:
        payload = {
            "app_id": APP_ID,
            "installation_id": installation_id,
            "cloud_id": CLOUD_ID,
            "api_base_url": API_BASE_URL,
            "system_token": SYSTEM_TOKEN,
            "system_token_expires_at": system_token_expires_at,
        }
        with patch(
            "sentry.integrations.atlassian_forge.installation.FernetKeyStore.get_fernet_for_key_id",
            return_value=self.fernet,
        ):
            sync_forge_installation("key", self.fernet.encrypt(orjson.dumps(payload)).decode())

    def forge_metadata(self, installation_id: str = INSTALLATION_ID) -> dict[str, object]:
        return {
            "cloud_id": CLOUD_ID,
            "installation_id": installation_id,
            "api_base_url": API_BASE_URL,
            "system_token": SYSTEM_TOKEN,
            "system_token_expires_at": SYSTEM_TOKEN_EXPIRES_AT,
        }

    @responses.activate
    def test_records_forge_installation_on_connect_integration(self) -> None:
        integration = self.create_integration(
            organization=self.organization,
            external_id="connect-client-key",
            provider="jira",
            metadata={"shared_secret": "secret", "base_url": "https://example.atlassian.net"},
        )
        responses.get(self.property_url, json={"value": "connect-client-key"})

        self.sync()
        self.sync(installation_id="ari:cloud:ecosystem::installation/reinstalled")

        integration.refresh_from_db()
        assert integration.external_id == "connect-client-key"
        assert integration.metadata == {
            "shared_secret": "secret",
            "base_url": "https://example.atlassian.net",
            "forge": self.forge_metadata("ari:cloud:ecosystem::installation/reinstalled"),
        }
        assert responses.calls[0].request.headers["Authorization"] == f"Bearer {SYSTEM_TOKEN}"

    @responses.activate
    @override_options({"jira.forge.native-app-ids": [APP_ID]})
    def test_creates_forge_only_integration_keyed_by_cloud_id(self) -> None:
        responses.get(
            self.server_info_url,
            json={"baseUrl": "https://example.atlassian.net", "serverTitle": "Example"},
        )

        self.sync()
        # A reinstall finds the integration by cloud ID without calling Jira again.
        self.sync(installation_id="ari:cloud:ecosystem::installation/reinstalled")

        integration = Integration.objects.get(provider="jira", external_id=CLOUD_ID)
        assert integration.name == "Example"
        assert integration.metadata == {
            "base_url": "https://example.atlassian.net",
            "domain_name": "example.atlassian.net",
            "forge": self.forge_metadata("ari:cloud:ecosystem::installation/reinstalled"),
        }
        # A Forge-native app never has a Connect install to look up.
        assert len(responses.calls) == 1

    @responses.activate
    @override_options({"jira.forge.native-app-ids": [APP_ID]})
    def test_keeps_the_newest_token(self) -> None:
        responses.get(
            self.server_info_url,
            json={"baseUrl": "https://example.atlassian.net", "serverTitle": "Example"},
        )

        self.sync()
        # A delayed retry carrying an older token.
        self.sync(system_token_expires_at=SYSTEM_TOKEN_EXPIRES_AT - 60)

        integration = Integration.objects.get(provider="jira", external_id=CLOUD_ID)
        assert integration.metadata["forge"] == self.forge_metadata()

    @responses.activate
    @override_options({"jira.forge.native-app-ids": [APP_ID]})
    def test_uninstall_then_reinstall(self) -> None:
        responses.get(
            self.server_info_url,
            json={"baseUrl": "https://example.atlassian.net", "serverTitle": "Example"},
        )
        self.sync()
        integration = Integration.objects.get(provider="jira", external_id=CLOUD_ID)

        # Another installation on the site can't uninstall it.
        record_forge_uninstall(
            cloud_id=CLOUD_ID, installation_id="ari:cloud:ecosystem::installation/other"
        )
        integration.refresh_from_db()
        assert integration.status == ObjectStatus.ACTIVE

        # The installed token was received 2 hours before it expires.
        received = SYSTEM_TOKEN_EXPIRES_AT - FORGE_SYSTEM_TOKEN_MIN_TTL
        with freeze_time(datetime.fromtimestamp(received + 60, UTC)):
            record_forge_uninstall(cloud_id=CLOUD_ID, installation_id=INSTALLATION_ID)
        integration.refresh_from_db()
        assert integration.status == ObjectStatus.DISABLED
        assert "forge" not in integration.metadata

        # A sync for the uninstalled installation that was already queued is ignored, even
        # once the cache entry is gone: its token arrived before the uninstall.
        self.sync(system_token_expires_at=SYSTEM_TOKEN_EXPIRES_AT + 30)
        cache_key = uninstalled_cache_key("jira", INSTALLATION_ID)
        uninstalled_at = cache.get(cache_key)
        cache.delete(cache_key)
        self.sync(system_token_expires_at=SYSTEM_TOKEN_EXPIRES_AT + 30)
        integration.refresh_from_db()
        assert integration.status == ObjectStatus.DISABLED
        assert "forge" not in integration.metadata

        # A reinstall afterwards turns it back on, even with the same installation ID and
        # while the uninstall is still cached.
        cache.set(cache_key, uninstalled_at, 60)
        self.sync(system_token_expires_at=SYSTEM_TOKEN_EXPIRES_AT + 120)
        integration.refresh_from_db()
        assert integration.status == ObjectStatus.ACTIVE
        assert integration.metadata["forge"]["installation_id"] == INSTALLATION_ID
        assert FORGE_UNINSTALLED_AT_KEY not in integration.metadata

    @override_options({"jira.forge.native-app-ids": [APP_ID]})
    def test_uninstall_while_the_install_sync_calls_jira(self) -> None:
        def uninstall_then_answer(*args: object) -> dict[str, str]:
            record_forge_uninstall(cloud_id=CLOUD_ID, installation_id=INSTALLATION_ID)
            return {"baseUrl": "https://example.atlassian.net", "serverTitle": "Example"}

        received = SYSTEM_TOKEN_EXPIRES_AT - FORGE_SYSTEM_TOKEN_MIN_TTL
        with (
            patch(
                "sentry.integrations.jira.tasks.ForgeInstallationClient.get_server_info",
                side_effect=uninstall_then_answer,
            ),
            freeze_time(datetime.fromtimestamp(received + 60, UTC)),
        ):
            self.sync()

        integration = Integration.objects.get(provider="jira", external_id=CLOUD_ID)
        assert "forge" not in integration.metadata

    @responses.activate
    @override_options({"jira.forge.native-app-ids": [APP_ID]})
    def test_uninstall_before_the_install_sync_runs(self) -> None:
        # Uninstalled while the install's sync was still queued or retrying.
        received = SYSTEM_TOKEN_EXPIRES_AT - FORGE_SYSTEM_TOKEN_MIN_TTL
        with freeze_time(datetime.fromtimestamp(received + 60, UTC)):
            record_forge_uninstall(cloud_id=CLOUD_ID, installation_id=INSTALLATION_ID)

        self.sync()

        assert not Integration.objects.filter(provider="jira", external_id=CLOUD_ID).exists()
        assert len(responses.calls) == 0

    @responses.activate
    @override_options({"jira.forge.native-app-ids": [APP_ID]})
    @patch("sentry.integrations.atlassian_forge.installation.metrics")
    def test_records_the_interval_between_refreshes(self, mock_metrics: MagicMock) -> None:
        responses.get(
            self.server_info_url,
            json={"baseUrl": "https://example.atlassian.net", "serverTitle": "Example"},
        )

        self.sync()
        # A repeated delivery of the same token, then the next hourly refresh.
        self.sync()
        self.sync(system_token_expires_at=SYSTEM_TOKEN_EXPIRES_AT + 3600)
        # A reinstall isn't a refresh.
        self.sync(
            installation_id="ari:cloud:ecosystem::installation/reinstalled",
            system_token_expires_at=SYSTEM_TOKEN_EXPIRES_AT + 7200,
        )

        mock_metrics.distribution.assert_called_once_with(
            "jira.forge.token_refresh_interval",
            3600,
            tags={"kind": "forge"},
            unit="second",
        )

    @responses.activate
    @patch("sentry.integrations.atlassian_forge.installation.metrics")
    def test_tags_refreshes_of_connect_integrations(self, mock_metrics: MagicMock) -> None:
        self.create_integration(
            organization=self.organization,
            external_id="connect-client-key",
            provider="jira",
            metadata={"shared_secret": "secret", "forge": self.forge_metadata()},
        )
        responses.get(self.property_url, json={"value": "connect-client-key"})

        self.sync(system_token_expires_at=SYSTEM_TOKEN_EXPIRES_AT + 3600)

        assert mock_metrics.distribution.call_args.kwargs["tags"] == {"kind": "connect"}

    @responses.activate
    def test_does_not_record_unless_the_site_matches(self) -> None:
        integration = self.create_integration(
            organization=self.organization,
            external_id="connect-client-key",
            provider="jira",
            metadata={"forge": {**self.forge_metadata(), "cloud_id": "other-site"}},
        )

        # The Connect `installed` callback hasn't created the integration yet; the task retries.
        responses.get(self.property_url, json={"value": "unknown-client-key"})
        with pytest.raises(Integration.DoesNotExist):
            self.sync()

        # Jira hasn't granted API access yet; the task retries.
        responses.replace(responses.GET, self.property_url, status=403)
        with pytest.raises(ApiError):
            self.sync()
        # A missing clientKey is retried too, never taken to mean there's no Connect install.
        responses.replace(responses.GET, self.property_url, status=404)
        with pytest.raises(ApiError):
            self.sync()
        assert not Integration.objects.filter(provider="jira", external_id=CLOUD_ID).exists()

        # The integration is already linked to a different site.
        responses.replace(responses.GET, self.property_url, json={"value": "connect-client-key"})
        with pytest.raises(ValueError):
            self.sync()

        integration.refresh_from_db()
        assert integration.metadata["forge"]["cloud_id"] == "other-site"
