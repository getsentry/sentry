from __future__ import annotations

from unittest.mock import patch

import meteorjson as orjson
import responses
from cryptography.fernet import Fernet
from django.core.cache import cache

from sentry.constants import ObjectStatus
from sentry.integrations.atlassian_forge.installation import (
    FORGE_SYSTEM_TOKEN_MIN_TTL,
    uninstalled_cache_key,
)
from sentry.integrations.bitbucket.tasks import sync_forge_installation
from sentry.integrations.models.integration import Integration
from sentry.testutils.cases import TestCase
from sentry.testutils.silo import control_silo_test

WORKSPACE_UUID = "{b7ea02c9-0871-4858-a2a6-a190d7de977c}"
INSTALLATION_ID = "ari:cloud:ecosystem::installation/test"
API_BASE_URL = "https://api.bitbucket.org"
SYSTEM_TOKEN = "opaque-system-token"
SYSTEM_TOKEN_EXPIRES_AT = 1900000000
WORKSPACE_URL = f"{API_BASE_URL}/2.0/workspaces/{WORKSPACE_UUID}"


@control_silo_test
class SyncForgeInstallationTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        cache.clear()
        self.fernet = Fernet(Fernet.generate_key())

    def sync(self, system_token_expires_at: int = SYSTEM_TOKEN_EXPIRES_AT) -> None:
        payload = {
            "app_id": "ari:cloud:ecosystem::app/test",
            "installation_id": INSTALLATION_ID,
            "workspace_uuid": WORKSPACE_UUID,
            "api_base_url": API_BASE_URL,
            "system_token": SYSTEM_TOKEN,
            "system_token_expires_at": system_token_expires_at,
        }
        with patch(
            "sentry.integrations.atlassian_forge.installation.FernetKeyStore.get_fernet_for_key_id",
            return_value=self.fernet,
        ):
            sync_forge_installation("key", self.fernet.encrypt(orjson.dumps(payload)).decode())

    def forge_metadata(
        self, system_token_expires_at: int = SYSTEM_TOKEN_EXPIRES_AT
    ) -> dict[str, object]:
        return {
            "workspace_uuid": WORKSPACE_UUID,
            "installation_id": INSTALLATION_ID,
            "api_base_url": API_BASE_URL,
            "system_token": SYSTEM_TOKEN,
            "system_token_expires_at": system_token_expires_at,
        }

    @responses.activate
    def test_creates_integration_keyed_by_workspace_uuid(self) -> None:
        responses.get(
            WORKSPACE_URL,
            json={
                "uuid": WORKSPACE_UUID,
                "slug": "acme",
                "links": {"avatar": {"href": "https://bitbucket.org/acme/avatar"}},
            },
        )

        self.sync()

        integration = Integration.objects.get(provider="bitbucket", external_id=WORKSPACE_UUID)
        assert integration.name == "acme"
        assert integration.metadata == {
            "domain_name": "bitbucket.org/acme",
            "icon": "https://bitbucket.org/acme/avatar",
            "uuid": WORKSPACE_UUID,
            "type": "team",
            "forge": self.forge_metadata(),
        }
        assert not integration.organizationintegration_set.exists()
        assert responses.calls[0].request.headers["Authorization"] == f"Bearer {SYSTEM_TOKEN}"

    @responses.activate
    def test_refreshes_token_on_existing_integration(self) -> None:
        integration = self.create_provider_integration(
            provider="bitbucket",
            external_id=WORKSPACE_UUID,
            name="acme",
            metadata={"domain_name": "bitbucket.org/acme", "forge": self.forge_metadata()},
        )

        self.sync(system_token_expires_at=SYSTEM_TOKEN_EXPIRES_AT + 3600)
        # A delayed retry with an older token doesn't replace the newer one.
        self.sync()

        integration.refresh_from_db()
        assert integration.metadata["forge"] == self.forge_metadata(SYSTEM_TOKEN_EXPIRES_AT + 3600)
        assert not responses.calls

    def test_ignores_sync_queued_before_uninstall(self) -> None:
        integration = self.create_provider_integration(
            provider="bitbucket",
            external_id=WORKSPACE_UUID,
            status=ObjectStatus.DISABLED,
            metadata={"domain_name": "bitbucket.org/acme"},
        )
        cache.set(
            uninstalled_cache_key("bitbucket", INSTALLATION_ID),
            SYSTEM_TOKEN_EXPIRES_AT - FORGE_SYSTEM_TOKEN_MIN_TTL,
            60,
        )

        self.sync()

        integration.refresh_from_db()
        assert integration.status == ObjectStatus.DISABLED
        assert "forge" not in integration.metadata
