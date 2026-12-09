from __future__ import annotations

from unittest.mock import MagicMock, patch

import meteorjson as orjson
from cryptography.fernet import Fernet
from django.urls import reverse

from sentry.constants import ObjectStatus
from sentry.integrations.atlassian_forge.installation import FORGE_UNINSTALLED_AT_KEY
from sentry.integrations.atlassian_forge.invocation_token import (
    ForgeInvocation,
    ForgeInvocationTokenError,
)
from sentry.integrations.models.integration import Integration
from sentry.testutils.cases import APITestCase
from sentry.testutils.silo import control_silo_test

WORKSPACE_UUID = "{b7ea02c9-0871-4858-a2a6-a190d7de977c}"
INSTALLATION_ID = "ari:cloud:ecosystem::installation/test"
SYSTEM_TOKEN = "opaque-system-token"


def _invocation(**overrides: str | None) -> ForgeInvocation:
    fields: dict[str, str | None] = {
        "app_id": "ari:cloud:ecosystem::app/test",
        "installation_id": INSTALLATION_ID,
        "api_base_url": "https://api.bitbucket.org",
        "cloud_id": None,
        "environment_type": "DEVELOPMENT",
        "module_key": "installation",
        "principal": None,
        "workspace_id": WORKSPACE_UUID,
    }
    fields.update(overrides)
    return ForgeInvocation(**fields)  # type: ignore[arg-type]


@control_silo_test
@patch("sentry.integrations.bitbucket.forge.installation_endpoint.sync_forge_installation")
@patch("sentry.integrations.atlassian_forge.invocation_token.verify_forge_invocation_token")
class BitbucketForgeInstallationEndpointTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.url = reverse("sentry-extensions-bitbucket-forge-installation")
        self.headers = {"Authorization": "Bearer fit", "X-Forge-OAuth-System": SYSTEM_TOKEN}

    def test_queues_encrypted_installation(
        self, mock_verify: MagicMock, mock_task: MagicMock
    ) -> None:
        fernet = Fernet(Fernet.generate_key())
        for module_key in ("installation", "token-refresh"):
            mock_verify.return_value = _invocation(module_key=module_key)
            mock_task.reset_mock()
            with patch(
                "sentry.utils.security.encrypted_field_key_store.FernetKeyStore.get_primary_fernet",
                return_value=("key", fernet),
            ):
                response = self.client.post(self.url, headers=self.headers)

            assert response.status_code == 202
            kwargs = mock_task.delay.call_args.kwargs
            assert SYSTEM_TOKEN not in kwargs["encrypted_payload"]
            payload = orjson.loads(fernet.decrypt(kwargs["encrypted_payload"].encode()))
            assert payload["workspace_uuid"] == WORKSPACE_UUID
            assert payload["installation_id"] == INSTALLATION_ID
            assert payload["api_base_url"] == "https://api.bitbucket.org"
            assert payload["system_token"] == SYSTEM_TOKEN

    def test_reads_workspace_from_event_context(
        self, mock_verify: MagicMock, mock_task: MagicMock
    ) -> None:
        mock_verify.return_value = _invocation(workspace_id=None)
        ari = f"ari:cloud:bitbucket::workspace/{WORKSPACE_UUID.strip('{}')}"

        with patch(
            "sentry.utils.security.encrypted_field_key_store.FernetKeyStore.get_primary_fernet",
            return_value=("key", Fernet(Fernet.generate_key())),
        ):
            response = self.client.post(
                self.url, data={"context": ari}, format="json", headers=self.headers
            )

        assert response.status_code == 202
        assert mock_task.delay.called

    def test_rejects_bad_requests(self, mock_verify: MagicMock, mock_task: MagicMock) -> None:
        mock_verify.side_effect = ForgeInvocationTokenError("bad")
        assert self.client.post(self.url, headers=self.headers).status_code == 401
        mock_verify.side_effect = None

        mock_verify.return_value = _invocation(module_key="sentry-settings")
        assert self.client.post(self.url, headers=self.headers).status_code == 403

        mock_verify.return_value = _invocation(workspace_id=None)
        assert self.client.post(self.url, headers=self.headers).status_code == 400

        # The system token is only ever sent to Bitbucket's API.
        mock_verify.return_value = _invocation(api_base_url="https://attacker.example.com")
        assert self.client.post(self.url, headers=self.headers).status_code == 400

        mock_verify.return_value = _invocation()
        assert self.client.post(self.url, headers={"Authorization": "Bearer fit"}).status_code == (
            400
        )
        assert not mock_task.delay.called

    def test_pre_uninstall_disables_integration(
        self, mock_verify: MagicMock, mock_task: MagicMock
    ) -> None:
        integration = self.create_provider_integration(
            provider="bitbucket",
            external_id=WORKSPACE_UUID,
            metadata={"forge": {"installation_id": INSTALLATION_ID}},
        )
        mock_verify.return_value = _invocation(module_key="pre-uninstall")

        response = self.client.post(self.url, headers={"Authorization": "Bearer fit"})

        assert response.status_code == 202
        integration = Integration.objects.get(id=integration.id)
        assert integration.status == ObjectStatus.DISABLED
        assert "forge" not in integration.metadata
        assert FORGE_UNINSTALLED_AT_KEY in integration.metadata
        assert not mock_task.delay.called
