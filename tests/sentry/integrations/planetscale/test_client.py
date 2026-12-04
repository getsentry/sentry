from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
import requests
import responses
from django.test import override_settings
from django.utils import timezone
from responses import matchers

from sentry.constants import ObjectStatus
from sentry.exceptions import RestrictedIPAddress
from sentry.integrations.models.integration import Integration
from sentry.integrations.planetscale.client import (
    PLANETSCALE_AUTHORIZATION_ERROR,
    PLANETSCALE_MULTIPLE_ORGANIZATIONS_ERROR,
    PLANETSCALE_ORGANIZATIONS_URL,
    PLANETSCALE_PERMISSIONS_ERROR,
    PLANETSCALE_RESPONSE_ERROR,
    PLANETSCALE_SCOPES,
    PLANETSCALE_TOKEN_URL,
    PLANETSCALE_UNREACHABLE_ERROR,
    PlanetScaleRefreshTokenError,
    exchange_authorization_code,
    refresh_access_token,
    validate_planetscale_access_token,
)
from sentry.integrations.services.integration import integration_service
from sentry.shared_integrations.exceptions import IntegrationConfigurationError
from sentry.silo.base import SiloMode
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.silo import all_silo_test, assume_test_silo_mode
from sentry.utils import json
from sentry.utils.locking import UnableToAcquireLock

TOKEN_RESPONSE = {
    "access_token": "planetscale-access-token",
    "refresh_token": "planetscale-refresh-token",
    "expires_in": 3600,
    "token_type": "Bearer",
    "scope": " ".join(PLANETSCALE_SCOPES),
}
ORGANIZATION = {"id": "org-id", "name": "example"}
ORGANIZATION_RESPONSE = {"data": [ORGANIZATION]}


class TestPlanetScaleOAuthTokens:
    @pytest.fixture(autouse=True)
    def planetscale_settings(self) -> Iterator[None]:
        with override_settings(
            PLANETSCALE_FOR_SEER_CLIENT_ID="sentry-app-id",
            PLANETSCALE_FOR_SEER_CLIENT_SECRET="sentry-app-secret",
        ):
            yield

    @responses.activate
    @freeze_time("2025-01-01T00:00:00Z")
    def test_exchanges_code_with_client_secret_and_pkce(self) -> None:
        responses.add(
            responses.POST,
            PLANETSCALE_TOKEN_URL,
            json=TOKEN_RESPONSE,
            match=[
                matchers.urlencoded_params_matcher(
                    {
                        "grant_type": "authorization_code",
                        "code": "authorization-code",
                        "redirect_uri": "https://example.com/extensions/planetscale/setup/",
                        "code_verifier": "pkce-verifier",
                        "client_id": "sentry-app-id",
                        "client_secret": "sentry-app-secret",
                    }
                ),
            ],
        )

        token = exchange_authorization_code(
            "authorization-code",
            "https://example.com/extensions/planetscale/setup/",
            "pkce-verifier",
        )

        assert token.expires_at == datetime(2025, 1, 1, 1, tzinfo=UTC)
        assert token.as_metadata() == {
            "access_token": "planetscale-access-token",
            "refresh_token": "planetscale-refresh-token",
            "expires_at": "2025-01-01T01:00:00+00:00",
        }
        assert "planetscale-access-token" not in repr(token)
        assert "planetscale-refresh-token" not in repr(token)
        assert "planetscale-access-token" not in token.json()
        assert "planetscale-refresh-token" not in token.json()
        assert responses.calls[0].request.headers["Content-Type"] == (
            "application/x-www-form-urlencoded"
        )

    @responses.activate
    def test_refreshes_using_the_rotating_organization_grant(self) -> None:
        responses.add(
            responses.POST,
            PLANETSCALE_TOKEN_URL,
            json=TOKEN_RESPONSE,
            match=[
                matchers.urlencoded_params_matcher(
                    {
                        "grant_type": "refresh_token",
                        "refresh_token": "previous-refresh-token",
                        "client_id": "sentry-app-id",
                        "client_secret": "sentry-app-secret",
                    }
                )
            ],
        )
        assert refresh_access_token("previous-refresh-token").as_metadata()["refresh_token"] == (
            "planetscale-refresh-token"
        )

    @responses.activate
    def test_revoked_refresh_grant(self) -> None:
        responses.add(
            responses.POST,
            PLANETSCALE_TOKEN_URL,
            status=400,
            json={"error": "invalid_grant", "error_description": "Do not expose provider details"},
        )
        with pytest.raises(PlanetScaleRefreshTokenError) as excinfo:
            refresh_access_token("revoked-token")
        assert str(excinfo.value) == PLANETSCALE_AUTHORIZATION_ERROR

    @responses.activate
    @pytest.mark.parametrize(
        "body",
        [
            {},
            [],
            {**TOKEN_RESPONSE, "access_token": ""},
            {**TOKEN_RESPONSE, "access_token": 1},
            {**TOKEN_RESPONSE, "refresh_token": None},
            {**TOKEN_RESPONSE, "refresh_token": ""},
            {**TOKEN_RESPONSE, "expires_in": True},
            {**TOKEN_RESPONSE, "expires_in": "3600"},
            {**TOKEN_RESPONSE, "expires_in": 0},
            {**TOKEN_RESPONSE, "expires_in": -1},
            {**TOKEN_RESPONSE, "expires_in": 32 * 24 * 60 * 60},
            {**TOKEN_RESPONSE, "token_type": "unexpected"},
        ],
    )
    def test_rejects_malformed_token_responses(self, body: Any) -> None:
        responses.add(responses.POST, PLANETSCALE_TOKEN_URL, json=body)
        with pytest.raises(IntegrationConfigurationError, match=PLANETSCALE_RESPONSE_ERROR):
            refresh_access_token("refresh-token")

    @responses.activate
    @pytest.mark.parametrize(
        "scope",
        [
            None,
            [],
            "read_databases",
            " ".join(PLANETSCALE_SCOPES) + " write_databases",
            " ".join(PLANETSCALE_SCOPES) + " organization:manage_passwords",
            " ".join(PLANETSCALE_SCOPES) + " read_members",
        ],
    )
    def test_rejects_incorrect_scopes(self, scope: Any) -> None:
        responses.add(
            responses.POST, PLANETSCALE_TOKEN_URL, json={**TOKEN_RESPONSE, "scope": scope}
        )
        with pytest.raises(IntegrationConfigurationError) as excinfo:
            refresh_access_token("refresh-token")
        assert str(excinfo.value) == PLANETSCALE_PERMISSIONS_ERROR

    @responses.activate
    def test_accepts_level_prefixed_scopes_and_observed_lifetime(self) -> None:
        responses.add(
            responses.POST,
            PLANETSCALE_TOKEN_URL,
            json={
                **TOKEN_RESPONSE,
                "expires_in": 2629746,
                "scope": " ".join(f"organization:{scope}" for scope in PLANETSCALE_SCOPES),
            },
        )
        assert refresh_access_token("refresh-token").access_token.get_secret_value() == (
            "planetscale-access-token"
        )

    @responses.activate
    @pytest.mark.parametrize("status", [400, 401, 403])
    def test_authorization_errors_do_not_expose_provider_responses(self, status: int) -> None:
        responses.add(
            responses.POST,
            PLANETSCALE_TOKEN_URL,
            status=status,
            body="Do not expose provider details",
        )
        with pytest.raises(IntegrationConfigurationError) as excinfo:
            exchange_authorization_code("code", "https://example.com/callback", "verifier")
        assert str(excinfo.value) == PLANETSCALE_AUTHORIZATION_ERROR

    @responses.activate
    @pytest.mark.parametrize("status", [302, 429, 503])
    def test_provider_errors(self, status: int) -> None:
        responses.add(
            responses.POST,
            PLANETSCALE_TOKEN_URL,
            status=status,
            body="not json",
            headers={"Location": "https://example.com"},
        )
        with pytest.raises(IntegrationConfigurationError, match=PLANETSCALE_RESPONSE_ERROR):
            refresh_access_token("refresh-token")
        assert len(responses.calls) == 1

    @responses.activate
    @pytest.mark.parametrize(
        "error", [requests.ConnectionError("boom"), RestrictedIPAddress("blocked")]
    )
    def test_network_errors(self, error: Exception) -> None:
        responses.add(responses.POST, PLANETSCALE_TOKEN_URL, body=error)
        with pytest.raises(IntegrationConfigurationError, match=PLANETSCALE_UNREACHABLE_ERROR):
            refresh_access_token("refresh-token")

    @responses.activate
    @override_settings(PLANETSCALE_FOR_SEER_CLIENT_SECRET="")
    def test_requires_sentry_app_configuration(self) -> None:
        with pytest.raises(IntegrationConfigurationError, match="not configured in Sentry"):
            refresh_access_token("refresh-token")
        assert len(responses.calls) == 0


class TestValidatePlanetScaleAccessToken:
    @responses.activate
    def test_identifies_the_authorized_organization(self) -> None:
        responses.add(responses.GET, PLANETSCALE_ORGANIZATIONS_URL, json=ORGANIZATION_RESPONSE)
        assert validate_planetscale_access_token("token") == ORGANIZATION
        assert responses.calls[0].request.headers["Authorization"] == "Bearer token"

    @responses.activate
    @pytest.mark.parametrize(
        "body",
        [
            [],
            {},
            {"data": []},
            {"data": [None]},
            {"data": [{}]},
            {"data": [{"id": "org-id"}]},
            {"data": [{"id": "", "name": "example"}]},
        ],
    )
    def test_rejects_missing_organization(self, body: Any) -> None:
        responses.add(responses.GET, PLANETSCALE_ORGANIZATIONS_URL, json=body)
        with pytest.raises(IntegrationConfigurationError, match=PLANETSCALE_RESPONSE_ERROR):
            validate_planetscale_access_token("token")

    @responses.activate
    def test_rejects_grant_spanning_organizations(self) -> None:
        responses.add(
            responses.GET, PLANETSCALE_ORGANIZATIONS_URL, json={"data": [ORGANIZATION] * 2}
        )
        with pytest.raises(IntegrationConfigurationError) as excinfo:
            validate_planetscale_access_token("token")
        assert str(excinfo.value) == PLANETSCALE_MULTIPLE_ORGANIZATIONS_ERROR

    @responses.activate
    @pytest.mark.parametrize(
        ("status", "message"),
        [
            (401, PLANETSCALE_AUTHORIZATION_ERROR),
            (403, PLANETSCALE_PERMISSIONS_ERROR),
            (503, PLANETSCALE_RESPONSE_ERROR),
        ],
    )
    def test_provider_errors(self, status: int, message: str) -> None:
        responses.add(responses.GET, PLANETSCALE_ORGANIZATIONS_URL, status=status)
        with pytest.raises(IntegrationConfigurationError) as excinfo:
            validate_planetscale_access_token("token")
        assert str(excinfo.value) == message

    @responses.activate
    def test_malformed_response(self) -> None:
        responses.add(responses.GET, PLANETSCALE_ORGANIZATIONS_URL, body="not json")
        with pytest.raises(IntegrationConfigurationError, match=PLANETSCALE_RESPONSE_ERROR):
            validate_planetscale_access_token("token")

    @responses.activate
    def test_network_error(self) -> None:
        responses.add(responses.GET, PLANETSCALE_ORGANIZATIONS_URL, body=requests.ConnectionError())
        with pytest.raises(IntegrationConfigurationError, match=PLANETSCALE_UNREACHABLE_ERROR):
            validate_planetscale_access_token("token")


@all_silo_test
@override_settings(
    PLANETSCALE_FOR_SEER_CLIENT_ID="sentry-app-id",
    PLANETSCALE_FOR_SEER_CLIENT_SECRET="sentry-app-secret",
)
@freeze_time("2025-01-01T00:00:00Z")
class PlanetScaleTokenRefreshTest(TestCase):
    def create_planetscale(self, **metadata: Any) -> Integration:
        return self.create_integration(
            organization=self.organization,
            provider="planetscale",
            external_id="org-id",
            metadata={
                "organization_name": "org-id",
                "access_token": "previous-token",
                "refresh_token": "previous-refresh-token",
                "expires_at": "2025-01-01T01:00:00+00:00",
                **metadata,
            },
        )

    def get_token(self, integration: Integration, *, force_refresh: bool = False) -> Any:
        return integration_service.get_access_token(
            integration_id=integration.id,
            organization_id=self.organization.id,
            force_refresh=force_refresh,
        )

    def age_credentials(self, integration: Integration) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            Integration.objects.filter(id=integration.id).update(
                date_updated=timezone.now() - timedelta(minutes=1)
            )

    @responses.activate
    def test_reuses_valid_token(self) -> None:
        token = self.get_token(self.create_planetscale())
        assert token is not None
        assert token.token == "previous-token"
        assert token.expires_at == datetime(2025, 1, 1, 1, tzinfo=UTC)
        assert len(responses.calls) == 0

    @responses.activate
    def test_rotates_both_tokens_before_expiry(self) -> None:
        integration = self.create_planetscale(expires_at="2025-01-01T00:04:00+00:00")
        responses.add(responses.POST, PLANETSCALE_TOKEN_URL, json=TOKEN_RESPONSE, status=200)

        token = self.get_token(integration)

        assert token is not None
        assert token.token == "planetscale-access-token"
        assert "planetscale-access-token" not in repr(token)
        assert self.get_token(integration) == token
        assert len(responses.calls) == 1
        with assume_test_silo_mode(SiloMode.CONTROL):
            integration.refresh_from_db()
        assert integration.metadata == {"organization_name": "org-id", **TOKEN_RESPONSE_METADATA}

    @responses.activate
    def test_forced_refreshes_reuse_a_concurrent_replacement(self) -> None:
        integration = self.create_planetscale()
        self.age_credentials(integration)
        responses.add(responses.POST, PLANETSCALE_TOKEN_URL, json=TOKEN_RESPONSE)

        first = self.get_token(integration, force_refresh=True)
        second = self.get_token(integration, force_refresh=True)

        assert first is not None
        assert first.token == "planetscale-access-token"
        assert first == second
        assert len(responses.calls) == 1

    @responses.activate
    def test_next_refresh_uses_rotated_refresh_token(self) -> None:
        integration = self.create_planetscale(expires_at=None)
        responses.add(responses.POST, PLANETSCALE_TOKEN_URL, json=TOKEN_RESPONSE)
        assert self.get_token(integration) is not None
        self.age_credentials(integration)
        responses.add(
            responses.POST,
            PLANETSCALE_TOKEN_URL,
            json={**TOKEN_RESPONSE, "access_token": "next-token", "refresh_token": "next-refresh"},
            match=[
                matchers.urlencoded_params_matcher(
                    {
                        "grant_type": "refresh_token",
                        "refresh_token": "planetscale-refresh-token",
                        "client_id": "sentry-app-id",
                        "client_secret": "sentry-app-secret",
                    }
                )
            ],
        )
        token = self.get_token(integration, force_refresh=True)
        assert token is not None
        assert token.token == "next-token"
        with assume_test_silo_mode(SiloMode.CONTROL):
            integration.refresh_from_db()
        assert integration.metadata["refresh_token"] == "next-refresh"

    @responses.activate
    def test_revoked_grant_disables_integration(self) -> None:
        integration = self.create_planetscale(expires_at=None)
        responses.add(
            responses.POST, PLANETSCALE_TOKEN_URL, status=400, json={"error": "invalid_grant"}
        )
        assert self.get_token(integration) is None
        with assume_test_silo_mode(SiloMode.CONTROL):
            integration.refresh_from_db()
        assert integration.status == ObjectStatus.DISABLED
        assert self.get_token(integration) is None
        assert len(responses.calls) == 1

    @responses.activate
    def test_transient_failure_preserves_grant(self) -> None:
        integration = self.create_planetscale(expires_at=None)
        responses.add(responses.POST, PLANETSCALE_TOKEN_URL, status=503)
        assert self.get_token(integration) is None
        with assume_test_silo_mode(SiloMode.CONTROL):
            integration.refresh_from_db()
        assert integration.status == ObjectStatus.ACTIVE
        assert integration.metadata["refresh_token"] == "previous-refresh-token"

    @responses.activate
    def test_other_organization_cannot_refresh_grant(self) -> None:
        integration = self.create_planetscale()
        assert (
            integration_service.get_access_token(
                integration_id=integration.id,
                organization_id=self.create_organization().id,
                force_refresh=True,
            )
            is None
        )
        assert len(responses.calls) == 0

    @responses.activate
    @patch("sentry.utils.locking.lock.Lock.blocking_acquire", side_effect=UnableToAcquireLock)
    def test_lock_timeout_reuses_valid_token(self, mock_acquire: MagicMock) -> None:
        assert self.get_token(self.create_planetscale()).token == "previous-token"
        assert len(responses.calls) == 0

    @responses.activate
    @patch("sentry.utils.locking.lock.Lock.blocking_acquire", side_effect=UnableToAcquireLock)
    def test_lock_timeout_does_not_reuse_rejected_token(self, mock_acquire: MagicMock) -> None:
        integration = self.create_planetscale()
        self.age_credentials(integration)
        assert self.get_token(integration, force_refresh=True) is None
        assert len(responses.calls) == 0

    @responses.activate
    def test_refresh_does_not_overwrite_concurrent_reauthorization(self) -> None:
        integration = self.create_planetscale(expires_at=None)

        def reauthorize(request: Any) -> tuple[int, dict[str, str], str]:
            with assume_test_silo_mode(SiloMode.CONTROL):
                Integration.objects.filter(id=integration.id).update(
                    metadata={"refresh_token": "reauthorized-refresh"},
                    date_updated=timezone.now() + timedelta(seconds=1),
                )
            return 200, {"Content-Type": "application/json"}, json.dumps(TOKEN_RESPONSE)

        responses.add_callback(responses.POST, PLANETSCALE_TOKEN_URL, callback=reauthorize)
        assert self.get_token(integration) is None
        with assume_test_silo_mode(SiloMode.CONTROL):
            integration.refresh_from_db()
        assert integration.metadata == {"refresh_token": "reauthorized-refresh"}

    @responses.activate
    def test_revoked_old_grant_does_not_disable_reauthorization(self) -> None:
        integration = self.create_planetscale(expires_at=None)

        def reauthorize(request: Any) -> tuple[int, dict[str, str], str]:
            with assume_test_silo_mode(SiloMode.CONTROL):
                Integration.objects.filter(id=integration.id).update(
                    metadata={"refresh_token": "reauthorized-refresh"},
                    date_updated=timezone.now() + timedelta(seconds=1),
                )
            return 400, {"Content-Type": "application/json"}, '{"error":"invalid_grant"}'

        responses.add_callback(responses.POST, PLANETSCALE_TOKEN_URL, callback=reauthorize)
        assert self.get_token(integration) is None
        with assume_test_silo_mode(SiloMode.CONTROL):
            integration.refresh_from_db()
        assert integration.status == ObjectStatus.ACTIVE
        assert integration.metadata == {"refresh_token": "reauthorized-refresh"}


TOKEN_RESPONSE_METADATA = {
    "access_token": "planetscale-access-token",
    "refresh_token": "planetscale-refresh-token",
    "expires_at": "2025-01-01T01:00:00+00:00",
}
