from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any, ClassVar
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
from sentry.integrations.seer_context.oauth import RefreshTokenError
from sentry.integrations.services.integration import integration_service
from sentry.shared_integrations.exceptions import IntegrationConfigurationError
from sentry.silo.base import SiloMode
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.silo import all_silo_test, assume_test_silo_mode
from sentry.utils import json
from sentry.utils.locking import UnableToAcquireLock
from tests.sentry.integrations.seer_context.test_base import (
    LINEAR_SPEC,
    PLANETSCALE_SPEC,
    SPECS,
    SUPABASE_SPEC,
    VERCEL_SEER_SPEC,
    ProviderSpec,
)

MALFORMED_TOKEN_FIELDS: list[dict[str, Any]] = [
    {"access_token": ""},
    {"access_token": 1},
    {"refresh_token": None},
    {"refresh_token": ""},
    {"expires_in": True},
    {"expires_in": "3600"},
    {"expires_in": 0},
    {"expires_in": -1},
    {"expires_in": 10**20},
    {"token_type": "unexpected"},
]


@pytest.fixture(params=SPECS, ids=str)
def spec(request: pytest.FixtureRequest) -> Iterator[ProviderSpec]:
    with override_settings(**request.param.settings):
        yield request.param


class TestTokenRequests:
    @responses.activate
    @freeze_time("2025-01-01T00:00:00Z")
    def test_exchanges_code_with_pkce(self, spec: ProviderSpec) -> None:
        redirect_uri = f"https://example.com{spec.redirect_path}"
        responses.add(
            responses.POST,
            spec.app.token_url,
            status=spec.token_status,
            json=spec.token_response(),
            match=[
                matchers.urlencoded_params_matcher(
                    {
                        "grant_type": "authorization_code",
                        "code": "authorization-code",
                        "redirect_uri": redirect_uri,
                        "code_verifier": "pkce-verifier",
                        **spec.token_client_params,
                    }
                ),
                matchers.header_matcher(spec.token_client_headers),
            ],
        )

        token = spec.app.exchange_authorization_code(
            "authorization-code", redirect_uri, "pkce-verifier"
        )

        assert token.expires_at == datetime(2025, 1, 1, 1, tzinfo=UTC)
        assert token.as_metadata() == {
            "access_token": f"{spec.key}-access-token",
            "refresh_token": f"{spec.key}-refresh-token",
            "expires_at": "2025-01-01T01:00:00+00:00",
        }
        for secret in (f"{spec.key}-access-token", f"{spec.key}-refresh-token"):
            assert secret not in repr(token)
            assert secret not in token.json()
        assert responses.calls[0].request.headers["Content-Type"] == (
            "application/x-www-form-urlencoded"
        )

    @responses.activate
    def test_refreshes_using_the_rotating_grant(self, spec: ProviderSpec) -> None:
        responses.add(
            responses.POST,
            spec.app.token_url,
            json=spec.token_response(),
            match=[
                matchers.urlencoded_params_matcher(
                    {
                        "grant_type": "refresh_token",
                        "refresh_token": "previous-refresh-token",
                        **spec.token_client_params,
                    }
                )
            ],
        )
        refreshed = spec.app.refresh_access_token("previous-refresh-token")
        assert refreshed.as_metadata()["refresh_token"] == f"{spec.key}-refresh-token"

    @responses.activate
    def test_refresh_response_without_scope_keeps_the_grant(self, spec: ProviderSpec) -> None:
        # PlanetScale's refresh responses have no scope.
        body = spec.token_response()
        body.pop("scope", None)
        responses.add(responses.POST, spec.app.token_url, json=body)
        refreshed = spec.app.refresh_access_token("previous-refresh-token")
        assert refreshed.as_metadata()["access_token"] == f"{spec.key}-access-token"

    @responses.activate
    @pytest.mark.parametrize("scope", [None, ""])
    def test_rejects_refresh_response_with_null_or_empty_scope(
        self, spec: ProviderSpec, scope: str | None
    ) -> None:
        # Only a missing scope means "unchanged". A present but null or empty one is checked.
        responses.add(responses.POST, spec.app.token_url, json=spec.token_response(scope=scope))
        with pytest.raises(IntegrationConfigurationError) as excinfo:
            spec.app.refresh_access_token("previous-refresh-token")
        assert str(excinfo.value) == spec.app.permissions_error

    @responses.activate
    def test_revoked_refresh_grant(self, spec: ProviderSpec) -> None:
        responses.add(
            responses.POST,
            spec.app.token_url,
            status=400,
            json={"error": "invalid_grant", "error_description": "Do not expose provider details"},
        )
        with pytest.raises(RefreshTokenError) as excinfo:
            spec.app.refresh_access_token("revoked-token")
        assert str(excinfo.value) == spec.app.authorization_error

    @responses.activate
    @pytest.mark.parametrize("fields", [None, *MALFORMED_TOKEN_FIELDS])
    def test_rejects_malformed_token_responses(
        self, spec: ProviderSpec, fields: dict[str, Any] | None
    ) -> None:
        body = {} if fields is None else spec.token_response(**fields)
        responses.add(responses.POST, spec.app.token_url, json=body)
        with pytest.raises(IntegrationConfigurationError) as excinfo:
            spec.app.refresh_access_token("refresh-token")
        assert str(excinfo.value) == spec.app.response_error

    @responses.activate
    def test_rejects_non_object_token_response(self, spec: ProviderSpec) -> None:
        responses.add(responses.POST, spec.app.token_url, json=[])
        with pytest.raises(IntegrationConfigurationError) as excinfo:
            spec.app.refresh_access_token("refresh-token")
        assert str(excinfo.value) == spec.app.response_error

    @responses.activate
    @pytest.mark.parametrize("status", [400, 401, 403])
    def test_authorization_errors_do_not_expose_provider_responses(
        self, spec: ProviderSpec, status: int
    ) -> None:
        responses.add(
            responses.POST, spec.app.token_url, status=status, body="Do not expose provider details"
        )
        with pytest.raises(IntegrationConfigurationError) as excinfo:
            spec.app.exchange_authorization_code("code", "https://example.com/callback", "verifier")
        assert str(excinfo.value) == spec.app.authorization_error

    @responses.activate
    @pytest.mark.parametrize("status", [302, 429, 503])
    def test_provider_errors(self, spec: ProviderSpec, status: int) -> None:
        responses.add(
            responses.POST,
            spec.app.token_url,
            status=status,
            body="not json",
            headers={"Location": "https://example.com"},
        )
        with pytest.raises(IntegrationConfigurationError) as excinfo:
            spec.app.refresh_access_token("refresh-token")
        assert str(excinfo.value) == spec.app.response_error
        assert len(responses.calls) == 1

    @responses.activate
    @pytest.mark.parametrize(
        "error", [requests.ConnectionError("boom"), RestrictedIPAddress("blocked")]
    )
    def test_network_errors(self, spec: ProviderSpec, error: Exception) -> None:
        responses.add(responses.POST, spec.app.token_url, body=error)
        with pytest.raises(IntegrationConfigurationError) as excinfo:
            spec.app.refresh_access_token("refresh-token")
        assert str(excinfo.value) == spec.app.unreachable_error

    @responses.activate
    def test_requires_sentry_app_configuration(self, spec: ProviderSpec) -> None:
        with override_settings(**{spec.app.client_secret_setting: ""}):
            with pytest.raises(IntegrationConfigurationError, match="not configured in Sentry"):
                spec.app.refresh_access_token("refresh-token")
        assert len(responses.calls) == 0


class TestFetchOrganizations:
    @responses.activate
    def test_identifies_the_authorized_organization(self, spec: ProviderSpec) -> None:
        responses.add(
            spec.organizations_method, spec.app.organizations_url, json=spec.organizations_body()
        )
        spec.mock_grant_check()
        assert spec.app.fetch_organizations("token") == [
            {"external_id": spec.external_id, "name": "Example"}
        ]
        assert all(
            call.request.headers["Authorization"] == "Bearer token" for call in responses.calls
        )

    @responses.activate
    def test_rejects_an_empty_list_of_organizations(self, spec: ProviderSpec) -> None:
        body = spec.wrap_organizations([])
        responses.add(spec.organizations_method, spec.app.organizations_url, json=body)
        with pytest.raises(IntegrationConfigurationError) as excinfo:
            spec.app.fetch_organizations("token")
        assert str(excinfo.value) == spec.app.no_organizations_error

    @responses.activate
    @pytest.mark.parametrize(
        "organizations",
        [
            lambda spec: [None],
            lambda spec: [{}],
            lambda spec: [{"name": "Example"}],
            lambda spec: [{spec.organization_id_field: spec.external_id}],
            lambda spec: [spec.organization(external_id="")],
        ],
        ids=["null", "blank", "no-id", "no-name", "empty-id"],
    )
    def test_rejects_missing_organization(
        self, spec: ProviderSpec, organizations: Callable[[ProviderSpec], list[Any]]
    ) -> None:
        body = spec.wrap_organizations(organizations(spec))
        responses.add(spec.organizations_method, spec.app.organizations_url, json=body)
        with pytest.raises(IntegrationConfigurationError) as excinfo:
            spec.app.fetch_organizations("token")
        assert str(excinfo.value) == spec.app.response_error

    @responses.activate
    @pytest.mark.parametrize("body", [{}, [], "not a list"])
    def test_rejects_malformed_organizations_response(self, spec: ProviderSpec, body: Any) -> None:
        responses.add(spec.organizations_method, spec.app.organizations_url, json=body)
        with pytest.raises(IntegrationConfigurationError) as excinfo:
            spec.app.fetch_organizations("token")
        assert str(excinfo.value) == spec.app.response_error

    @responses.activate
    @pytest.mark.parametrize(
        ("status", "message"),
        [
            (401, "authorization_error"),
            (403, "permissions_error"),
            (503, "response_error"),
        ],
    )
    def test_provider_errors(self, spec: ProviderSpec, status: int, message: str) -> None:
        responses.add(spec.organizations_method, spec.app.organizations_url, status=status)
        with pytest.raises(IntegrationConfigurationError) as excinfo:
            spec.app.fetch_organizations("token")
        assert str(excinfo.value) == getattr(spec.app, message)

    @responses.activate
    def test_malformed_response(self, spec: ProviderSpec) -> None:
        responses.add(spec.organizations_method, spec.app.organizations_url, body="not json")
        with pytest.raises(IntegrationConfigurationError) as excinfo:
            spec.app.fetch_organizations("token")
        assert str(excinfo.value) == spec.app.response_error

    @responses.activate
    def test_network_error(self, spec: ProviderSpec) -> None:
        responses.add(
            spec.organizations_method, spec.app.organizations_url, body=requests.ConnectionError()
        )
        with pytest.raises(IntegrationConfigurationError) as excinfo:
            spec.app.fetch_organizations("token")
        assert str(excinfo.value) == spec.app.unreachable_error


class TokenRefreshCases(TestCase):
    """Run for each provider by a subclass that sets `spec` and `@override_settings(**spec.settings)`."""

    __test__ = False
    spec: ClassVar[ProviderSpec]

    def create_grant(self, **metadata: Any) -> Integration:
        return self.create_integration(
            organization=self.organization,
            provider=self.spec.key,
            external_id=self.spec.external_id,
            metadata={
                **self.spec.organization_metadata,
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

    def mock_token(self, **kwargs: Any) -> None:
        responses.add(
            responses.POST,
            self.spec.app.token_url,
            status=self.spec.token_status,
            json=self.spec.token_response(),
            **kwargs,
        )

    @responses.activate
    def test_reuses_valid_token(self) -> None:
        token = self.get_token(self.create_grant())
        assert token is not None
        assert token.token == "previous-token"
        assert token.expires_at == datetime(2025, 1, 1, 1, tzinfo=UTC)
        assert len(responses.calls) == 0

    @responses.activate
    def test_rotates_both_tokens_before_expiry(self) -> None:
        integration = self.create_grant(expires_at="2025-01-01T00:04:00+00:00")
        self.mock_token()

        token = self.get_token(integration)

        assert token is not None
        assert token.token == f"{self.spec.key}-access-token"
        assert f"{self.spec.key}-access-token" not in repr(token)
        assert self.get_token(integration) == token
        assert len(responses.calls) == 1
        with assume_test_silo_mode(SiloMode.CONTROL):
            integration.refresh_from_db()
        assert integration.metadata == {
            **self.spec.organization_metadata,
            "access_token": f"{self.spec.key}-access-token",
            "refresh_token": f"{self.spec.key}-refresh-token",
            "expires_at": "2025-01-01T01:00:00+00:00",
        }

    @responses.activate
    def test_forced_refreshes_reuse_a_concurrent_replacement(self) -> None:
        integration = self.create_grant()
        self.age_credentials(integration)
        self.mock_token()

        first = self.get_token(integration, force_refresh=True)
        second = self.get_token(integration, force_refresh=True)

        assert first is not None
        assert first.token == f"{self.spec.key}-access-token"
        assert first == second
        assert len(responses.calls) == 1

    @responses.activate
    def test_next_refresh_uses_rotated_refresh_token(self) -> None:
        integration = self.create_grant(expires_at=None)
        self.mock_token()
        assert self.get_token(integration) is not None
        self.age_credentials(integration)
        responses.add(
            responses.POST,
            self.spec.app.token_url,
            json=self.spec.token_response(access_token="next-token", refresh_token="next-refresh"),
            match=[
                matchers.urlencoded_params_matcher(
                    {
                        "grant_type": "refresh_token",
                        "refresh_token": f"{self.spec.key}-refresh-token",
                        **self.spec.token_client_params,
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
        integration = self.create_grant(expires_at=None)
        responses.add(
            responses.POST, self.spec.app.token_url, status=400, json={"error": "invalid_grant"}
        )
        assert self.get_token(integration) is None
        with assume_test_silo_mode(SiloMode.CONTROL):
            integration.refresh_from_db()
        assert integration.status == ObjectStatus.DISABLED
        assert self.get_token(integration) is None
        assert len(responses.calls) == 1

    @responses.activate
    def test_transient_failure_preserves_grant(self) -> None:
        integration = self.create_grant(expires_at=None)
        responses.add(responses.POST, self.spec.app.token_url, status=503)
        assert self.get_token(integration) is None
        with assume_test_silo_mode(SiloMode.CONTROL):
            integration.refresh_from_db()
        assert integration.status == ObjectStatus.ACTIVE
        assert integration.metadata["refresh_token"] == "previous-refresh-token"

    @responses.activate
    def test_other_organization_cannot_refresh_grant(self) -> None:
        integration = self.create_grant()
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
        assert self.get_token(self.create_grant()).token == "previous-token"
        assert len(responses.calls) == 0

    @responses.activate
    @patch("sentry.utils.locking.lock.Lock.blocking_acquire", side_effect=UnableToAcquireLock)
    def test_lock_timeout_does_not_reuse_rejected_token(self, mock_acquire: MagicMock) -> None:
        integration = self.create_grant()
        self.age_credentials(integration)
        assert self.get_token(integration, force_refresh=True) is None
        assert len(responses.calls) == 0

    def reauthorize_during_refresh(
        self, integration: Integration, status: int, body: str, *, bump_date_updated: bool = True
    ) -> None:
        def callback(request: Any) -> tuple[int, dict[str, str], str]:
            # QuerySet.update() leaves date_updated alone unless it is passed explicitly.
            date_updated = (
                {"date_updated": timezone.now() + timedelta(seconds=1)} if bump_date_updated else {}
            )
            with assume_test_silo_mode(SiloMode.CONTROL):
                Integration.objects.filter(id=integration.id).update(
                    metadata={"refresh_token": "reauthorized-refresh"}, **date_updated
                )
            return status, {"Content-Type": "application/json"}, body

        responses.add_callback(responses.POST, self.spec.app.token_url, callback=callback)

    @responses.activate
    def test_refresh_does_not_overwrite_concurrent_reauthorization(self) -> None:
        integration = self.create_grant(expires_at=None)
        self.reauthorize_during_refresh(
            integration, self.spec.token_status, json.dumps(self.spec.token_response())
        )
        assert self.get_token(integration) is None
        with assume_test_silo_mode(SiloMode.CONTROL):
            integration.refresh_from_db()
        assert integration.metadata == {"refresh_token": "reauthorized-refresh"}

    @responses.activate
    def test_revoked_old_grant_does_not_disable_reauthorization(self) -> None:
        integration = self.create_grant(expires_at=None)
        self.reauthorize_during_refresh(integration, 400, '{"error":"invalid_grant"}')
        assert self.get_token(integration) is None
        with assume_test_silo_mode(SiloMode.CONTROL):
            integration.refresh_from_db()
        assert integration.status == ObjectStatus.ACTIVE
        assert integration.metadata == {"refresh_token": "reauthorized-refresh"}

    @responses.activate
    def test_revoked_old_grant_does_not_disable_a_replaced_refresh_token(self) -> None:
        # Guards writers that replace the grant without bumping date_updated.
        integration = self.create_grant(expires_at=None)
        self.reauthorize_during_refresh(
            integration, 400, '{"error":"invalid_grant"}', bump_date_updated=False
        )
        assert self.get_token(integration) is None
        with assume_test_silo_mode(SiloMode.CONTROL):
            integration.refresh_from_db()
        assert integration.status == ObjectStatus.ACTIVE
        assert integration.metadata == {"refresh_token": "reauthorized-refresh"}


@all_silo_test
@override_settings(**SUPABASE_SPEC.settings)
@freeze_time("2025-01-01T00:00:00Z")
class SupabaseTokenRefreshTest(TokenRefreshCases):
    __test__ = True
    spec = SUPABASE_SPEC


@all_silo_test
@override_settings(**LINEAR_SPEC.settings)
@freeze_time("2025-01-01T00:00:00Z")
class LinearTokenRefreshTest(TokenRefreshCases):
    __test__ = True
    spec = LINEAR_SPEC


@all_silo_test
@override_settings(**PLANETSCALE_SPEC.settings)
@freeze_time("2025-01-01T00:00:00Z")
class PlanetScaleTokenRefreshTest(TokenRefreshCases):
    __test__ = True
    spec = PLANETSCALE_SPEC


@all_silo_test
@override_settings(**VERCEL_SEER_SPEC.settings)
@freeze_time("2025-01-01T00:00:00Z")
class VercelSeerTokenRefreshTest(TokenRefreshCases):
    __test__ = True
    spec = VERCEL_SEER_SPEC
