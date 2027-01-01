from datetime import timedelta
from typing import Any, ClassVar

import responses
from cryptography.fernet import Fernet
from django.test import override_settings
from django.utils import timezone

from sentry.constants import ObjectStatus
from sentry.seer.agent.monitoring_providers import get_monitoring_provider_connections
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers import with_feature
from tests.sentry.integrations.seer_context.test_base import (
    LINEAR_SPEC,
    PLANETSCALE_SPEC,
    SUPABASE_SPEC,
    VERCEL_SEER_SPEC,
    ProviderSpec,
)

TEST_FERNET_KEY = Fernet.generate_key().decode("utf-8")


def decrypt_authorization(connection: Any) -> str:
    encrypted = connection["encrypted_auth_headers"]["Authorization"]
    return Fernet(TEST_FERNET_KEY.encode()).decrypt(encrypted.encode()).decode()


class MonitoringConnectionCases(TestCase):
    """Run for each provider by a subclass that sets `spec`, `@override_settings` with
    `spec.settings` and `SEER_GHE_ENCRYPT_KEY`, and enables the provider's feature."""

    __test__ = False
    spec: ClassVar[ProviderSpec]

    def create_grant(
        self,
        *,
        status: int = ObjectStatus.ACTIVE,
        org_integration_status: int = ObjectStatus.ACTIVE,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        self.create_integration(
            organization=self.organization,
            provider=self.spec.key,
            external_id=self.spec.external_id,
            metadata=metadata
            if metadata is not None
            else {
                "access_token": f"{self.spec.key}-token",
                "refresh_token": f"{self.spec.key}-refresh-token",
                "expires_at": (timezone.now() + timedelta(hours=1)).isoformat(),
            },
            status=status,
            oi_params={"status": org_integration_status},
        )

    def connections(self, organization: Any = None) -> list[Any]:
        return get_monitoring_provider_connections(organization or self.organization, None)

    def test_shared_read_only_connection(self) -> None:
        self.create_grant()

        result = self.connections()

        assert len(result) == 1
        connection = result[0]
        assert connection["type"] == "header_auth"
        assert connection["provider_key"] == self.spec.key
        assert connection["url"] == self.spec.app.api_url
        assert connection["identity_id"] is None
        assert connection["integration_id"] is not None
        assert connection["auth_method"] == "oauth"
        assert connection["refreshable"] is True
        assert decrypt_authorization(connection) == f"Bearer {self.spec.key}-token"
        assert f"{self.spec.key}-refresh-token" not in str(result)
        [user_connection] = get_monitoring_provider_connections(self.organization, self.user.id)
        assert user_connection["integration_id"] == connection["integration_id"]
        assert user_connection["identity_id"] is None
        assert decrypt_authorization(user_connection) == f"Bearer {self.spec.key}-token"

    def test_disabled_integration_is_not_connected(self) -> None:
        self.create_grant(status=ObjectStatus.DISABLED)
        assert self.connections() == []

    def test_uninstalled_integration_is_not_connected(self) -> None:
        self.create_grant(org_integration_status=ObjectStatus.PENDING_DELETION)
        assert self.connections() == []

    def test_does_not_share_credentials_with_unconnected_organization(self) -> None:
        self.create_grant()
        assert self.connections(self.create_organization()) == []

    def test_missing_credentials_are_skipped(self) -> None:
        self.create_grant(metadata={})
        assert self.connections() == []

    @responses.activate
    def test_refreshes_without_a_user_identity(self) -> None:
        self.create_grant(metadata={"refresh_token": f"{self.spec.key}-refresh-token"})
        responses.add(
            responses.POST,
            self.spec.app.token_url,
            status=self.spec.token_status,
            json=self.spec.token_response(
                access_token="renewed-token", refresh_token="renewed-refresh-token"
            ),
        )

        result = self.connections()

        assert len(result) == 1
        assert result[0]["identity_id"] is None
        assert decrypt_authorization(result[0]) == "Bearer renewed-token"
        assert "renewed-refresh-token" not in str(result)

    @responses.activate
    def test_refresh_failure_does_not_fail_seer_run(self) -> None:
        self.create_grant(metadata={"refresh_token": f"{self.spec.key}-refresh-token"})
        responses.add(responses.POST, self.spec.app.token_url, status=503)
        assert self.connections() == []
        assert len(responses.calls) == 1

    @override_settings(SEER_GHE_ENCRYPT_KEY=None)
    def test_encryption_failure_does_not_expose_credentials(self) -> None:
        self.create_grant()
        assert self.connections() == []

    def test_requires_provider_feature(self) -> None:
        self.create_grant()
        with self.feature({f"organizations:integrations-{self.spec.key}": False}):
            assert self.connections() == []

    @with_feature({"organizations:seer-infra-telemetry": False})
    def test_requires_infra_telemetry_feature(self) -> None:
        self.create_grant()
        assert self.connections() == []


@override_settings(SEER_GHE_ENCRYPT_KEY=TEST_FERNET_KEY, **SUPABASE_SPEC.settings)
@with_feature(["organizations:seer-infra-telemetry", "organizations:integrations-supabase"])
class SupabaseMonitoringConnectionTest(MonitoringConnectionCases):
    __test__ = True
    spec = SUPABASE_SPEC

    def test_does_not_limit_organizations(self) -> None:
        self.create_grant()
        [connection] = self.connections()
        assert connection["provider_organizations"] is None


@override_settings(SEER_GHE_ENCRYPT_KEY=TEST_FERNET_KEY, **LINEAR_SPEC.settings)
@with_feature(["organizations:seer-infra-telemetry", "organizations:integrations-linear"])
class LinearMonitoringConnectionTest(MonitoringConnectionCases):
    __test__ = True
    spec = LINEAR_SPEC


@override_settings(SEER_GHE_ENCRYPT_KEY=TEST_FERNET_KEY, **PLANETSCALE_SPEC.settings)
@with_feature(["organizations:seer-infra-telemetry", "organizations:integrations-planetscale"])
class PlanetScaleMonitoringConnectionTest(MonitoringConnectionCases):
    __test__ = True
    spec = PLANETSCALE_SPEC

    def token_metadata(self) -> dict[str, str]:
        return {
            "access_token": f"{self.spec.key}-token",
            "refresh_token": f"{self.spec.key}-refresh-token",
            "expires_at": (timezone.now() + timedelta(hours=1)).isoformat(),
        }

    def test_limits_seer_to_the_granted_organizations(self) -> None:
        self.create_grant(
            metadata={"organization_names": ["Example", "Other"], **self.token_metadata()}
        )
        [connection] = self.connections()
        assert connection["provider_organizations"] == ["Example", "Other"]

    def test_limits_seer_to_the_organization_of_a_single_organization_grant(self) -> None:
        # Installed before a grant could cover several organizations.
        self.create_grant(metadata={"organization_name": "Example", **self.token_metadata()})
        [connection] = self.connections()
        assert connection["provider_organizations"] == ["Example"]


@override_settings(SEER_GHE_ENCRYPT_KEY=TEST_FERNET_KEY, **VERCEL_SEER_SPEC.settings)
@with_feature(["organizations:seer-infra-telemetry", "organizations:integrations-vercelseer"])
class VercelSeerMonitoringConnectionTest(MonitoringConnectionCases):
    __test__ = True
    spec = VERCEL_SEER_SPEC

    def token_metadata(self) -> dict[str, str]:
        return {
            "access_token": f"{self.spec.key}-token",
            "refresh_token": f"{self.spec.key}-refresh-token",
            "expires_at": (timezone.now() + timedelta(hours=1)).isoformat(),
        }

    def test_limits_seer_to_the_authorized_team(self) -> None:
        self.create_grant(metadata={"team_id": "team_example", **self.token_metadata()})
        [connection] = self.connections()
        assert connection["provider_organizations"] == ["team_example"]

    def test_unknown_team_is_not_unlimited(self) -> None:
        # None would mean no limit; Seer refuses an empty list.
        self.create_grant(metadata=self.token_metadata())
        [connection] = self.connections()
        assert connection["provider_organizations"] == []

    def test_ignores_the_vercel_integration(self) -> None:
        self.create_integration(
            organization=self.organization,
            provider="vercel",
            external_id="team_example",
            metadata={"access_token": "vercel-integration-token"},
        )
        assert self.connections() == []
