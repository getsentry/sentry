from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta
from functools import cached_property
from typing import TYPE_CHECKING
from unittest import mock
from unittest.mock import patch

import pytest
from django.db import IntegrityError, router, transaction
from django.test import RequestFactory
from django.utils import timezone

from sentry.analytics.events.oauth_setup_code import OAuthSetupCodeRedeemedEvent
from sentry.api.authentication import ServiceAccountTokenAuthentication
from sentry.api.helpers.oauth_consent import revoke_authorization
from sentry.hybridcloud.models import ApiTokenReplica
from sentry.hybridcloud.models.outbox import ControlOutbox, outbox_context
from sentry.hybridcloud.outbox.category import OutboxCategory
from sentry.locks import locks
from sentry.models.apiapplication import ApiApplication, ApiApplicationStatus
from sentry.models.apidevicecode import ApiDeviceCode, DeviceCodeStatus
from sentry.models.apigrant import ApiGrant, InvalidGrantError
from sentry.models.apisetupcode import ApiSetupCode
from sentry.models.apitoken import ApiToken
from sentry.service_accounts.models import ServiceAccountToken
from sentry.service_accounts.principal import ServiceAccountPrincipal
from sentry.service_accounts.tokens import SERVICE_ACCOUNT_TOKEN_PREFIX, stored_token_fields
from sentry.silo.base import SiloMode
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.analytics import (
    assert_analytics_events_recorded,
    assert_not_analytics_event,
)
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.helpers.options import override_options
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.requests import drf_request_from_request
from sentry.testutils.silo import assume_test_silo_mode, control_silo_test
from sentry.utils import json
from sentry.utils.security.orgauthtoken_token import hash_token

if TYPE_CHECKING:
    from django.test.client import _MonkeyPatchedWSGIResponse


@control_silo_test
class OAuthTokenTest(TestCase):
    @cached_property
    def path(self) -> str:
        return "/oauth/token/"

    def test_no_get(self) -> None:
        self.login_as(self.user)

        resp = self.client.get(self.path)

        assert resp.status_code == 405

    def test_missing_grant_type(self) -> None:
        self.login_as(self.user)

        resp = self.client.post(self.path, {"client_id": "abcd", "client_secret": "abcd"})

        assert resp.status_code == 400
        assert json.loads(resp.content) == {"error": "invalid_request"}

    def test_invalid_grant_type(self) -> None:
        self.login_as(self.user)

        resp = self.client.post(
            self.path,
            {"grant_type": "foo", "client_id": "abcd", "client_secret": "abcd"},
        )

        assert resp.status_code == 400
        assert json.loads(resp.content) == {"error": "unsupported_grant_type"}


@control_silo_test
class OAuthTokenCodeTest(TestCase):
    @cached_property
    def path(self) -> str:
        return "/oauth/token/"

    def setUp(self) -> None:
        super().setUp()
        self.application = ApiApplication.objects.create(
            owner=self.user, redirect_uris="https://example.com"
        )
        self.client_secret = self.application.client_secret
        self.grant = ApiGrant.objects.create(
            user=self.user,
            application=self.application,
            redirect_uri="https://example.com",
        )

    def _basic_auth_value(self) -> str:
        import base64

        creds = f"{self.application.client_id}:{self.client_secret}".encode()
        return f"Basic {base64.b64encode(creds).decode('ascii')}"

    def test_basic_auth_header_too_large(self) -> None:
        self.login_as(self.user)
        oversized = "A" * 5001  # valid base64 chars, exceeds limit

        resp = self.client.post(
            self.path,
            {
                "grant_type": "authorization_code",
                "redirect_uri": self.application.get_default_redirect_uri(),
                "code": self.grant.code,
            },
            HTTP_AUTHORIZATION=f"Basic {oversized}",
        )
        assert resp.status_code == 401
        assert resp.json() == {"error": "invalid_client"}

    def test_basic_auth_success(self) -> None:
        self.login_as(self.user)
        auth_value = self._basic_auth_value()
        resp = self.client.post(
            self.path,
            {
                "grant_type": "authorization_code",
                "redirect_uri": self.application.get_default_redirect_uri(),
                "code": self.grant.code,
            },
            HTTP_AUTHORIZATION=auth_value,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert isinstance(data["expires_in"], int)
        assert data["token_type"] == "Bearer"
        assert "no-store" in resp["Cache-Control"]

    def test_outbox_flush_failure_returns_token(self) -> None:
        """A failed replication flush still returns the committed token."""
        self.login_as(self.user)

        with patch.object(
            ApiToken, "handle_async_replication", side_effect=Exception("replication failed")
        ) as mock_replication:
            resp = self.client.post(
                self.path,
                {
                    "grant_type": "authorization_code",
                    "redirect_uri": self.application.get_default_redirect_uri(),
                    "code": self.grant.code,
                    "client_id": self.application.client_id,
                    "client_secret": self.client_secret,
                },
            )

        mock_replication.assert_called()
        assert resp.status_code == 200
        data = json.loads(resp.content)
        token = ApiToken.objects.get(token=data["access_token"])
        assert not ApiGrant.objects.filter(id=self.grant.id).exists()
        assert ControlOutbox.objects.filter(
            category=OutboxCategory.API_TOKEN_UPDATE, object_identifier=token.id
        ).exists()

        # Committed but not yet replicated.
        with assume_test_silo_mode(SiloMode.CELL):
            assert not ApiTokenReplica.objects.filter(apitoken_id=token.id).exists()

        with outbox_runner():
            pass

        with assume_test_silo_mode(SiloMode.CELL):
            assert ApiTokenReplica.objects.filter(apitoken_id=token.id).exists()

    def test_basic_auth_invalid_base64_character(self) -> None:
        self.login_as(self.user)
        invalid_value = f"{self._basic_auth_value()}$"
        resp = self.client.post(
            self.path,
            {
                "grant_type": "authorization_code",
                "redirect_uri": self.application.get_default_redirect_uri(),
                "code": self.grant.code,
            },
            HTTP_AUTHORIZATION=invalid_value,
        )
        assert resp.status_code == 401
        assert resp.json() == {"error": "invalid_client"}
        assert resp["WWW-Authenticate"].startswith("Basic ")
        assert "no-store" in resp["Cache-Control"]

    def test_basic_and_body_conflict(self) -> None:
        self.login_as(self.user)
        auth_value = self._basic_auth_value()
        resp = self.client.post(
            self.path,
            {
                "grant_type": "authorization_code",
                "redirect_uri": self.application.get_default_redirect_uri(),
                "code": self.grant.code,
                "client_id": self.application.client_id,
                "client_secret": self.client_secret,
            },
            HTTP_AUTHORIZATION=auth_value,
        )
        assert resp.status_code == 400
        assert resp.json() == {"error": "invalid_request"}
        assert "no-store" in resp["Cache-Control"]

    def test_missing_client_id(self) -> None:
        self.login_as(self.user)

        resp = self.client.post(
            self.path,
            {
                "grant_type": "authorization_code",
                "redirect_uri": self.application.get_default_redirect_uri(),
                "code": self.grant.code,
                "client_secret": self.client_secret,
            },
        )
        assert resp.status_code == 401
        assert json.loads(resp.content) == {"error": "invalid_client"}
        assert resp["WWW-Authenticate"].startswith("Basic ")
        assert "no-store" in resp["Cache-Control"]

    def test_invalid_client_id(self) -> None:
        self.login_as(self.user)
        resp = self.client.post(
            self.path,
            {
                "grant_type": "authorization_code",
                "redirect_uri": self.application.get_default_redirect_uri(),
                "code": self.grant.code,
                "client_id": "def",
                "client_secret": self.client_secret,
            },
        )
        assert resp.status_code == 401
        assert json.loads(resp.content) == {"error": "invalid_client"}

    def test_missing_client_secret(self) -> None:
        self.login_as(self.user)

        resp = self.client.post(
            self.path,
            {
                "grant_type": "authorization_code",
                "redirect_uri": self.application.get_default_redirect_uri(),
                "client_id": self.application.client_id,
                "code": self.grant.code,
            },
        )
        assert resp.status_code == 401
        assert json.loads(resp.content) == {"error": "invalid_client"}

    def test_invalid_client_secret(self) -> None:
        self.login_as(self.user)

        resp = self.client.post(
            self.path,
            {
                "grant_type": "authorization_code",
                "redirect_uri": self.application.get_default_redirect_uri(),
                "code": self.grant.code,
                "client_id": self.application.client_id,
                "client_secret": "rodrick_rules",
            },
        )
        assert resp.status_code == 401
        assert json.loads(resp.content) == {"error": "invalid_client"}

    def test_missing_code(self) -> None:
        self.login_as(self.user)

        resp = self.client.post(
            self.path,
            {
                "grant_type": "authorization_code",
                "redirect_uri": self.application.get_default_redirect_uri(),
                "client_id": self.application.client_id,
                "client_secret": self.client_secret,
            },
        )

        assert resp.status_code == 400
        assert json.loads(resp.content) == {"error": "invalid_grant"}

    def test_invalid_code(self) -> None:
        self.login_as(self.user)

        resp = self.client.post(
            self.path,
            {
                "grant_type": "authorization_code",
                "redirect_uri": self.application.get_default_redirect_uri(),
                "code": "abc",
                "client_id": self.application.client_id,
                "client_secret": self.client_secret,
            },
        )

        assert resp.status_code == 400
        assert json.loads(resp.content) == {"error": "invalid_grant"}

    def test_expired_grant(self) -> None:
        self.login_as(self.user)
        expired_grant = ApiGrant.objects.create(
            user=self.user,
            application=self.application,
            redirect_uri="https://example.com",
            expires_at="2022-01-01 11:11+00:00",
        )
        resp = self.client.post(
            self.path,
            {
                "grant_type": "authorization_code",
                "redirect_uri": self.application.get_default_redirect_uri(),
                "code": expired_grant.code,
                "client_id": self.application.client_id,
                "client_secret": self.client_secret,
            },
        )
        assert resp.status_code == 400
        assert json.loads(resp.content) == {"error": "invalid_grant"}

    def test_one_time_use_grant(self) -> None:
        self.login_as(self.user)
        resp = self.client.post(
            self.path,
            {
                "grant_type": "authorization_code",
                "redirect_uri": self.application.get_default_redirect_uri(),
                "code": self.grant.code,
                "client_id": self.application.client_id,
                "client_secret": self.client_secret,
            },
        )
        assert resp.status_code == 200

        # attempt to re-use the same grant code
        resp = self.client.post(
            self.path,
            {
                "grant_type": "authorization_code",
                "redirect_uri": self.application.get_default_redirect_uri(),
                "code": self.grant.code,
                "client_id": self.application.client_id,
                "client_secret": self.client_secret,
            },
        )
        assert resp.status_code == 400

    def test_grant_lock(self) -> None:
        self.login_as(self.user)

        # Simulate a concurrent request by using an existing grant
        # that has its grant lock taken out.
        lock = locks.get(ApiGrant.get_lock_key(self.grant.id), duration=10, name="api_grant")
        lock.acquire()

        # Attempt to create a token with the same grant
        # This should fail because the lock is held by the previous request
        resp = self.client.post(
            self.path,
            {
                "grant_type": "authorization_code",
                "code": self.grant.code,
                "client_id": self.application.client_id,
                "client_secret": self.client_secret,
            },
        )
        assert resp.status_code == 400
        assert resp.json() == {"error": "invalid_grant"}

    def test_grant_revoked_during_exchange(self) -> None:
        def revoke(*args: object) -> tuple[bool, str | None]:
            with outbox_context(transaction.atomic(router.db_for_write(ApiToken)), flush=False):
                revoke_authorization(
                    self.user.id, self.application.id, scoping_organization_id=None
                )
            return True, None

        # The last check before the token is issued.
        with patch("sentry.models.apitoken.validate_pkce_challenge", side_effect=revoke):
            resp = self.client.post(
                self.path,
                {
                    "grant_type": "authorization_code",
                    "redirect_uri": self.application.get_default_redirect_uri(),
                    "code": self.grant.code,
                    "client_id": self.application.client_id,
                    "client_secret": self.client_secret,
                },
            )

        assert resp.status_code == 400
        assert resp.json() == {"error": "invalid_grant"}
        assert not ApiToken.objects.filter(application=self.application).exists()

    def test_inactive_application_rejects_token_creation(self) -> None:
        """Test that tokens cannot be created for inactive applications.

        This verifies the fix for a TOCTOU vulnerability where an application
        could be deactivated between the initial grant query and token creation.
        The application status check inside the lock prevents this race condition.
        """
        self.login_as(self.user)

        # Deactivate the application after grant was created
        from sentry.models.apiapplication import ApiApplicationStatus

        self.application.status = ApiApplicationStatus.inactive
        self.application.save()

        # Attempt to exchange the authorization code for a token
        resp = self.client.post(
            self.path,
            {
                "grant_type": "authorization_code",
                "code": self.grant.code,
                "client_id": self.application.client_id,
                "client_secret": self.client_secret,
            },
        )

        # Should fail because application is not active.
        # Per RFC 6749 §5.2, this is invalid_grant (grant is "revoked") not invalid_client
        # (client authentication succeeded - we verified the credentials).
        assert resp.status_code == 400
        assert resp.json() == {"error": "invalid_grant"}

        # Verify grant was deleted (RFC 6749 §10.5: invalidate on failure)
        assert not ApiGrant.objects.filter(id=self.grant.id).exists()

        # Verify no token was created
        assert not ApiToken.objects.filter(application=self.application, user=self.user).exists()

    def test_invalid_redirect_uri(self) -> None:
        self.login_as(self.user)

        resp = self.client.post(
            self.path,
            {
                "grant_type": "authorization_code",
                "code": self.grant.code,
                "client_id": self.application.client_id,
                "redirect_uri": "cheese.org",
                "client_secret": self.client_secret,
            },
        )
        assert resp.status_code == 400
        assert json.loads(resp.content) == {"error": "invalid_grant"}

    def test_no_open_id_token(self) -> None:
        """
        Checks that the OIDC token is not returned unless the right scope is approved.
        """
        self.login_as(self.user)

        resp = self.client.post(
            self.path,
            {
                "grant_type": "authorization_code",
                "code": self.grant.code,
                "redirect_uri": self.application.get_default_redirect_uri(),
                "client_id": self.application.client_id,
                "client_secret": self.client_secret,
            },
        )

        assert resp.status_code == 200
        data = json.loads(resp.content)
        assert "id_token" not in data

    def test_missing_redirect_uri_when_bound(self) -> None:
        """
        When the grant stored a redirect_uri, the token request must include
        the exact same redirect_uri.
        """
        self.login_as(self.user)

        resp = self.client.post(
            self.path,
            {
                "grant_type": "authorization_code",
                "code": self.grant.code,
                "client_id": self.application.client_id,
                "client_secret": self.client_secret,
            },
        )
        assert resp.status_code == 400
        assert json.loads(resp.content) == {"error": "invalid_grant"}

    def test_valid_params(self) -> None:
        self.login_as(self.user)

        resp = self.client.post(
            self.path,
            {
                "grant_type": "authorization_code",
                "redirect_uri": self.application.get_default_redirect_uri(),
                "code": self.grant.code,
                "client_id": self.application.client_id,
                "client_secret": self.client_secret,
            },
        )

        assert resp.status_code == 200
        data = json.loads(resp.content)

        token = ApiToken.objects.get(token=data["access_token"])
        assert token.application == self.application
        assert token.user == self.grant.user
        assert token.get_scopes() == self.grant.get_scopes()

        assert data["access_token"] == token.token
        assert data["refresh_token"] == token.refresh_token
        assert isinstance(data["expires_in"], int)
        assert data["token_type"] == "Bearer"
        assert "no-store" in resp["Cache-Control"]
        assert data["user"]["id"] == str(token.user_id)
        assert data["user"]["kind"] == "user"

    def test_expires_in_value(self) -> None:
        """
        Verify that expires_in correctly represents seconds until expiry.
        The old code incorrectly calculated (now - expires_at) instead of
        (expires_at - now), producing negative values for valid tokens.
        """
        self.login_as(self.user)

        resp = self.client.post(
            self.path,
            {
                "grant_type": "authorization_code",
                "redirect_uri": self.application.get_default_redirect_uri(),
                "code": self.grant.code,
                "client_id": self.application.client_id,
                "client_secret": self.client_secret,
            },
        )

        assert resp.status_code == 200
        data = json.loads(resp.content)

        # Default token expiration is 30 days (2,592,000 seconds)
        # expires_in should be positive and close to 30 days
        expires_in = data["expires_in"]
        assert isinstance(expires_in, int)
        assert expires_in > 0, "expires_in should be positive (seconds until expiry)"
        # Allow for a few seconds of test execution time, but should be close to 30 days
        expected_seconds = 30 * 24 * 60 * 60  # 2,592,000 seconds
        assert expires_in >= expected_seconds - 60, "expires_in should be close to 30 days"
        assert expires_in <= expected_seconds, "expires_in should not exceed 30 days"

    @freeze_time("2026-01-01 12:00:00")
    def test_requested_expires_in(self) -> None:
        self.login_as(self.user)

        resp = self.client.post(
            self.path,
            {
                "grant_type": "authorization_code",
                "redirect_uri": self.application.get_default_redirect_uri(),
                "code": self.grant.code,
                "client_id": self.application.client_id,
                "client_secret": self.client_secret,
                "expires_in": "86400",
            },
        )

        assert resp.status_code == 200
        assert json.loads(resp.content)["expires_in"] == 86400

    def test_valid_params_id_token(self) -> None:
        self.login_as(self.user)
        open_id_grant = ApiGrant.objects.create(
            user=self.user,
            application=self.application,
            redirect_uri="https://example.com",
            scope_list=["openid"],
        )
        with self.settings(SENTRY_CODECOV_SIGNING_SECRET="signing_secret"):
            resp = self.client.post(
                self.path,
                {
                    "grant_type": "authorization_code",
                    "redirect_uri": self.application.get_default_redirect_uri(),
                    "code": open_id_grant.code,
                    "client_id": self.application.client_id,
                    "client_secret": self.client_secret,
                },
            )
            assert resp.status_code == 200

            data = json.loads(resp.content)
            token = ApiToken.objects.get(token=data["access_token"])

            assert token.get_scopes() == ["openid"]
            assert data["refresh_token"] == token.refresh_token
            assert data["access_token"] == token.token
            assert isinstance(data["expires_in"], int)
            assert data["token_type"] == "Bearer"
            assert data["user"]["id"] == str(token.user_id)

            assert data["id_token"].count(".") == 2

    def test_valid_params_id_token_additional_scopes(self) -> None:
        self.login_as(self.user)
        open_id_grant = ApiGrant.objects.create(
            user=self.user,
            application=self.application,
            redirect_uri="https://example.com",
            scope_list=["openid", "profile", "email"],
        )
        with self.settings(SENTRY_CODECOV_SIGNING_SECRET="signing_secret"):
            resp = self.client.post(
                self.path,
                {
                    "grant_type": "authorization_code",
                    "redirect_uri": self.application.get_default_redirect_uri(),
                    "code": open_id_grant.code,
                    "client_id": self.application.client_id,
                    "client_secret": self.client_secret,
                },
            )
            assert resp.status_code == 200

            data = json.loads(resp.content)
            token = ApiToken.objects.get(token=data["access_token"])

            assert token.get_scopes() == ["email", "openid", "profile"]
            assert data["refresh_token"] == token.refresh_token
            assert data["access_token"] == token.token
            assert isinstance(data["expires_in"], int)
            assert data["token_type"] == "Bearer"
            assert data["user"]["id"] == str(token.user_id)

            assert data["id_token"].count(".") == 2

    def test_valid_params_id_token_without_signing_secret(self) -> None:
        self.login_as(self.user)
        open_id_grant = ApiGrant.objects.create(
            user=self.user,
            application=self.application,
            redirect_uri="https://example.com",
            scope_list=["openid"],
        )
        resp = self.client.post(
            self.path,
            {
                "grant_type": "authorization_code",
                "redirect_uri": self.application.get_default_redirect_uri(),
                "code": open_id_grant.code,
                "client_id": self.application.client_id,
                "client_secret": self.client_secret,
            },
        )
        assert resp.status_code == 200
        assert "id_token" not in json.loads(resp.content)


@control_silo_test
class OAuthTokenRefreshTokenTest(TestCase):
    @cached_property
    def path(self) -> str:
        return "/oauth/token/"

    def setUp(self) -> None:
        super().setUp()
        self.application = ApiApplication.objects.create(
            owner=self.user, redirect_uris="https://example.com"
        )
        self.client_secret = self.application.client_secret

        self.grant = ApiGrant.objects.create(
            user=self.user,
            application=self.application,
            redirect_uri="https://example.com",
        )
        self.token = ApiToken.objects.create(
            application=self.application, user=self.user, expires_at=timezone.now()
        )

    def test_missing_client_id(self) -> None:
        self.login_as(self.user)

        resp = self.client.post(
            self.path,
            {
                "grant_type": "refresh_token",
                "refresh_token": self.token.refresh_token,
                "client_secret": self.client_secret,
            },
        )

        assert resp.status_code == 401
        assert json.loads(resp.content) == {"error": "invalid_client"}

    def test_invalid_client_id(self) -> None:
        self.login_as(self.user)

        resp = self.client.post(
            self.path,
            {
                "grant_type": "refresh_token",
                "client_id": "abc",
                "refresh_token": self.token.refresh_token,
                "client_secret": self.client_secret,
            },
        )

        assert resp.status_code == 401
        assert json.loads(resp.content) == {"error": "invalid_client"}

    def test_missing_refresh_token(self) -> None:
        self.login_as(self.user)

        resp = self.client.post(
            self.path,
            {
                "grant_type": "refresh_token",
                "client_id": self.application.client_id,
                "client_secret": self.client_secret,
            },
        )

        assert resp.status_code == 400
        assert json.loads(resp.content) == {"error": "invalid_request"}

    def test_invalid_refresh_token(self) -> None:
        self.login_as(self.user)

        resp = self.client.post(
            self.path,
            {
                "grant_type": "refresh_token",
                "client_id": self.application.client_id,
                "refresh_token": "foo",
                "client_secret": self.client_secret,
            },
        )

        assert resp.status_code == 400
        assert json.loads(resp.content) == {"error": "invalid_grant"}

    def test_valid_params(self) -> None:
        self.login_as(self.user)

        resp = self.client.post(
            self.path,
            {
                "grant_type": "refresh_token",
                "client_id": self.application.client_id,
                "refresh_token": self.token.refresh_token,
                "client_secret": self.client_secret,
            },
        )

        assert resp.status_code == 200

        token2 = ApiToken.objects.get(id=self.token.id)

        assert token2.application == self.token.application
        assert token2.user == self.token.user
        assert token2.get_scopes() == self.token.get_scopes()
        assert self.token.expires_at is not None
        assert token2.expires_at is not None
        assert token2.expires_at > self.token.expires_at
        assert token2.token != self.token.token
        assert token2.refresh_token != self.token.refresh_token
        assert token2.refresh_token

    def test_outbox_flush_failure_returns_rotated_token(self) -> None:
        self.login_as(self.user)
        with outbox_runner():
            pass
        with assume_test_silo_mode(SiloMode.CELL):
            assert ApiTokenReplica.objects.get(apitoken_id=self.token.id).token == self.token.token

        with patch.object(
            ApiToken, "handle_async_replication", side_effect=Exception("replication failed")
        ) as mock_replication:
            resp = self.client.post(
                self.path,
                {
                    "grant_type": "refresh_token",
                    "client_id": self.application.client_id,
                    "refresh_token": self.token.refresh_token,
                    "client_secret": self.client_secret,
                },
            )

        mock_replication.assert_called()
        assert resp.status_code == 200
        data = json.loads(resp.content)
        token = ApiToken.objects.get(id=self.token.id)
        assert token.token != self.token.token
        assert data["access_token"] == token.token
        assert data["refresh_token"] == token.refresh_token
        assert ControlOutbox.objects.filter(
            category=OutboxCategory.API_TOKEN_UPDATE, object_identifier=token.id
        ).exists()

        # At this point, the token change has been committed, but the outbox
        # has not been processed, so the replica should still hold the old token.
        with assume_test_silo_mode(SiloMode.CELL):
            assert ApiTokenReplica.objects.get(apitoken_id=token.id).token == self.token.token

        with outbox_runner():
            pass

        with assume_test_silo_mode(SiloMode.CELL):
            assert ApiTokenReplica.objects.get(apitoken_id=token.id).token == token.token

    def test_inactive_application_rejects_token_refresh(self) -> None:
        """Test that inactive applications cannot refresh tokens.

        This verifies that when an application is deactivated (e.g., for security
        reasons), existing refresh tokens cannot be used to generate new access
        tokens, preventing the application from continuing to access the API.
        """
        self.login_as(self.user)

        # Deactivate the application after token was created
        from sentry.models.apiapplication import ApiApplicationStatus

        self.application.status = ApiApplicationStatus.inactive
        self.application.save()

        # Attempt to refresh the token
        resp = self.client.post(
            self.path,
            {
                "grant_type": "refresh_token",
                "client_id": self.application.client_id,
                "refresh_token": self.token.refresh_token,
                "client_secret": self.client_secret,
            },
        )

        # Should fail because application is not active.
        # Per RFC 6749 §5.2, this is invalid_grant (token is "revoked") not invalid_client
        # (client authentication succeeded - we verified the credentials).
        assert resp.status_code == 400
        assert resp.json() == {"error": "invalid_grant"}

        # Verify the token was not refreshed (still has old values)
        token_after = ApiToken.objects.get(id=self.token.id)
        assert token_after.token == self.token.token
        assert token_after.refresh_token == self.token.refresh_token
        assert token_after.expires_at == self.token.expires_at

    def test_refresh_token_lock_contention(self) -> None:
        """Test that concurrent refresh token requests are rejected."""
        self.login_as(self.user)

        lock = locks.get(
            ApiToken.get_lock_key(self.token.id),
            duration=10,
            name="api_token_refresh",
        )
        lock.acquire()

        resp = self.client.post(
            self.path,
            {
                "grant_type": "refresh_token",
                "client_id": self.application.client_id,
                "refresh_token": self.token.refresh_token,
                "client_secret": self.client_secret,
            },
        )

        assert resp.status_code == 400
        assert json.loads(resp.content) == {"error": "invalid_grant"}

    def test_refresh_token_stale_after_rotation(self) -> None:
        """Test that using an old refresh token after rotation fails."""
        self.login_as(self.user)

        old_refresh_token = self.token.refresh_token

        # First refresh succeeds
        resp = self.client.post(
            self.path,
            {
                "grant_type": "refresh_token",
                "client_id": self.application.client_id,
                "refresh_token": old_refresh_token,
                "client_secret": self.client_secret,
            },
        )
        assert resp.status_code == 200

        # Second refresh with same (now old) refresh token fails
        resp = self.client.post(
            self.path,
            {
                "grant_type": "refresh_token",
                "client_id": self.application.client_id,
                "refresh_token": old_refresh_token,
                "client_secret": self.client_secret,
            },
        )
        assert resp.status_code == 400
        assert json.loads(resp.content) == {"error": "invalid_grant"}


@control_silo_test
class OAuthTokenOrganizationScopedTest(TestCase):
    @cached_property
    def path(self) -> str:
        return "/oauth/token/"

    def setUp(self) -> None:
        super().setUp()
        self.application = ApiApplication.objects.create(
            owner=self.user,
            redirect_uris="https://example.com",
            scopes=["org:read"],
            requires_org_level_access=True,
        )
        self.client_secret = self.application.client_secret
        self.grant = ApiGrant.objects.create(
            user=self.user,
            application=self.application,
            redirect_uri="https://example.com",
            organization_id=self.organization.id,
        )

    def test_valid_params(self) -> None:
        self.login_as(self.user)

        resp = self.client.post(
            self.path,
            {
                "grant_type": "authorization_code",
                "redirect_uri": self.application.get_default_redirect_uri(),
                "code": self.grant.code,
                "client_id": self.application.client_id,
                "client_secret": self.client_secret,
            },
        )

        assert resp.status_code == 200
        data = json.loads(resp.content)

        token = ApiToken.objects.get(token=data["access_token"])
        assert token.application == self.application
        assert token.user == self.grant.user
        assert token.get_scopes() == self.grant.get_scopes()
        assert token.organization_id == self.organization.id


@control_silo_test
class OAuthTokenServiceAccountTest(TestCase):
    @cached_property
    def path(self) -> str:
        return "/oauth/token/"

    def setUp(self) -> None:
        super().setUp()
        self.application = ApiApplication.objects.create(
            owner=self.user,
            name="Sentry MCP",
            redirect_uris="https://example.com",
            scopes=["org:read"],
            requires_org_level_access=True,
        )
        self.client_secret = self.application.client_secret
        self.service_account = self.create_service_account(
            organization=self.organization, scope_list=["org:read", "event:read"]
        )
        self.grant = ApiGrant.objects.create(
            user=self.user,
            application=self.application,
            redirect_uri="https://example.com",
            organization_id=self.organization.id,
            scope_list=["org:read"],
            service_account_id=self.service_account.id,
        )

    def exchange_code(self) -> _MonkeyPatchedWSGIResponse:
        return self.client.post(
            self.path,
            {
                "grant_type": "authorization_code",
                "redirect_uri": "https://example.com",
                "code": self.grant.code,
                "client_id": self.application.client_id,
                "client_secret": self.client_secret,
            },
        )

    def refresh(self, refresh_token: str) -> _MonkeyPatchedWSGIResponse:
        return self.client.post(
            self.path,
            {
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
                "client_id": self.application.client_id,
                "client_secret": self.client_secret,
            },
        )

    def test_code_issues_service_account_token(self) -> None:
        resp = self.exchange_code()

        assert resp.status_code == 200
        data = json.loads(resp.content)
        token = ServiceAccountToken.objects.get(application=self.application)
        assert token.service_account_id == self.service_account.id
        assert token.organization_id == self.organization.id
        assert token.created_by_id == self.user.id
        assert token.scope_list == ["org:read"]
        assert token.name == "Sentry MCP"
        assert token.token_hashed == stored_token_fields(data["access_token"]).token_hashed
        assert token.refresh_token_hashed == hash_token(data["refresh_token"])
        assert data["access_token"].startswith(SERVICE_ACCOUNT_TOKEN_PREFIX)
        assert data["refresh_token"].startswith(SERVICE_ACCOUNT_TOKEN_PREFIX)
        assert data["service_account_id"] == str(self.service_account.id)
        assert data["organization_id"] == str(self.organization.id)
        assert data["scope"] == "org:read"
        assert data["expires_in"] > 0
        # The token acts as the account, not the person who approved it.
        assert data["user"] == {
            "id": str(self.service_account.public_user_id),
            "name": self.service_account.name,
            "email": f"service-account-{self.service_account.public_user_id}@service-accounts.sentry.invalid",
            "kind": "service_account",
        }
        assert not ApiToken.objects.filter(application=self.application).exists()
        assert not ApiGrant.objects.filter(id=self.grant.id).exists()

    def test_token_authenticates_as_account(self) -> None:
        access_token = json.loads(self.exchange_code().content)["access_token"]

        request = RequestFactory().get("/example")
        request.META["HTTP_AUTHORIZATION"] = f"Bearer {access_token}"
        result = ServiceAccountTokenAuthentication().authenticate(drf_request_from_request(request))

        assert result is not None
        principal, auth = result
        assert principal == ServiceAccountPrincipal(
            service_account_id=self.service_account.id,
            organization_id=self.organization.id,
            name=self.service_account.name,
        )
        assert auth.scopes == ["org:read"]

    def test_refresh_rotates_both_tokens(self) -> None:
        issued = json.loads(self.exchange_code().content)

        resp = self.refresh(issued["refresh_token"])

        assert resp.status_code == 200
        refreshed = json.loads(resp.content)
        assert refreshed["service_account_id"] == str(self.service_account.id)
        assert refreshed["user"]["kind"] == "service_account"
        assert refreshed["access_token"] != issued["access_token"]
        assert refreshed["refresh_token"] != issued["refresh_token"]
        token = ServiceAccountToken.objects.get(application=self.application)
        assert token.token_hashed == stored_token_fields(refreshed["access_token"]).token_hashed
        assert token.refresh_token_hashed == hash_token(refreshed["refresh_token"])

        # The old refresh token was replaced, so reusing it fails.
        resp = self.refresh(issued["refresh_token"])
        assert resp.status_code == 400
        assert json.loads(resp.content)["error"] == "invalid_grant"

    def test_refresh_revoked_token_fails(self) -> None:
        issued = json.loads(self.exchange_code().content)
        ServiceAccountToken.objects.filter(application=self.application).update(
            date_deactivated=timezone.now()
        )

        resp = self.refresh(issued["refresh_token"])

        assert resp.status_code == 400
        assert json.loads(resp.content)["error"] == "invalid_grant"

    def test_refresh_deleted_account_fails(self) -> None:
        issued = json.loads(self.exchange_code().content)
        assert self.service_account.deactivate()

        resp = self.refresh(issued["refresh_token"])

        assert resp.status_code == 400
        assert json.loads(resp.content)["error"] == "invalid_grant"

    def test_refresh_other_application_fails(self) -> None:
        issued = json.loads(self.exchange_code().content)
        other = ApiApplication.objects.create(owner=self.user, redirect_uris="https://example.com")

        resp = self.client.post(
            self.path,
            {
                "grant_type": "refresh_token",
                "refresh_token": issued["refresh_token"],
                "client_id": other.client_id,
                "client_secret": other.client_secret,
            },
        )

        assert resp.status_code == 400
        assert json.loads(resp.content)["error"] == "invalid_grant"

    def test_code_for_deleted_account_fails(self) -> None:
        assert self.service_account.deactivate()

        resp = self.exchange_code()

        assert resp.status_code == 400
        assert json.loads(resp.content)["error"] == "invalid_grant"
        assert not ServiceAccountToken.objects.filter(application=self.application).exists()
        assert not ApiToken.objects.filter(application=self.application).exists()

    def test_from_grant_refuses_service_account_grant(self) -> None:
        with pytest.raises(InvalidGrantError):
            ApiToken.from_grant(self.grant)
        assert not ApiToken.objects.filter(application=self.application).exists()

    def test_device_code_issues_service_account_token(self) -> None:
        device_code = ApiDeviceCode.objects.create(
            application=self.application,
            scope_list=["org:read"],
            status=DeviceCodeStatus.APPROVED,
            user=self.user,
            organization_id=self.organization.id,
            service_account_id=self.service_account.id,
        )

        resp = self.client.post(
            self.path,
            {
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                "device_code": device_code.device_code,
                "client_id": self.application.client_id,
                "client_secret": self.client_secret,
            },
        )

        assert resp.status_code == 200
        data = json.loads(resp.content)
        assert data["service_account_id"] == str(self.service_account.id)
        assert data["user"]["kind"] == "service_account"
        token = ServiceAccountToken.objects.get(application=self.application)
        assert token.created_by_id == self.user.id
        assert token.token_hashed == stored_token_fields(data["access_token"]).token_hashed
        assert not ApiDeviceCode.objects.filter(id=device_code.id).exists()
        assert not ApiToken.objects.filter(application=self.application).exists()


@control_silo_test
class OAuthTokenPKCETest(TestCase):
    """Tests for PKCE (Proof Key for Code Exchange) verification per RFC 7636."""

    @cached_property
    def path(self) -> str:
        return "/oauth/token/"

    def setUp(self) -> None:
        super().setUp()
        self.application = ApiApplication.objects.create(
            owner=self.user, redirect_uris="https://example.com"
        )
        self.client_secret = self.application.client_secret

    def test_pkce_s256_valid_verifier(self) -> None:
        """Test that valid S256 PKCE verifier is accepted."""
        # code_verifier that generates the challenge below when hashed with SHA256
        code_verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
        # BASE64URL(SHA256(code_verifier)) without padding
        code_challenge = "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"

        grant = ApiGrant.objects.create(
            user=self.user,
            application=self.application,
            redirect_uri="https://example.com",
            code_challenge=code_challenge,
            code_challenge_method="S256",
        )

        resp = self.client.post(
            self.path,
            {
                "grant_type": "authorization_code",
                "redirect_uri": "https://example.com",
                "code": grant.code,
                "code_verifier": code_verifier,
                "client_id": self.application.client_id,
                "client_secret": self.client_secret,
            },
        )

        assert resp.status_code == 200
        data = json.loads(resp.content)
        assert "access_token" in data
        assert data["token_type"] == "Bearer"

    def test_pkce_missing_verifier_when_challenge_exists(self) -> None:
        """Test that missing code_verifier is rejected when challenge exists."""
        code_challenge = "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"

        grant = ApiGrant.objects.create(
            user=self.user,
            application=self.application,
            redirect_uri="https://example.com",
            code_challenge=code_challenge,
            code_challenge_method="S256",
        )

        resp = self.client.post(
            self.path,
            {
                "grant_type": "authorization_code",
                "redirect_uri": "https://example.com",
                "code": grant.code,
                # Missing code_verifier
                "client_id": self.application.client_id,
                "client_secret": self.client_secret,
            },
        )

        assert resp.status_code == 400
        data = json.loads(resp.content)
        assert data["error"] == "invalid_grant"

    def test_pkce_invalid_verifier_s256(self) -> None:
        """Test that incorrect code_verifier is rejected for S256."""
        code_challenge = "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"

        grant = ApiGrant.objects.create(
            user=self.user,
            application=self.application,
            redirect_uri="https://example.com",
            code_challenge=code_challenge,
            code_challenge_method="S256",
        )

        resp = self.client.post(
            self.path,
            {
                "grant_type": "authorization_code",
                "redirect_uri": "https://example.com",
                "code": grant.code,
                "code_verifier": "wrong_verifier_that_does_not_match_challenge_at_all",
                "client_id": self.application.client_id,
                "client_secret": self.client_secret,
            },
        )

        assert resp.status_code == 400
        data = json.loads(resp.content)
        assert data["error"] == "invalid_grant"

    def test_pkce_verifier_too_short(self) -> None:
        """Test that code_verifier shorter than 43 chars is rejected."""
        code_challenge = "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"

        grant = ApiGrant.objects.create(
            user=self.user,
            application=self.application,
            redirect_uri="https://example.com",
            code_challenge=code_challenge,
            code_challenge_method="S256",
        )

        resp = self.client.post(
            self.path,
            {
                "grant_type": "authorization_code",
                "redirect_uri": "https://example.com",
                "code": grant.code,
                "code_verifier": "too_short",  # Only 9 chars, min is 43
                "client_id": self.application.client_id,
                "client_secret": self.client_secret,
            },
        )

        assert resp.status_code == 400
        data = json.loads(resp.content)
        assert data["error"] == "invalid_grant"

    def test_pkce_plain_method_rejected(self) -> None:
        """Test that 'plain' PKCE method is rejected per OAuth 2.1."""
        code_verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"

        grant = ApiGrant.objects.create(
            user=self.user,
            application=self.application,
            redirect_uri="https://example.com",
            code_challenge=code_verifier,
            code_challenge_method="plain",
        )

        resp = self.client.post(
            self.path,
            {
                "grant_type": "authorization_code",
                "redirect_uri": "https://example.com",
                "code": grant.code,
                "code_verifier": code_verifier,
                "client_id": self.application.client_id,
                "client_secret": self.client_secret,
            },
        )

        assert resp.status_code == 400
        data = json.loads(resp.content)
        assert data["error"] == "invalid_grant"
        # Verify the grant was deleted
        assert not ApiGrant.objects.filter(code=grant.code).exists()

    def test_pkce_verifier_invalid_characters(self) -> None:
        """Test that code_verifier with invalid characters is rejected."""
        code_challenge = "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"

        grant = ApiGrant.objects.create(
            user=self.user,
            application=self.application,
            redirect_uri="https://example.com",
            code_challenge=code_challenge,
            code_challenge_method="S256",
        )

        # Invalid characters (spaces, !) - only unreserved chars allowed
        invalid_verifier = "invalid verifier! with spaces and special chars@#$"

        resp = self.client.post(
            self.path,
            {
                "grant_type": "authorization_code",
                "redirect_uri": "https://example.com",
                "code": grant.code,
                "code_verifier": invalid_verifier,
                "client_id": self.application.client_id,
                "client_secret": self.client_secret,
            },
        )

        assert resp.status_code == 400
        data = json.loads(resp.content)
        assert data["error"] == "invalid_grant"

    def test_pkce_no_challenge_no_verifier_works(self) -> None:
        """Test that grants without PKCE work when no verifier is provided."""
        grant = ApiGrant.objects.create(
            user=self.user,
            application=self.application,
            redirect_uri="https://example.com",
            # No code_challenge or code_challenge_method
        )

        resp = self.client.post(
            self.path,
            {
                "grant_type": "authorization_code",
                "redirect_uri": "https://example.com",
                "code": grant.code,
                # No code_verifier
                "client_id": self.application.client_id,
                "client_secret": self.client_secret,
            },
        )

        assert resp.status_code == 200
        data = json.loads(resp.content)
        assert "access_token" in data

    def test_pkce_failed_verifier_invalidates_grant(self) -> None:
        """Test that failed PKCE verification immediately invalidates the grant (RFC 6749 §10.5)."""
        code_challenge = "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"

        grant = ApiGrant.objects.create(
            user=self.user,
            application=self.application,
            redirect_uri="https://example.com",
            code_challenge=code_challenge,
            code_challenge_method="S256",
        )

        # Attempt with wrong verifier
        resp = self.client.post(
            self.path,
            {
                "grant_type": "authorization_code",
                "redirect_uri": "https://example.com",
                "code": grant.code,
                "code_verifier": "wrong_verifier_that_does_not_match_challenge",
                "client_id": self.application.client_id,
                "client_secret": self.client_secret,
            },
        )

        assert resp.status_code == 400
        data = json.loads(resp.content)
        assert data["error"] == "invalid_grant"

        # Grant should be immediately deleted (single-use per RFC 6749)
        assert not ApiGrant.objects.filter(id=grant.id).exists()

    def test_pkce_second_attempt_after_failure_rejected(self) -> None:
        """Test that authorization code cannot be reused after failed PKCE attempt."""
        code_challenge = "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
        code_verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"

        grant = ApiGrant.objects.create(
            user=self.user,
            application=self.application,
            redirect_uri="https://example.com",
            code_challenge=code_challenge,
            code_challenge_method="S256",
        )

        grant_code = grant.code

        # First attempt with wrong verifier
        resp = self.client.post(
            self.path,
            {
                "grant_type": "authorization_code",
                "redirect_uri": "https://example.com",
                "code": grant_code,
                "code_verifier": "wrong_verifier_that_does_not_match_challenge",
                "client_id": self.application.client_id,
                "client_secret": self.client_secret,
            },
        )

        assert resp.status_code == 400

        # Second attempt with correct verifier should fail (code already consumed)
        resp = self.client.post(
            self.path,
            {
                "grant_type": "authorization_code",
                "redirect_uri": "https://example.com",
                "code": grant_code,
                "code_verifier": code_verifier,
                "client_id": self.application.client_id,
                "client_secret": self.client_secret,
            },
        )

        assert resp.status_code == 400
        data = json.loads(resp.content)
        assert data["error"] == "invalid_grant"

    def test_failed_redirect_uri_invalidates_grant(self) -> None:
        """Test that invalid redirect_uri immediately invalidates the grant (RFC 6749 §10.5)."""
        grant = ApiGrant.objects.create(
            user=self.user,
            application=self.application,
            redirect_uri="https://example.com",
        )

        # Attempt with wrong redirect_uri
        resp = self.client.post(
            self.path,
            {
                "grant_type": "authorization_code",
                "redirect_uri": "https://evil.com",
                "code": grant.code,
                "client_id": self.application.client_id,
                "client_secret": self.client_secret,
            },
        )

        assert resp.status_code == 400
        data = json.loads(resp.content)
        assert data["error"] == "invalid_grant"

        # Grant should be immediately deleted
        assert not ApiGrant.objects.filter(id=grant.id).exists()

    def test_pkce_verifier_too_long(self) -> None:
        """Test that code_verifier longer than 128 chars is rejected.

        Per RFC 7636 §4.1, code_verifier must be 43-128 characters.
        """
        code_challenge = "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"

        grant = ApiGrant.objects.create(
            user=self.user,
            application=self.application,
            redirect_uri="https://example.com",
            code_challenge=code_challenge,
            code_challenge_method="S256",
        )

        # Generate a 129-character verifier (exceeds max of 128)
        invalid_verifier = "a" * 129

        resp = self.client.post(
            self.path,
            {
                "grant_type": "authorization_code",
                "redirect_uri": "https://example.com",
                "code": grant.code,
                "code_verifier": invalid_verifier,
                "client_id": self.application.client_id,
                "client_secret": self.client_secret,
            },
        )

        assert resp.status_code == 400
        data = json.loads(resp.content)
        assert data["error"] == "invalid_grant"

        # Grant should be immediately deleted on validation failure
        assert not ApiGrant.objects.filter(id=grant.id).exists()


@control_silo_test
class OAuthTokenPublicClientAuthCodeTest(TestCase):
    """Tests for public client authorization_code flow.

    Public clients (RFC 6749 §2.1) cannot securely store client_secret,
    so they must use PKCE (RFC 7636) for the authorization_code flow.
    """

    @cached_property
    def path(self) -> str:
        return "/oauth/token/"

    def setUp(self) -> None:
        super().setUp()
        # Create a public client (no client_secret)
        self.public_application = ApiApplication.objects.create(
            owner=self.user,
            redirect_uris="https://example.com",
            client_secret=None,  # Public client
        )
        assert self.public_application.is_public is True

    def test_public_client_authorization_code_with_pkce_succeeds(self) -> None:
        """Public client can use authorization_code with PKCE."""
        code_verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
        code_challenge = "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"

        grant = ApiGrant.objects.create(
            user=self.user,
            application=self.public_application,
            redirect_uri="https://example.com",
            code_challenge=code_challenge,
            code_challenge_method="S256",
        )

        resp = self.client.post(
            self.path,
            {
                "grant_type": "authorization_code",
                "redirect_uri": "https://example.com",
                "code": grant.code,
                "code_verifier": code_verifier,
                "client_id": self.public_application.client_id,
                # No client_secret - public client
            },
        )

        assert resp.status_code == 200
        data = json.loads(resp.content)
        assert "access_token" in data
        assert data["token_type"] == "Bearer"

    def test_public_client_authorization_code_without_pkce_succeeds(self) -> None:
        """Public client can use authorization_code without PKCE (currently allowed).

        NOTE: RFC 9700 (OAuth 2.0 Security BCP) recommends that public clients
        SHOULD use PKCE for authorization_code flow. However, this is currently
        not enforced to maintain backward compatibility. The PKCE requirement
        is enforced at the authorization endpoint level (during grant creation),
        not at the token endpoint level.

        Future enhancement: Consider requiring PKCE for public clients at the
        authorization endpoint (when creating the grant).
        """
        # Create grant without PKCE challenge
        grant = ApiGrant.objects.create(
            user=self.user,
            application=self.public_application,
            redirect_uri="https://example.com",
            # No code_challenge - no PKCE
        )

        resp = self.client.post(
            self.path,
            {
                "grant_type": "authorization_code",
                "redirect_uri": "https://example.com",
                "code": grant.code,
                "client_id": self.public_application.client_id,
                # No client_secret - public client
                # No code_verifier - no PKCE
            },
        )

        # Currently succeeds - PKCE is optional for backward compatibility
        assert resp.status_code == 200
        data = json.loads(resp.content)
        assert "access_token" in data

    def test_public_client_with_wrong_secret_fails(self) -> None:
        """Providing a wrong secret for a public client should fail.

        Public clients (created with client_secret=None) have no secret, so any
        provided secret will not match and authentication should fail.
        """
        code_verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
        code_challenge = "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"

        grant = ApiGrant.objects.create(
            user=self.user,
            application=self.public_application,
            redirect_uri="https://example.com",
            code_challenge=code_challenge,
            code_challenge_method="S256",
        )

        resp = self.client.post(
            self.path,
            {
                "grant_type": "authorization_code",
                "redirect_uri": "https://example.com",
                "code": grant.code,
                "code_verifier": code_verifier,
                "client_id": self.public_application.client_id,
                "client_secret": "some_random_secret",
            },
        )

        assert resp.status_code == 401
        data = json.loads(resp.content)
        assert data["error"] == "invalid_client"


@control_silo_test
class OAuthTokenDeviceCodeTest(TestCase):
    """Tests for device code grant type (RFC 8628 §3.4/§3.5)."""

    @cached_property
    def path(self) -> str:
        return "/oauth/token/"

    def setUp(self) -> None:
        super().setUp()
        from sentry.models.apidevicecode import ApiDeviceCode, DeviceCodeStatus

        self.application = ApiApplication.objects.create(
            owner=self.user, redirect_uris="https://example.com"
        )
        self.client_secret = self.application.client_secret
        self.device_code = ApiDeviceCode.objects.create(
            application=self.application,
            scope_list=["project:read"],
        )
        self.DeviceCodeStatus = DeviceCodeStatus

    def test_missing_device_code(self) -> None:
        """Missing device_code should return invalid_request."""
        resp = self.client.post(
            self.path,
            {
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                "client_id": self.application.client_id,
                "client_secret": self.client_secret,
            },
        )
        assert resp.status_code == 400
        assert json.loads(resp.content) == {"error": "invalid_request"}

    def test_invalid_device_code(self) -> None:
        """Invalid device_code should return invalid_grant."""
        resp = self.client.post(
            self.path,
            {
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                "device_code": "invalid",
                "client_id": self.application.client_id,
                "client_secret": self.client_secret,
            },
        )
        assert resp.status_code == 400
        assert json.loads(resp.content) == {"error": "invalid_grant"}

    def test_authorization_pending(self) -> None:
        """Pending device code should return authorization_pending."""
        assert self.device_code.status == self.DeviceCodeStatus.PENDING

        resp = self.client.post(
            self.path,
            {
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                "device_code": self.device_code.device_code,
                "client_id": self.application.client_id,
                "client_secret": self.client_secret,
            },
        )
        assert resp.status_code == 400
        assert json.loads(resp.content) == {"error": "authorization_pending"}

        # Device code should still exist
        assert ApiDeviceCode.objects.filter(id=self.device_code.id).exists()

    def test_access_denied(self) -> None:
        """Denied device code should return access_denied and delete the code."""
        self.device_code.status = self.DeviceCodeStatus.DENIED
        self.device_code.save()

        resp = self.client.post(
            self.path,
            {
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                "device_code": self.device_code.device_code,
                "client_id": self.application.client_id,
                "client_secret": self.client_secret,
            },
        )
        assert resp.status_code == 400
        assert json.loads(resp.content) == {"error": "access_denied"}

        # Device code should be deleted
        assert not ApiDeviceCode.objects.filter(id=self.device_code.id).exists()

    def test_expired_token(self) -> None:
        """Expired device code should return expired_token and delete the code."""
        from datetime import timedelta

        self.device_code.expires_at = timezone.now() - timedelta(minutes=1)
        self.device_code.save()

        resp = self.client.post(
            self.path,
            {
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                "device_code": self.device_code.device_code,
                "client_id": self.application.client_id,
                "client_secret": self.client_secret,
            },
        )
        assert resp.status_code == 400
        assert json.loads(resp.content) == {"error": "expired_token"}

        # Device code should be deleted
        assert not ApiDeviceCode.objects.filter(id=self.device_code.id).exists()

    def test_success_approved(self) -> None:
        """Approved device code should return access token and delete the code."""
        from sentry.models.apidevicecode import ApiDeviceCode

        self.device_code.status = self.DeviceCodeStatus.APPROVED
        self.device_code.user = self.user
        self.device_code.save()

        resp = self.client.post(
            self.path,
            {
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                "device_code": self.device_code.device_code,
                "client_id": self.application.client_id,
                "client_secret": self.client_secret,
            },
        )
        assert resp.status_code == 200

        data = json.loads(resp.content)
        assert "access_token" in data
        assert data["token_type"] == "Bearer"
        assert "expires_in" in data
        assert data["scope"] == "project:read"
        assert data["user"]["id"] == str(self.user.id)

        # Device code should be deleted
        assert not ApiDeviceCode.objects.filter(id=self.device_code.id).exists()

        # Token should be created
        token = ApiToken.objects.get(token=data["access_token"])
        assert token.user == self.user
        assert token.application == self.application

    def test_device_code_revoked_during_exchange(self) -> None:
        self.device_code.update(status=DeviceCodeStatus.APPROVED, user=self.user)

        def revoke_before_second_result() -> Iterator[bool]:
            yield False
            with outbox_context(transaction.atomic(router.db_for_write(ApiToken)), flush=False):
                revoke_authorization(
                    self.user.id, self.application.id, scoping_organization_id=None
                )
            yield False

        # The second expiry check is the last one before the token is issued.
        with patch.object(ApiDeviceCode, "is_expired", side_effect=revoke_before_second_result()):
            resp = self.client.post(
                self.path,
                {
                    "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                    "device_code": self.device_code.device_code,
                    "client_id": self.application.client_id,
                    "client_secret": self.client_secret,
                },
            )

        assert resp.status_code == 400
        assert resp.json() == {"error": "invalid_grant"}
        assert not ApiToken.objects.filter(application=self.application).exists()

    def test_outbox_flush_failure_returns_token(self) -> None:
        """A failed replication flush still returns the committed token."""
        self.device_code.status = self.DeviceCodeStatus.APPROVED
        self.device_code.user = self.user
        self.device_code.save()

        with patch.object(
            ApiToken, "handle_async_replication", side_effect=Exception("replication failed")
        ) as mock_replication:
            resp = self.client.post(
                self.path,
                {
                    "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                    "device_code": self.device_code.device_code,
                    "client_id": self.application.client_id,
                    "client_secret": self.client_secret,
                },
            )

        mock_replication.assert_called()
        assert resp.status_code == 200
        data = json.loads(resp.content)
        token = ApiToken.objects.get(token=data["access_token"])
        assert not ApiDeviceCode.objects.filter(id=self.device_code.id).exists()
        assert ControlOutbox.objects.filter(
            category=OutboxCategory.API_TOKEN_UPDATE, object_identifier=token.id
        ).exists()

        # At this point, the token change has been committed, but the outbox
        # has not been processed, so there should be no replica.
        with assume_test_silo_mode(SiloMode.CELL):
            assert not ApiTokenReplica.objects.filter(apitoken_id=token.id).exists()

        with outbox_runner():
            pass

        with assume_test_silo_mode(SiloMode.CELL):
            assert ApiTokenReplica.objects.filter(apitoken_id=token.id).exists()

    def test_success_with_organization(self) -> None:
        """Approved device code with org should include organization_id."""
        organization = self.create_organization(owner=self.user)

        self.device_code.status = self.DeviceCodeStatus.APPROVED
        self.device_code.user = self.user
        self.device_code.organization_id = organization.id
        self.device_code.save()

        resp = self.client.post(
            self.path,
            {
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                "device_code": self.device_code.device_code,
                "client_id": self.application.client_id,
                "client_secret": self.client_secret,
            },
        )
        assert resp.status_code == 200

        data = json.loads(resp.content)
        assert data["organization_id"] == str(organization.id)

    def test_wrong_application(self) -> None:
        """Device code for different application should return invalid_grant."""
        other_app = ApiApplication.objects.create(
            owner=self.user, redirect_uris="https://other.com"
        )

        resp = self.client.post(
            self.path,
            {
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                "device_code": self.device_code.device_code,
                "client_id": other_app.client_id,
                "client_secret": other_app.client_secret,
            },
        )
        assert resp.status_code == 400
        assert json.loads(resp.content) == {"error": "invalid_grant"}

    def test_slow_down(self) -> None:
        """Polling too fast should return slow_down error."""
        from unittest.mock import patch

        # First request should succeed (returns authorization_pending)
        resp = self.client.post(
            self.path,
            {
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                "device_code": self.device_code.device_code,
                "client_id": self.application.client_id,
                "client_secret": self.client_secret,
            },
        )
        assert resp.status_code == 400
        assert json.loads(resp.content) == {"error": "authorization_pending"}

        # Second request within the rate limit window should return slow_down
        with patch("sentry.ratelimits.backend.is_limited", return_value=True):
            resp = self.client.post(
                self.path,
                {
                    "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                    "device_code": self.device_code.device_code,
                    "client_id": self.application.client_id,
                    "client_secret": self.client_secret,
                },
            )
            assert resp.status_code == 400
            assert json.loads(resp.content) == {"error": "slow_down"}

    def test_success_returns_refresh_token(self) -> None:
        """Approved device code should return refresh_token for token renewal.

        Per RFC 6749 §5.1, refresh_token is OPTIONAL but RECOMMENDED for
        headless clients that cannot easily re-authenticate interactively.
        """
        self.device_code.status = self.DeviceCodeStatus.APPROVED
        self.device_code.user = self.user
        self.device_code.save()

        resp = self.client.post(
            self.path,
            {
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                "device_code": self.device_code.device_code,
                "client_id": self.application.client_id,
                "client_secret": self.client_secret,
            },
        )
        assert resp.status_code == 200

        data = json.loads(resp.content)
        assert "refresh_token" in data
        assert data["refresh_token"]

        # Verify the refresh_token can be used
        token = ApiToken.objects.get(token=data["access_token"])
        assert token.refresh_token == data["refresh_token"]

    def test_inactive_application_rejects_device_code_grant(self) -> None:
        """Inactive applications cannot exchange approved device codes for tokens.

        This prevents tokens from being issued after an application is disabled
        (e.g., for security reasons) even if the device code was approved while
        the application was still active.
        """
        from sentry.models.apiapplication import ApiApplicationStatus

        self.device_code.status = self.DeviceCodeStatus.APPROVED
        self.device_code.user = self.user
        self.device_code.save()

        # Deactivate the application after approval
        self.application.status = ApiApplicationStatus.inactive
        self.application.save()

        resp = self.client.post(
            self.path,
            {
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                "device_code": self.device_code.device_code,
                "client_id": self.application.client_id,
                "client_secret": self.client_secret,
            },
        )

        # Per RFC 6749 §5.2, invalid_grant when grant is "revoked"
        assert resp.status_code == 400
        assert json.loads(resp.content) == {"error": "invalid_grant"}

        # Device code should be deleted
        assert not ApiDeviceCode.objects.filter(id=self.device_code.id).exists()

        # No token should be created
        assert not ApiToken.objects.filter(application=self.application, user=self.user).exists()

    def test_public_client_success(self) -> None:
        """Public clients (without client_secret) should be able to exchange device codes.

        Per RFC 8628 §5.6, device clients are generally public clients that cannot
        securely store credentials. They should be able to authenticate with just
        client_id.
        """
        # Create a public application (no client_secret)
        public_app = ApiApplication.objects.create(
            owner=self.user,
            redirect_uris="http://example.com",
            client_secret=None,  # Public client
        )
        public_device_code = ApiDeviceCode.objects.create(
            application=public_app,
            user_code="ABCD-1234",
            scope_list=["project:read"],
            status=self.DeviceCodeStatus.APPROVED,
            user=self.user,
        )

        # Request without client_secret (public client)
        resp = self.client.post(
            self.path,
            {
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                "device_code": public_device_code.device_code,
                "client_id": public_app.client_id,
                # No client_secret - this is a public client
            },
        )
        assert resp.status_code == 200

        data = json.loads(resp.content)
        assert "access_token" in data
        assert data["token_type"] == "Bearer"
        assert data["scope"] == "project:read"
        assert data["user"]["id"] == str(self.user.id)

        # Device code should be deleted
        assert not ApiDeviceCode.objects.filter(id=public_device_code.id).exists()

        # Token should be created
        token = ApiToken.objects.get(token=data["access_token"])
        assert token.user == self.user
        assert token.application == public_app

    def test_public_client_invalid_client_id(self) -> None:
        """Public clients with invalid client_id should return invalid_client."""
        self.device_code.status = self.DeviceCodeStatus.APPROVED
        self.device_code.user = self.user
        self.device_code.save()

        resp = self.client.post(
            self.path,
            {
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                "device_code": self.device_code.device_code,
                "client_id": "nonexistent_client_id",
                # No client_secret - public client
            },
        )
        assert resp.status_code == 401
        assert json.loads(resp.content) == {"error": "invalid_client"}

    def test_public_client_missing_client_id(self) -> None:
        """Device flow without client_id should return invalid_client."""
        resp = self.client.post(
            self.path,
            {
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                "device_code": self.device_code.device_code,
                # No client_id or client_secret
            },
        )
        assert resp.status_code == 401
        assert json.loads(resp.content) == {"error": "invalid_client"}

    def test_public_client_authorization_pending(self) -> None:
        """Public client polling pending device code should return authorization_pending."""
        # Create a public application (no client_secret)
        public_app = ApiApplication.objects.create(
            owner=self.user,
            redirect_uris="http://example.com",
            client_secret=None,  # Public client
        )
        public_device_code = ApiDeviceCode.objects.create(
            application=public_app,
            user_code="PEND-1234",
            scope_list=["project:read"],
            status=self.DeviceCodeStatus.PENDING,  # Pending status
        )

        resp = self.client.post(
            self.path,
            {
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                "device_code": public_device_code.device_code,
                "client_id": public_app.client_id,
                # No client_secret - public client
            },
        )
        assert resp.status_code == 400
        assert json.loads(resp.content) == {"error": "authorization_pending"}

        # Device code should still exist
        assert ApiDeviceCode.objects.filter(id=public_device_code.id).exists()

    def test_confidential_client_wrong_secret_rejected(self) -> None:
        """Device flow with wrong client_secret should be rejected.

        When a client provides client_secret, we should validate it even
        though device flow supports public clients. This allows confidential
        clients to use device flow with full credential validation.
        """
        self.device_code.status = self.DeviceCodeStatus.APPROVED
        self.device_code.user = self.user
        self.device_code.save()

        resp = self.client.post(
            self.path,
            {
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                "device_code": self.device_code.device_code,
                "client_id": self.application.client_id,
                "client_secret": "wrong_secret",
            },
        )
        assert resp.status_code == 401
        assert json.loads(resp.content) == {"error": "invalid_client"}


@control_silo_test
class OAuthTokenPublicClientRefreshTest(TestCase):
    """Tests for public client refresh token rotation.

    Public clients (CLIs, native apps) cannot securely store client_secret,
    so they use refresh token rotation instead of client authentication.
    Each refresh issues a new refresh token and deletes the old one.
    """

    @cached_property
    def path(self) -> str:
        return "/oauth/token/"

    def setUp(self) -> None:
        super().setUp()
        # Create a public client (no client_secret)
        self.public_application = ApiApplication.objects.create(
            owner=self.user,
            redirect_uris="https://example.com",
            client_secret=None,  # Public client
        )

        # Create a token for the public client
        self.token = ApiToken.objects.create(
            application=self.public_application,
            user=self.user,
        )
        # Store the original refresh token for tests
        self.original_refresh_token = self.token.refresh_token

    def test_public_client_can_refresh_without_secret(self) -> None:
        """Public clients should be able to refresh tokens without client_secret."""
        resp = self.client.post(
            self.path,
            {
                "grant_type": "refresh_token",
                "refresh_token": self.original_refresh_token,
                "client_id": self.public_application.client_id,
                # No client_secret - this is a public client
            },
        )
        assert resp.status_code == 200

        data = json.loads(resp.content)
        assert "access_token" in data
        assert "refresh_token" in data
        assert data["token_type"] == "Bearer"

    def test_refresh_rotation_issues_new_tokens(self) -> None:
        """Refresh should issue new access and refresh tokens (in-place update)."""
        old_token_id = self.token.id

        resp = self.client.post(
            self.path,
            {
                "grant_type": "refresh_token",
                "refresh_token": self.original_refresh_token,
                "client_id": self.public_application.client_id,
            },
        )
        assert resp.status_code == 200

        data = json.loads(resp.content)

        # New tokens should be different from original
        assert data["access_token"] != self.token.token
        assert data["refresh_token"] != self.original_refresh_token

        # Same token record is updated in-place (not deleted and recreated)
        assert ApiToken.objects.filter(id=old_token_id).exists()
        self.token.refresh_from_db()
        assert self.token.token == data["access_token"]
        assert self.token.refresh_token == data["refresh_token"]

    def _refresh(self, **extra: str) -> _MonkeyPatchedWSGIResponse:
        return self.client.post(
            self.path,
            {
                "grant_type": "refresh_token",
                "refresh_token": self.original_refresh_token,
                "client_id": self.public_application.client_id,
                **extra,
            },
        )

    @freeze_time("2026-01-01 12:00:00")
    def test_refresh_with_requested_expires_in(self) -> None:
        resp = self._refresh(expires_in="86400")

        assert resp.status_code == 200
        assert json.loads(resp.content)["expires_in"] == 86400
        self.token.refresh_from_db()
        assert self.token.expires_at == timezone.now() + timedelta(days=1)

    @freeze_time("2026-01-01 12:00:00")
    def test_refresh_caps_requested_expires_in_at_default(self) -> None:
        resp = self._refresh(expires_in=str(10**30))

        assert resp.status_code == 200
        assert json.loads(resp.content)["expires_in"] == 30 * 24 * 60 * 60

    def test_refresh_rejects_invalid_expires_in(self) -> None:
        for value in ("0", "-1", "soon"):
            resp = self._refresh(expires_in=value)

            assert resp.status_code == 400
            assert json.loads(resp.content)["error"] == "invalid_request"
        self.token.refresh_from_db()
        assert self.token.refresh_token == self.original_refresh_token

    def test_old_refresh_token_cannot_be_reused(self) -> None:
        """Using an already-rotated refresh token should fail."""
        # First refresh - should succeed
        resp1 = self.client.post(
            self.path,
            {
                "grant_type": "refresh_token",
                "refresh_token": self.original_refresh_token,
                "client_id": self.public_application.client_id,
            },
        )
        assert resp1.status_code == 200

        # Try to use the old refresh token again - should fail
        resp2 = self.client.post(
            self.path,
            {
                "grant_type": "refresh_token",
                "refresh_token": self.original_refresh_token,
                "client_id": self.public_application.client_id,
            },
        )
        assert resp2.status_code == 400
        assert json.loads(resp2.content) == {"error": "invalid_grant"}

    def test_confidential_client_refresh_requires_secret(self) -> None:
        """Confidential clients must still provide client_secret for refresh."""
        # Create a confidential client (has client_secret)
        confidential_app = ApiApplication.objects.create(
            owner=self.user,
            redirect_uris="https://example.com",
            # client_secret is auto-generated
        )
        token = ApiToken.objects.create(
            application=confidential_app,
            user=self.user,
        )

        # Try to refresh without secret - should fail
        resp = self.client.post(
            self.path,
            {
                "grant_type": "refresh_token",
                "refresh_token": token.refresh_token,
                "client_id": confidential_app.client_id,
                # Missing client_secret
            },
        )
        assert resp.status_code == 401
        assert json.loads(resp.content) == {"error": "invalid_client"}

    def test_confidential_client_refresh_with_secret_works(self) -> None:
        """Confidential clients can refresh with valid client_secret (existing behavior)."""
        # Create a confidential client
        confidential_app = ApiApplication.objects.create(
            owner=self.user,
            redirect_uris="https://example.com",
        )
        client_secret = confidential_app.client_secret
        token = ApiToken.objects.create(
            application=confidential_app,
            user=self.user,
        )
        original_refresh = token.refresh_token

        # Refresh with secret - should succeed
        resp = self.client.post(
            self.path,
            {
                "grant_type": "refresh_token",
                "refresh_token": original_refresh,
                "client_id": confidential_app.client_id,
                "client_secret": client_secret,
            },
        )
        assert resp.status_code == 200

        data = json.loads(resp.content)
        assert "access_token" in data
        # Confidential client uses in-place refresh, same token object
        token.refresh_from_db()
        assert token.token == data["access_token"]

    def test_confidential_client_refresh_with_wrong_secret_fails(self) -> None:
        """Confidential clients with incorrect client_secret should fail."""
        confidential_app = ApiApplication.objects.create(
            owner=self.user,
            redirect_uris="https://example.com",
        )
        token = ApiToken.objects.create(
            application=confidential_app,
            user=self.user,
        )

        resp = self.client.post(
            self.path,
            {
                "grant_type": "refresh_token",
                "refresh_token": token.refresh_token,
                "client_id": confidential_app.client_id,
                "client_secret": "wrong_secret",
            },
        )
        assert resp.status_code == 401
        assert json.loads(resp.content) == {"error": "invalid_client"}

    def test_confidential_client_refresh_with_empty_secret_fails(self) -> None:
        """Sending client_secret='' should NOT authenticate a confidential client.

        This tests that an empty string secret doesn't bypass authentication
        by being treated as "no secret provided" for a public client.
        """
        confidential_app = ApiApplication.objects.create(
            owner=self.user,
            redirect_uris="https://example.com",
        )
        token = ApiToken.objects.create(
            application=confidential_app,
            user=self.user,
        )

        resp = self.client.post(
            self.path,
            {
                "grant_type": "refresh_token",
                "refresh_token": token.refresh_token,
                "client_id": confidential_app.client_id,
                "client_secret": "",  # Empty string, not missing
            },
        )
        assert resp.status_code == 401
        assert json.loads(resp.content) == {"error": "invalid_client"}

    def test_confidential_client_refresh_rotates_in_place(self) -> None:
        """Confidential clients rotate tokens in-place (same DB record).

        Both confidential and public clients rotate refresh tokens, but:
        - Confidential: updates the same token record (in-place rotation)
        - Public: creates new token record, deletes old one

        This test verifies the confidential client behavior.
        """
        confidential_app = ApiApplication.objects.create(
            owner=self.user,
            redirect_uris="https://example.com",
        )
        client_secret = confidential_app.client_secret
        token = ApiToken.objects.create(
            application=confidential_app,
            user=self.user,
        )
        original_token_id = token.id
        original_refresh_token = token.refresh_token

        resp = self.client.post(
            self.path,
            {
                "grant_type": "refresh_token",
                "refresh_token": original_refresh_token,
                "client_id": confidential_app.client_id,
                "client_secret": client_secret,
            },
        )
        assert resp.status_code == 200

        data = json.loads(resp.content)

        # Same token object should still exist (in-place update)
        assert ApiToken.objects.filter(id=original_token_id).exists()

        # Refresh token IS rotated (new value)
        token.refresh_from_db()
        assert token.refresh_token != original_refresh_token
        assert token.refresh_token == data["refresh_token"]

        # Old refresh token can NOT be reused
        resp2 = self.client.post(
            self.path,
            {
                "grant_type": "refresh_token",
                "refresh_token": original_refresh_token,
                "client_id": confidential_app.client_id,
                "client_secret": client_secret,
            },
        )
        assert resp2.status_code == 400
        assert json.loads(resp2.content) == {"error": "invalid_grant"}

    def test_refresh_preserves_scopes(self) -> None:
        """Refreshed token should have the same scopes as the original."""
        self.token.scope_list = ["project:read", "org:read"]
        self.token.save()

        resp = self.client.post(
            self.path,
            {
                "grant_type": "refresh_token",
                "refresh_token": self.original_refresh_token,
                "client_id": self.public_application.client_id,
            },
        )
        assert resp.status_code == 200

        data = json.loads(resp.content)
        new_token = ApiToken.objects.get(token=data["access_token"])

        assert set(new_token.get_scopes()) == {"project:read", "org:read"}

    def test_refresh_preserves_organization_scope(self) -> None:
        """Refreshed token should have the same organization scope."""
        organization = self.create_organization(owner=self.user)
        self.token.scoping_organization_id = organization.id
        self.token.save()

        resp = self.client.post(
            self.path,
            {
                "grant_type": "refresh_token",
                "refresh_token": self.original_refresh_token,
                "client_id": self.public_application.client_id,
            },
        )
        assert resp.status_code == 200

        data = json.loads(resp.content)
        assert data["organization_id"] == str(organization.id)

        new_token = ApiToken.objects.get(token=data["access_token"])
        assert new_token.scoping_organization_id == organization.id

    def test_invalid_refresh_token_returns_error(self) -> None:
        """Invalid refresh token should return invalid_grant."""
        resp = self.client.post(
            self.path,
            {
                "grant_type": "refresh_token",
                "refresh_token": "invalid_token",
                "client_id": self.public_application.client_id,
            },
        )
        assert resp.status_code == 400
        assert json.loads(resp.content) == {"error": "invalid_grant"}

    def test_missing_refresh_token_returns_error(self) -> None:
        """Missing refresh_token should return invalid_request."""
        resp = self.client.post(
            self.path,
            {
                "grant_type": "refresh_token",
                "client_id": self.public_application.client_id,
            },
        )
        assert resp.status_code == 400
        assert json.loads(resp.content) == {"error": "invalid_request"}

    def test_scope_changes_not_supported(self) -> None:
        """Scope parameter on refresh is not supported."""
        resp = self.client.post(
            self.path,
            {
                "grant_type": "refresh_token",
                "refresh_token": self.original_refresh_token,
                "client_id": self.public_application.client_id,
                "scope": "project:write",  # Trying to change scope
            },
        )
        assert resp.status_code == 400
        assert json.loads(resp.content) == {"error": "invalid_request"}


@control_silo_test
class OAuthTokenSetupCodeTest(TestCase):
    """Tests for the setup_code grant type."""

    grant_type = "urn:sentry:params:oauth:grant-type:setup_code"

    @cached_property
    def path(self) -> str:
        return "/oauth/token/"

    def setUp(self) -> None:
        super().setUp()
        self.application = ApiApplication.objects.create(
            owner=self.user, redirect_uris="https://example.com", client_secret=None
        )
        self.enterContext(
            override_options({"oauth.setup-code.allowed-client-ids": [self.application.client_id]})
        )
        self.setup_code, self.code = ApiSetupCode.mint(
            application=self.application,
            user_id=self.user.id,
            scope_list=["project:read", "org:read"],
            organization_id=None,
        )

    def exchange(
        self, code: str | None = None, client_id: str | None = None
    ) -> _MonkeyPatchedWSGIResponse:
        data = {"grant_type": self.grant_type, "client_id": client_id or self.application.client_id}
        if code is not None:
            data["setup_code"] = code
        return self.client.post(self.path, data)

    @patch("sentry.analytics.record")
    def test_exchanges_code_for_token(self, mock_record: mock.MagicMock) -> None:
        resp = self.exchange(self.code)
        assert resp.status_code == 200
        data = json.loads(resp.content)
        token = ApiToken.objects.get(application=self.application)
        assert data["access_token"] == token.token
        assert data["refresh_token"] == token.refresh_token
        assert data["user"]["id"] == str(self.user.id)
        assert set(data["scope"].split()) == {"project:read", "org:read"}
        assert "organization_id" not in data
        assert token.user_id == self.user.id
        assert not ApiSetupCode.objects.exists()
        assert_analytics_events_recorded(
            mock_record,
            [
                OAuthSetupCodeRedeemedEvent(
                    user_id=self.user.id,
                    organization_id=None,
                    application_id=self.application.id,
                    setup_code_id=self.setup_code.id,
                    outcome="exchanged",
                )
            ],
        )

    def test_code_is_single_use(self) -> None:
        assert self.exchange(self.code).status_code == 200
        resp = self.exchange(self.code)
        assert resp.status_code == 400
        assert json.loads(resp.content) == {"error": "invalid_grant"}
        assert ApiToken.objects.filter(application=self.application).count() == 1

    @patch("sentry.analytics.record")
    def test_expired_code_is_rejected_and_consumed(self, mock_record: mock.MagicMock) -> None:
        self.setup_code.update(expires_at=timezone.now() - timedelta(seconds=1))
        resp = self.exchange(self.code)
        assert resp.status_code == 400
        assert json.loads(resp.content) == {"error": "invalid_grant"}
        assert not ApiSetupCode.objects.exists()
        assert not ApiToken.objects.filter(application=self.application).exists()
        assert_analytics_events_recorded(
            mock_record,
            [
                OAuthSetupCodeRedeemedEvent(
                    user_id=self.user.id,
                    organization_id=None,
                    application_id=self.application.id,
                    setup_code_id=self.setup_code.id,
                    outcome="expired",
                )
            ],
        )

    def test_organization_scoped_code(self) -> None:
        organization = self.create_organization(owner=self.user)
        _, code = ApiSetupCode.mint(
            application=self.application,
            user_id=self.user.id,
            scope_list=["project:read"],
            organization_id=organization.id,
        )
        resp = self.exchange(code)
        assert resp.status_code == 200
        assert json.loads(resp.content)["organization_id"] == str(organization.id)
        token = ApiToken.objects.get(application=self.application)
        assert token.scoping_organization_id == organization.id

    def test_revoked_code_is_rejected(self) -> None:
        ApiSetupCode.mint(
            application=self.application,
            user_id=self.user.id,
            scope_list=["project:read"],
            organization_id=None,
        )
        resp = self.exchange(self.code)
        assert resp.status_code == 400
        assert json.loads(resp.content) == {"error": "invalid_grant"}

    def test_one_code_per_user(self) -> None:
        with pytest.raises(IntegrityError), transaction.atomic(router.db_for_write(ApiSetupCode)):
            ApiSetupCode.objects.create(
                hashed_code="0" * 64,
                application=self.application,
                user_id=self.user.id,
                scope_list=["project:read"],
            )

    def test_mint_retries_on_concurrent_insert(self) -> None:
        real_create = ApiSetupCode.objects.create
        with mock.patch.object(
            ApiSetupCode.objects,
            "create",
            side_effect=[IntegrityError("sentry_apisetupcode_user_uniq"), mock.DEFAULT],
            wraps=real_create,
        ) as create:
            setup_code, code = ApiSetupCode.mint(
                application=self.application,
                user_id=self.user.id,
                scope_list=["project:read"],
                organization_id=None,
            )
        assert create.call_count == 2
        assert list(ApiSetupCode.objects.filter(user_id=self.user.id)) == [setup_code]
        assert self.exchange(code).status_code == 200

    def test_missing_setup_code(self) -> None:
        resp = self.exchange()
        assert resp.status_code == 400
        assert json.loads(resp.content) == {"error": "invalid_request"}

    @patch("sentry.analytics.record")
    def test_invalid_setup_code(self, mock_record: mock.MagicMock) -> None:
        resp = self.exchange("sntryc_invalid")
        assert resp.status_code == 400
        assert json.loads(resp.content) == {"error": "invalid_grant"}
        assert ApiSetupCode.objects.exists()
        assert_not_analytics_event(mock_record, OAuthSetupCodeRedeemedEvent)

    def test_wrong_application(self) -> None:
        other_application = ApiApplication.objects.create(
            owner=self.user, redirect_uris="https://example.com", client_secret=None
        )
        with override_options(
            {
                "oauth.setup-code.allowed-client-ids": [
                    self.application.client_id,
                    other_application.client_id,
                ]
            }
        ):
            resp = self.exchange(self.code, client_id=other_application.client_id)
        assert resp.status_code == 400
        assert json.loads(resp.content) == {"error": "invalid_grant"}
        assert ApiSetupCode.objects.exists()

    def test_application_not_allowlisted(self) -> None:
        with override_options({"oauth.setup-code.allowed-client-ids": []}):
            resp = self.exchange(self.code)
        assert resp.status_code == 400
        assert json.loads(resp.content) == {"error": "unauthorized_client"}
        assert not ApiToken.objects.filter(application=self.application).exists()

    def test_inactive_application_invalidates_code(self) -> None:
        self.application.update(status=ApiApplicationStatus.inactive)
        resp = self.exchange(self.code)
        assert resp.status_code == 400
        assert json.loads(resp.content) == {"error": "invalid_grant"}
        assert not ApiSetupCode.objects.exists()
