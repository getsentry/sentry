import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest import mock

import orjson
import pytest
from django.test import RequestFactory, override_settings
from django.urls import resolve
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.request import Request
from sentry_relay.auth import generate_key_pair

from sentry.api.authentication import (
    ClientIdSecretAuthentication,
    DSNAuthentication,
    HmacSignatureAuthentication,
    JWTClientSecretAuthentication,
    OrgAuthTokenAuthentication,
    RelayAuthentication,
    RpcSignatureAuthentication,
    ServiceAccountTokenAuthentication,
    UserAuthTokenAuthentication,
    ViewerContextAuthentication,
    compare_service_signature,
)
from sentry.auth.principal import acting_user_id
from sentry.auth.services.auth import AuthenticatedToken
from sentry.auth.system import SystemToken, is_system_auth
from sentry.hybridcloud.models import ApiKeyReplica, ApiTokenReplica, OrgAuthTokenReplica
from sentry.hybridcloud.rpc.service import (
    RpcAuthenticationSetupException,
    generate_request_signature,
)
from sentry.models.apikey import is_api_key_auth
from sentry.models.apitoken import ApiToken, is_api_token_auth
from sentry.models.orgauthtoken import OrgAuthToken, is_org_auth_token_auth
from sentry.models.projectkey import ProjectKeyStatus
from sentry.models.relay import Relay
from sentry.sentry_apps.token_exchange.util import GrantTypes
from sentry.service_accounts.auth import is_service_account_auth
from sentry.service_accounts.models import ServiceAccountToken
from sentry.service_accounts.principal import ServiceAccountPrincipal
from sentry.service_accounts.tokens import SERVICE_ACCOUNT_TOKEN_PREFIX, stored_token_fields
from sentry.service_accounts.tokens import generate_token as generate_service_account_token
from sentry.silo.base import SiloMode
from sentry.testutils.auth import generate_service_request_signature
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.pytest.fixtures import django_db_all
from sentry.testutils.requests import drf_request_from_request
from sentry.testutils.silo import assume_test_silo_mode, control_silo_test, no_silo_test
from sentry.types.token import AuthTokenType
from sentry.utils import jwt
from sentry.utils.security.orgauthtoken_token import hash_token
from sentry.viewer_context import (
    Actor,
    ActorType,
    ViewerContext,
    encode_viewer_context,
)


def _drf_request(data: dict[str, str] | None = None, path: str = "/example") -> Request:
    req = RequestFactory().post(path, data, format="json")

    # Set resolver_match for paths that match real URL patterns
    if path != "/example":
        req.resolver_match = resolve(path)

    return drf_request_from_request(req)


@control_silo_test
class TestClientIdSecretAuthentication(TestCase):
    def setUp(self) -> None:
        super().setUp()

        self.auth = ClientIdSecretAuthentication()
        self.org = self.create_organization(owner=self.user)

        self.sentry_app = self.create_sentry_app(name="foo", organization=self.org)

        api_app = self.sentry_app.application
        assert api_app is not None
        assert api_app.client_secret is not None
        self.api_app = api_app
        self.client_secret = api_app.client_secret

    def test_authenticate(self) -> None:
        request = _drf_request(
            {
                "client_id": self.api_app.client_id,
                "client_secret": self.client_secret,
            }
        )

        auth_result = self.auth.authenticate(request)
        assert auth_result is not None
        user, _ = auth_result

        assert user.id == self.sentry_app.proxy_user_id

    def test_without_json_body(self) -> None:
        request = _drf_request()

        with pytest.raises(AuthenticationFailed):
            self.auth.authenticate(request)

    def test_missing_client_id(self) -> None:
        request = _drf_request({"client_secret": self.client_secret})

        with pytest.raises(AuthenticationFailed):
            self.auth.authenticate(request)

    def test_missing_client_secret(self) -> None:
        request = _drf_request({"client_id": self.api_app.client_id})

        with pytest.raises(AuthenticationFailed):
            self.auth.authenticate(request)

    def test_incorrect_client_id(self) -> None:
        request = _drf_request(
            {
                "client_id": "notit",
                "client_secret": self.client_secret,
            }
        )

        with pytest.raises(AuthenticationFailed):
            self.auth.authenticate(request)

    def test_incorrect_client_secret(self) -> None:
        request = _drf_request(
            {
                "client_id": self.api_app.client_id,
                "client_secret": "notit",
            }
        )

        with pytest.raises(AuthenticationFailed):
            self.auth.authenticate(request)


@control_silo_test
class TestJWTClientSecretAuthentication(TestCase):
    def setUp(self) -> None:
        super().setUp()

        self.auth = JWTClientSecretAuthentication()
        self.org = self.create_organization(owner=self.user)
        self.sentry_app = self.create_sentry_app(name="foo", organization=self.org)
        self.installation = self.create_sentry_app_installation(
            organization=self.org, slug=self.sentry_app.slug, user=self.user
        )
        api_app = self.sentry_app.application
        assert api_app is not None
        assert api_app.client_secret is not None
        self.api_app = api_app
        self.client_secret = api_app.client_secret

    def _create_jwt(self, client_id: str, exp: datetime | None = None) -> str:
        """Helper to create a JWT token"""
        if exp is None:
            exp = datetime.now() + timedelta(minutes=1)

        payload = {
            "iss": client_id,  # Issuer
            "sub": client_id,  # Subject
            "iat": int(datetime.now(UTC).timestamp()),  # Issued at
            "exp": int(exp.timestamp()),  # Expiration
            "jti": str(uuid.uuid4()),  # JWT ID (unique identifier)
        }
        return jwt.encode(payload, self.client_secret, algorithm="HS256")

    def test_authenticate(self) -> None:
        token = self._create_jwt(self.api_app.client_id)
        path = f"/api/0/sentry-app-installations/{self.installation.uuid}/authorizations/"
        request = _drf_request({"grant_type": GrantTypes.CLIENT_SECRET_JWT}, path=path)
        request.META["HTTP_AUTHORIZATION"] = f"Bearer {token}"

        auth_result = self.auth.authenticate(request)
        assert auth_result is not None
        user, _ = auth_result
        assert user.id == self.sentry_app.proxy_user_id

    def test_missing_installation(self) -> None:
        token = self._create_jwt(self.api_app.client_id)
        fake_uuid = uuid.uuid4()
        path = f"/api/0/sentry-app-installations/{fake_uuid}/authorizations/"
        request = _drf_request({"grant_type": GrantTypes.CLIENT_SECRET_JWT}, path=path)
        request.META["HTTP_AUTHORIZATION"] = f"Bearer {token}"

        with pytest.raises(AuthenticationFailed, match="Installation not found"):
            self.auth.authenticate(request)

    def test_invalid_client_id(self) -> None:
        token = self._create_jwt("wrong-client-id")
        path = f"/api/0/sentry-app-installations/{self.installation.uuid}/authorizations/"
        request = _drf_request({"grant_type": GrantTypes.CLIENT_SECRET_JWT}, path=path)
        request.META["HTTP_AUTHORIZATION"] = f"Bearer {token}"

        with pytest.raises(AuthenticationFailed, match="JWT is not valid for this application"):
            self.auth.authenticate(request)

    def test_expired_token(self) -> None:
        expired_time = datetime.now() - timedelta(hours=1)
        token = self._create_jwt(self.api_app.client_id, exp=expired_time)
        path = f"/api/0/sentry-app-installations/{self.installation.uuid}/authorizations/"
        request = _drf_request({"grant_type": GrantTypes.CLIENT_SECRET_JWT}, path=path)
        request.META["HTTP_AUTHORIZATION"] = f"Bearer {token}"

        with pytest.raises(AuthenticationFailed, match="Could not validate JWT"):
            self.auth.authenticate(request)

    def test_missing_expiration(self) -> None:
        token = jwt.encode(
            {
                "iss": self.api_app.client_id,
                "sub": self.api_app.client_id,
                "iat": int(datetime.now(UTC).timestamp()),
                "jti": str(uuid.uuid4()),
            },
            self.client_secret,
            algorithm="HS256",
        )
        path = f"/api/0/sentry-app-installations/{self.installation.uuid}/authorizations/"
        request = _drf_request({"grant_type": GrantTypes.CLIENT_SECRET_JWT}, path=path)
        request.META["HTTP_AUTHORIZATION"] = f"Bearer {token}"

        with (
            mock.patch("sentry.api.authentication.logger") as mock_logger,
            pytest.raises(AuthenticationFailed, match="Could not validate JWT"),
        ):
            self.auth.authenticate(request)

        mock_logger.warning.assert_called_once()
        assert (
            mock_logger.warning.call_args.args[0] == "client_secret_jwt_auth.missing_required_claim"
        )
        assert mock_logger.warning.call_args.kwargs["extra"]["claim"] == "exp"

    def test_expiration_too_far_in_future(self) -> None:
        token = self._create_jwt(self.api_app.client_id, exp=datetime.now() + timedelta(minutes=10))
        path = f"/api/0/sentry-app-installations/{self.installation.uuid}/authorizations/"
        request = _drf_request({"grant_type": GrantTypes.CLIENT_SECRET_JWT}, path=path)
        request.META["HTTP_AUTHORIZATION"] = f"Bearer {token}"

        with (
            mock.patch("sentry.api.authentication.logger") as mock_logger,
            pytest.raises(AuthenticationFailed, match="JWT expiration is too far in the future"),
        ):
            self.auth.authenticate(request)

        mock_logger.warning.assert_called_once()
        assert (
            mock_logger.warning.call_args.args[0] == "client_secret_jwt_auth.exp_too_far_in_future"
        )
        assert (
            mock_logger.warning.call_args.kwargs["extra"]["installation_id"] == self.installation.id
        )

    def test_missing_authorization_header(self) -> None:
        path = f"/api/0/sentry-app-installations/{self.installation.uuid}/authorizations/"
        request = _drf_request({"grant_type": GrantTypes.CLIENT_SECRET_JWT}, path=path)

        with pytest.raises(AuthenticationFailed, match="Header is in invalid form"):
            self.auth.authenticate(request)

    def test_invalid_bearer_format(self) -> None:
        token = self._create_jwt(self.api_app.client_id)
        path = f"/api/0/sentry-app-installations/{self.installation.uuid}/authorizations/"
        request = _drf_request({"grant_type": GrantTypes.CLIENT_SECRET_JWT}, path=path)
        request.META["HTTP_AUTHORIZATION"] = f"Token {token}"  # Wrong scheme

        with pytest.raises(AuthenticationFailed, match="Bearer not present in token"):
            self.auth.authenticate(request)

    def test_malformed_jwt(self) -> None:
        path = f"/api/0/sentry-app-installations/{self.installation.uuid}/authorizations/"
        request = _drf_request({"grant_type": GrantTypes.CLIENT_SECRET_JWT}, path=path)
        request.META["HTTP_AUTHORIZATION"] = "Bearer invalid.jwt.token"

        with pytest.raises(AuthenticationFailed, match="Could not validate JWT"):
            self.auth.authenticate(request)

    def test_no_request_data(self) -> None:
        token = self._create_jwt(self.api_app.client_id)
        path = f"/api/0/sentry-app-installations/{self.installation.uuid}/authorizations/"
        request = _drf_request(path=path)  # No data
        request.META["HTTP_AUTHORIZATION"] = f"Bearer {token}"

        with pytest.raises(AuthenticationFailed, match="Invalid request"):
            self.auth.authenticate(request)

    def test_jwt_cannot_be_used_twice(self) -> None:
        # Test that the same JWT token cannot be used twice
        token = self._create_jwt(self.api_app.client_id)
        path = f"/api/0/sentry-app-installations/{self.installation.uuid}/authorizations/"
        request = _drf_request({"grant_type": GrantTypes.CLIENT_SECRET_JWT}, path=path)
        request.META["HTTP_AUTHORIZATION"] = f"Bearer {token}"

        # First request should succeed
        auth_result = self.auth.authenticate(request)
        assert auth_result is not None
        user, _ = auth_result
        assert user.id == self.sentry_app.proxy_user_id

        # Second request with the same token should fail due to cache
        request2 = _drf_request({"grant_type": GrantTypes.CLIENT_SECRET_JWT}, path=path)
        request2.META["HTTP_AUTHORIZATION"] = f"Bearer {token}"

        with (
            mock.patch("sentry.api.authentication.logger") as mock_logger,
            pytest.raises(AuthenticationFailed, match="JWT has already been used"),
        ):
            self.auth.authenticate(request2)

        mock_logger.warning.assert_called_once()
        assert mock_logger.warning.call_args.args[0] == "client_secret_jwt_auth.jti_reused"

    def test_jwt_cannot_be_used_for_another_installation(self) -> None:
        other_org = self.create_organization(owner=self.user)
        other_installation = self.create_sentry_app_installation(
            organization=other_org, slug=self.sentry_app.slug, user=self.user
        )
        token = self._create_jwt(self.api_app.client_id)

        path = f"/api/0/sentry-app-installations/{self.installation.uuid}/authorizations/"
        request = _drf_request({"grant_type": GrantTypes.CLIENT_SECRET_JWT}, path=path)
        request.META["HTTP_AUTHORIZATION"] = f"Bearer {token}"
        auth_result = self.auth.authenticate(request)
        assert auth_result is not None
        user, _ = auth_result
        assert user.id == self.sentry_app.proxy_user_id

        other_path = f"/api/0/sentry-app-installations/{other_installation.uuid}/authorizations/"
        request2 = _drf_request({"grant_type": GrantTypes.CLIENT_SECRET_JWT}, path=other_path)
        request2.META["HTTP_AUTHORIZATION"] = f"Bearer {token}"
        with pytest.raises(AuthenticationFailed, match="JWT has already been used"):
            self.auth.authenticate(request2)

    def test_jwt_cannot_be_used_twice_before_expiration(self) -> None:
        now = datetime.now(UTC)
        path = f"/api/0/sentry-app-installations/{self.installation.uuid}/authorizations/"
        with freeze_time(now):
            token = self._create_jwt(self.api_app.client_id, exp=now + timedelta(minutes=4))
            request = _drf_request({"grant_type": GrantTypes.CLIENT_SECRET_JWT}, path=path)
            request.META["HTTP_AUTHORIZATION"] = f"Bearer {token}"
            auth_result = self.auth.authenticate(request)
            assert auth_result is not None
            user, _ = auth_result
            assert user.id == self.sentry_app.proxy_user_id

        with freeze_time(now + timedelta(minutes=2)):
            request2 = _drf_request({"grant_type": GrantTypes.CLIENT_SECRET_JWT}, path=path)
            request2.META["HTTP_AUTHORIZATION"] = f"Bearer {token}"
            with pytest.raises(AuthenticationFailed, match="JWT has already been used"):
                self.auth.authenticate(request2)


class TestDSNAuthentication(TestCase):
    def setUp(self) -> None:
        super().setUp()

        self.auth = DSNAuthentication()
        self.org = self.create_organization(owner=self.user)
        self.project = self.create_project(organization=self.org)
        self.project_key = self.create_project_key(project=self.project)

    def test_authenticate(self) -> None:
        request = _drf_request()
        request.META["HTTP_AUTHORIZATION"] = f"DSN {self.project_key.dsn_public}"

        result = self.auth.authenticate(request)
        assert result is not None

        user, auth = result
        assert user.is_anonymous
        assert auth == AuthenticatedToken.from_token(self.project_key)

    def test_inactive_key(self) -> None:
        self.project_key.update(status=ProjectKeyStatus.INACTIVE)
        request = _drf_request()
        request.META["HTTP_AUTHORIZATION"] = f"DSN {self.project_key.dsn_public}"

        with pytest.raises(AuthenticationFailed):
            self.auth.authenticate(request)


@control_silo_test
class TestOrgAuthTokenAuthentication(TestCase):
    def setUp(self) -> None:
        super().setUp()

        self.auth = OrgAuthTokenAuthentication()
        self.org = self.create_organization(owner=self.user)

        self.token = "sntrys_abc123_xyz"
        self.org_auth_token = self.create_org_auth_token(
            name="Test Token 1",
            token_hashed=hash_token(self.token),
            organization_id=self.org.id,
            token_last_characters="xyz",
            scope_list=[],
            date_last_used=None,
        )

    def test_authenticate(self) -> None:
        request = _drf_request()
        request.META["HTTP_AUTHORIZATION"] = f"Bearer {self.token}"

        result = self.auth.authenticate(request)
        assert result is not None

        user, auth = result
        assert user.is_anonymous
        assert AuthenticatedToken.from_token(auth) == AuthenticatedToken.from_token(
            self.org_auth_token
        )

    def test_no_match(self) -> None:
        request = _drf_request()
        request.META["HTTP_AUTHORIZATION"] = "Bearer sntrys_abc"

        with pytest.raises(AuthenticationFailed):
            self.auth.authenticate(request)

    def test_inactive_key(self) -> None:
        self.org_auth_token.update(date_deactivated=datetime.now(UTC))
        request = _drf_request()
        request.META["HTTP_AUTHORIZATION"] = f"Bearer {self.token}"

        with pytest.raises(AuthenticationFailed):
            self.auth.authenticate(request)


@with_feature("organizations:service-accounts")
class TestServiceAccountTokenAuthentication(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.auth = ServiceAccountTokenAuthentication()
        self.service_account = self.create_service_account(
            organization=self.organization, scope_list=["org:read", "project:read", "event:read"]
        )
        self.token_str = generate_service_account_token(
            self.organization.slug, "https://test-region.sentry.io"
        )
        stored = stored_token_fields(self.token_str)
        with assume_test_silo_mode(SiloMode.CONTROL), outbox_runner():
            self.token = ServiceAccountToken.objects.create(
                service_account=self.service_account,
                organization_id=self.organization.id,
                name="ci",
                token_hashed=stored.token_hashed,
                token_last_characters=stored.token_last_characters,
                scope_list=["project:read", "event:read", "project:write"],
                created_by=self.user,
            )

    def request(self, path: str = "/example", token_str: str | None = None) -> Request:
        request = _drf_request(path=path)
        request.META["HTTP_AUTHORIZATION"] = f"Bearer {token_str or self.token_str}"
        return request

    def assert_fails_in_both_silos(self, request: Request) -> None:
        with pytest.raises(AuthenticationFailed):
            self.auth.authenticate(request)
        with assume_test_silo_mode(SiloMode.CONTROL, can_be_monolith=False):
            with pytest.raises(AuthenticationFailed):
                self.auth.authenticate(request)

    def update_in_control(self, obj: Any, **fields: Any) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL), outbox_runner():
            for name, value in fields.items():
                setattr(obj, name, value)
            obj.save()

    def assert_authenticates_as_account(self, scopes: list[str]) -> None:
        result = self.auth.authenticate(self.request())

        assert result is not None
        user, auth = result
        assert user == ServiceAccountPrincipal(
            service_account_id=self.service_account.id,
            organization_id=self.organization.id,
            name=self.service_account.name,
        )
        assert acting_user_id(user) is None
        assert is_service_account_auth(auth)
        assert auth.entity_id == self.service_account.id
        assert auth.organization_id == self.organization.id
        assert auth.scopes == scopes

    def test_authenticates_with_token_and_account_scopes(self) -> None:
        self.assert_authenticates_as_account(["event:read", "project:read"])

    def test_authenticates_in_control(self) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL, can_be_monolith=False):
            self.assert_authenticates_as_account(["event:read", "project:read"])

    def test_narrowing_the_account_narrows_the_token(self) -> None:
        self.update_in_control(self.service_account, scope_list=["project:read"])

        self.assert_authenticates_as_account(["project:read"])
        with assume_test_silo_mode(SiloMode.CONTROL, can_be_monolith=False):
            self.assert_authenticates_as_account(["project:read"])

    def test_accepts_only_service_account_tokens(self) -> None:
        assert self.auth.accepts_auth([b"Bearer", self.token_str.encode()])
        assert not self.auth.accepts_auth([b"Bearer", b"sntrys_abc123_xyz"])
        assert not self.auth.accepts_auth([b"Bearer", b"not-a-prefixed-token"])
        assert not self.auth.accepts_auth([b"Basic", self.token_str.encode()])
        assert not UserAuthTokenAuthentication().accepts_auth([b"Bearer", self.token_str.encode()])

    def test_unknown_token_fails(self) -> None:
        other_token = generate_service_account_token(
            self.organization.slug, "https://test-region.sentry.io"
        )
        self.assert_fails_in_both_silos(self.request(token_str=other_token))

    def test_revoked_token_fails(self) -> None:
        self.update_in_control(self.token, date_deactivated=datetime.now(UTC))
        self.assert_fails_in_both_silos(self.request())

    def test_expired_token_fails(self) -> None:
        self.update_in_control(self.token, date_expires=datetime.now(UTC) - timedelta(minutes=1))
        self.assert_fails_in_both_silos(self.request())

    def test_deleted_account_fails(self) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL), outbox_runner():
            assert self.service_account.deactivate()
        self.assert_fails_in_both_silos(self.request())

    def test_without_feature_fails(self) -> None:
        with with_feature({"organizations:service-accounts": False}):
            self.assert_fails_in_both_silos(self.request())

    def test_own_organization_url_authenticates(self) -> None:
        for org in (self.organization.slug, str(self.organization.id)):
            result = self.auth.authenticate(self.request(path=f"/api/0/organizations/{org}/"))
            assert result is not None

    def test_other_organization_url_fails(self) -> None:
        other_org = self.create_organization()
        self.assert_fails_in_both_silos(
            self.request(path=f"/api/0/organizations/{other_org.slug}/")
        )

    def date_last_used(self) -> datetime | None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.token.refresh_from_db()
        return self.token.date_last_used

    def test_records_last_use_in_cell(self) -> None:
        with (
            assume_test_silo_mode(SiloMode.CELL),
            freeze_time("2026-01-01 12:00:00"),
            outbox_runner(),
        ):
            assert self.auth.authenticate(self.request()) is not None

        assert self.date_last_used() == datetime(2026, 1, 1, 12, 0, tzinfo=UTC)

    def test_records_last_use_in_control(self) -> None:
        with (
            assume_test_silo_mode(SiloMode.CONTROL, can_be_monolith=False),
            freeze_time("2026-01-01 12:00:00"),
        ):
            assert self.auth.authenticate(self.request()) is not None

        assert self.date_last_used() == datetime(2026, 1, 1, 12, 0, tzinfo=UTC)

    def test_records_last_use_at_most_once_a_minute(self) -> None:
        start = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
        for offset in (0, 30):
            with freeze_time(start + timedelta(seconds=offset)), outbox_runner():
                self.auth.authenticate(self.request())
        assert self.date_last_used() == start

        with mock.patch("sentry.service_accounts.outbox.cache.get", return_value=None):
            with freeze_time(start + timedelta(minutes=2)), outbox_runner():
                self.auth.authenticate(self.request())
        assert self.date_last_used() == start + timedelta(minutes=2)

    def test_failed_authentication_records_no_use(self) -> None:
        self.update_in_control(self.token, date_deactivated=datetime.now(UTC))
        with outbox_runner():
            self.assert_fails_in_both_silos(self.request())

        assert self.date_last_used() is None


@control_silo_test
class TestTokenAuthentication(TestCase):
    def setUp(self) -> None:
        super().setUp()

        self.auth = UserAuthTokenAuthentication()
        self.org = self.create_organization(owner=self.user)
        self.api_token = ApiToken.objects.create(
            token_type=AuthTokenType.USER,
            user=self.user,
        )
        self.token = self.api_token.plaintext_token

    def test_authenticate(self) -> None:
        request = _drf_request()
        request.META["HTTP_AUTHORIZATION"] = f"Bearer {self.token}"

        result = self.auth.authenticate(request)
        assert result is not None

        user, auth = result
        assert user.is_anonymous is False
        assert user.id == self.user.id
        assert AuthenticatedToken.from_token(auth) == AuthenticatedToken.from_token(self.api_token)

    def test_no_match(self) -> None:
        request = _drf_request()
        request.META["HTTP_AUTHORIZATION"] = "Bearer abc"

        with pytest.raises(AuthenticationFailed):
            self.auth.authenticate(request)

    def test_skips_service_account_token(self) -> None:
        token_str = generate_service_account_token("test-org", "https://test-region.sentry.io")
        request = _drf_request()
        request.META["HTTP_AUTHORIZATION"] = f"Bearer {token_str}"

        assert not self.auth.accepts_auth([b"bearer", token_str.encode()])
        assert self.auth.authenticate(request) is None

    def test_authenticate_bearer_scheme_case_insensitive(self) -> None:
        """
        Allow lowercase 'bearer' scheme for input authorization header.
        """
        request = _drf_request()
        request.META["HTTP_AUTHORIZATION"] = f"bearer {self.token}"

        result = self.auth.authenticate(request)
        assert result is not None
        user, auth = result
        assert user.is_anonymous is False
        assert user.id == self.user.id
        assert AuthenticatedToken.from_token(auth) == AuthenticatedToken.from_token(self.api_token)

    def test_suspended_user_raises_authentication_failed(self) -> None:
        self.user.update(is_suspended=True)

        request = _drf_request()
        request.META["HTTP_AUTHORIZATION"] = f"Bearer {self.token}"
        request.META["REMOTE_ADDR"] = "10.0.0.1"

        with (
            mock.patch("sentry.api.authentication.logger") as mock_logger,
            mock.patch("sentry.api.authentication.record_suspended_user_rejection") as mock_metric,
        ):
            with pytest.raises(AuthenticationFailed) as exc_info:
                self.auth.authenticate(request)

        assert exc_info.value.detail == "User account is suspended"

        mock_logger.info.assert_any_call(
            "api.token.suspended-user",
            extra={
                "user_id": self.user.id,
                "token_id": self.api_token.id,
                "ip_address": "10.0.0.1",
            },
        )
        mock_metric.assert_called_once_with("token_auth")


@control_silo_test
class TestOrgScopedAppTokenAuthentication(TestCase):
    def setUp(self) -> None:
        super().setUp()

        self.auth = UserAuthTokenAuthentication()
        self.org = self.create_organization(owner=self.user)
        self.another_org = self.create_organization(owner=self.user)
        self.api_token = ApiToken.objects.create(
            token_type=AuthTokenType.USER,
            user=self.user,
            scoping_organization_id=self.org.id,
        )
        self.token = self.api_token.plaintext_token

    def test_authenticate_correct_org(self) -> None:
        request = _drf_request()
        request.META["HTTP_AUTHORIZATION"] = f"Bearer {self.token}"
        request.path_info = f"/api/0/organizations/{self.org.slug}/projects/"

        result = self.auth.authenticate(request)
        assert result is not None

        user, auth = result
        assert user.is_anonymous is False
        assert user.id == self.user.id
        assert AuthenticatedToken.from_token(auth) == AuthenticatedToken.from_token(self.api_token)

    def test_authenticate_incorrect_org(self) -> None:
        request = _drf_request()
        request.META["HTTP_AUTHORIZATION"] = f"Bearer {self.token}"
        request.path_info = f"/api/0/organizations/{self.another_org}/projects/"

        with pytest.raises(AuthenticationFailed):
            self.auth.authenticate(request)

    def test_authenticate_user_level_endpoints(self) -> None:
        request = _drf_request()
        request.META["HTTP_AUTHORIZATION"] = f"Bearer {self.token}"
        request.path_info = "/api/0/projects/"

        with pytest.raises(AuthenticationFailed):
            self.auth.authenticate(request)

    def test_authenticate_allowlist_endpoint(self) -> None:
        request = _drf_request()
        request.META["HTTP_AUTHORIZATION"] = f"Bearer {self.token}"
        request.path_info = "/api/0/organizations/"

        result = self.auth.authenticate(request)
        assert result is not None

        user, auth = result
        assert user.is_anonymous is False
        assert user.id == self.user.id
        assert AuthenticatedToken.from_token(auth) == AuthenticatedToken.from_token(self.api_token)

    def test_no_match(self) -> None:
        request = _drf_request()
        request.META["HTTP_AUTHORIZATION"] = "Bearer abc"
        request.path_info = f"/api/0/organizations/{self.another_org}/projects/"

        with pytest.raises(AuthenticationFailed):
            self.auth.authenticate(request)


@control_silo_test
@with_feature("organizations:service-accounts")
class TestServiceAccountOAuthTokenAuthentication(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.auth = ServiceAccountTokenAuthentication()
        self.service_account = self.create_service_account(
            organization=self.organization, scope_list=["org:read", "event:read"]
        )
        self.api_token = ApiToken.objects.create(
            user=self.user,
            application=self.create_api_application(requires_org_level_access=True),
            scoping_organization_id=self.organization.id,
            service_account_id=self.service_account.id,
            scope_list=["event:read", "project:write"],
        )

    def request(self, path: str = "/example") -> Request:
        request = _drf_request(path=path)
        request.META["HTTP_AUTHORIZATION"] = f"Bearer {self.api_token.token}"
        return request

    def test_authenticates_as_account(self) -> None:
        result = self.auth.authenticate(self.request())

        assert result is not None
        principal, auth = result
        assert principal == ServiceAccountPrincipal(
            service_account_id=self.service_account.id,
            organization_id=self.organization.id,
            name=self.service_account.name,
        )
        assert acting_user_id(principal) is None
        assert is_service_account_auth(auth)
        assert auth.entity_id == self.service_account.id
        assert auth.scopes == ["event:read"]

    def test_inactive_approver_still_authenticates(self) -> None:
        self.user.update(is_active=False)
        assert self.auth.authenticate(self.request()) is not None

    def test_deleted_account_fails(self) -> None:
        self.service_account.deactivate()
        with pytest.raises(AuthenticationFailed):
            self.auth.authenticate(self.request())

    def test_other_org_url_fails(self) -> None:
        other_org = self.create_organization(owner=self.user)
        with pytest.raises(AuthenticationFailed):
            self.auth.authenticate(
                self.request(path=f"/api/0/organizations/{other_org.slug}/projects/")
            )

    def test_user_token_authentication_declines(self) -> None:
        # Code that predates these tokens only has user token authentication. The prefix
        # keeps the token away from it, so it can't authenticate as the approver.
        assert self.api_token.token.startswith(SERVICE_ACCOUNT_TOKEN_PREFIX)
        assert self.api_token.refresh_token is not None
        assert self.api_token.refresh_token.startswith(SERVICE_ACCOUNT_TOKEN_PREFIX)
        assert not UserAuthTokenAuthentication().accepts_auth(
            [b"bearer", self.api_token.token.encode()]
        )


@django_db_all
@pytest.mark.parametrize("internal", [True, False])
def test_registered_relay(internal: bool) -> None:
    sk, pk = generate_key_pair()
    relay_id = str(uuid.uuid4())

    data = {"some_data": "hello"}
    packed, signature = sk.pack(data)
    request = drf_request_from_request(
        RequestFactory().post("/", data=packed, content_type="application/json")
    )
    request.META["HTTP_X_SENTRY_RELAY_SIGNATURE"] = signature
    request.META["HTTP_X_SENTRY_RELAY_ID"] = relay_id
    request.META["REMOTE_ADDR"] = "200.200.200.200"  # something that is NOT local network

    Relay.objects.create(relay_id=relay_id, public_key=str(pk))
    if internal:
        white_listed_pk = [str(pk)]  # mark the relay as internal
    else:
        white_listed_pk = []

    authenticator = RelayAuthentication()
    with override_settings(SENTRY_RELAY_WHITELIST_PK=white_listed_pk):
        authenticator.authenticate(request)

    # now the request should contain a relay
    relay = request.relay
    assert relay.is_internal == internal
    assert relay.public_key == str(pk)
    # data should be deserialized in request.relay_request_data
    assert request.relay_request_data == data


@django_db_all
@pytest.mark.parametrize("internal", [True, False])
def test_statically_configured_relay(internal: bool) -> None:
    sk, pk = generate_key_pair()
    relay_id = str(uuid.uuid4())

    data = {"some_data": "hello"}
    packed, signature = sk.pack(data)
    request = drf_request_from_request(
        RequestFactory().post("/", data=packed, content_type="application/json")
    )
    request.META["HTTP_X_SENTRY_RELAY_SIGNATURE"] = signature
    request.META["HTTP_X_SENTRY_RELAY_ID"] = relay_id
    request.META["REMOTE_ADDR"] = "200.200.200.200"  # something that is NOT local network

    relay_options = {relay_id: {"internal": internal, "public_key": str(pk)}}

    authenticator = RelayAuthentication()
    with override_settings(SENTRY_RELAY_STATIC_AUTH=relay_options):
        authenticator.authenticate(request)

    # now the request should contain a relay
    relay = request.relay
    assert relay.is_internal == internal
    assert relay.public_key == str(pk)
    # data should be deserialized in request.relay_request_data
    assert request.relay_request_data == data


@control_silo_test
class TestRpcSignatureAuthentication(TestCase):
    def setUp(self) -> None:
        super().setUp()

        self.auth = RpcSignatureAuthentication()
        self.org = self.create_organization(owner=self.user)

    @override_settings(RPC_SHARED_SECRET=["a-long-secret-key"])
    def test_authenticate_success(self) -> None:
        data = b'{"meta":{},"args":{"id":1}'
        request = drf_request_from_request(
            RequestFactory().post("/", data=data, content_type="application/json")
        )

        signature = generate_request_signature(request.path_info, request.body)
        request.META["HTTP_AUTHORIZATION"] = f"rpcsignature {signature}"

        auth_result = self.auth.authenticate(request)
        assert auth_result is not None
        user, token = auth_result
        assert user.is_anonymous
        assert token == signature

    def test_authenticate_old_key_validates(self) -> None:
        request = drf_request_from_request(
            RequestFactory().post("/", data="", content_type="application/json")
        )
        with override_settings(RPC_SHARED_SECRET=["an-old-key"]):
            signature = generate_request_signature(request.path_info, request.body)
            request.META["HTTP_AUTHORIZATION"] = f"rpcsignature {signature}"

        # Update settings so that we have a new key
        with override_settings(RPC_SHARED_SECRET=["a-long-secret-key", "an-old-key"]):
            auth_result = self.auth.authenticate(request)
            assert auth_result is not None
            user, token = auth_result

        assert user.is_anonymous
        assert token == signature

    def test_authenticate_without_signature(self) -> None:
        request = drf_request_from_request(
            RequestFactory().post("/", data="", content_type="application/json")
        )
        request.META["HTTP_AUTHORIZATION"] = "Bearer abcdef"

        assert self.auth.authenticate(request) is None

    @override_settings(RPC_SHARED_SECRET=["a-long-secret-key"])
    def test_authenticate_invalid_signature(self) -> None:
        request = drf_request_from_request(
            RequestFactory().post("/", data="", content_type="application/json")
        )
        request.META["HTTP_AUTHORIZATION"] = "rpcsignature abcdef"

        with pytest.raises(AuthenticationFailed):
            self.auth.authenticate(request)

    def test_authenticate_no_shared_secret(self) -> None:
        request = drf_request_from_request(
            RequestFactory().post("/", data="", content_type="application/json")
        )
        request.META["HTTP_AUTHORIZATION"] = "rpcsignature abcdef"

        with override_settings(RPC_SHARED_SECRET=None):
            with pytest.raises(RpcAuthenticationSetupException):
                self.auth.authenticate(request)


class TestHmacSignatureAuthentication(TestCase):
    def setUp(self) -> None:
        super().setUp()

        # Create a concrete implementation for testing
        class TestServiceAuth(HmacSignatureAuthentication):
            shared_secret_setting_name = "TEST_SERVICE_RPC_SHARED_SECRET"
            service_name = "TestService"
            sdk_tag_name = "test_service_rpc_auth"

        self.auth = TestServiceAuth()

    @override_settings(TEST_SERVICE_RPC_SHARED_SECRET=["test-secret-key"])
    def test_authenticate_success(self) -> None:
        data = b'{"test": "data"}'
        request = drf_request_from_request(
            RequestFactory().post("/test", data=data, content_type="application/json")
        )

        signature = generate_service_request_signature(
            request.path_info, request.body, ["test-secret-key"], "TestService"
        )
        request.META["HTTP_AUTHORIZATION"] = f"rpcsignature {signature}"

        auth_result = self.auth.authenticate(request)
        assert auth_result is not None
        user, token = auth_result
        assert user.is_anonymous
        assert token == signature

    @override_settings(TEST_SERVICE_RPC_SHARED_SECRET=["new-key", "old-key"])
    def test_authenticate_old_key_validates(self) -> None:
        data = b'{"test": "data"}'
        request = drf_request_from_request(
            RequestFactory().post("/test", data=data, content_type="application/json")
        )

        # Sign with old key
        signature = generate_service_request_signature(
            request.path_info, request.body, ["old-key"], "TestService"
        )
        request.META["HTTP_AUTHORIZATION"] = f"rpcsignature {signature}"

        auth_result = self.auth.authenticate(request)
        assert auth_result is not None
        user, token = auth_result
        assert user.is_anonymous
        assert token == signature

    def test_authenticate_with_custom_prefix(self) -> None:
        # Create a service auth with custom prefix
        class CustomPrefixAuth(HmacSignatureAuthentication):
            shared_secret_setting_name = "TEST_SERVICE_RPC_SHARED_SECRET"
            service_name = "TestService"
            sdk_tag_name = "test_service_rpc_auth"
            signature_prefix = "service0"

        auth = CustomPrefixAuth()

        data = b'{"test": "data"}'
        request = drf_request_from_request(
            RequestFactory().post("/test", data=data, content_type="application/json")
        )

        # Generate signature with rpc0: prefix (from test utility)
        rpc_signature = generate_service_request_signature(
            request.path_info, request.body, ["test-secret-key"], "TestService"
        )
        # Extract signature data and use custom prefix
        signature_data = rpc_signature.split(":", 1)[1]
        custom_signature = f"service0:{signature_data}"

        request.META["HTTP_AUTHORIZATION"] = f"rpcsignature {custom_signature}"

        with override_settings(TEST_SERVICE_RPC_SHARED_SECRET=["test-secret-key"]):
            auth_result = auth.authenticate(request)
            assert auth_result is not None
            user, token = auth_result
            assert user.is_anonymous
            assert token == custom_signature

    @override_settings(TEST_SERVICE_RPC_SHARED_SECRET=["test-secret-key"])
    def test_authenticate_with_include_url_in_signature(self) -> None:
        class UrlInSignatureAuth(HmacSignatureAuthentication):
            shared_secret_setting_name = "TEST_SERVICE_RPC_SHARED_SECRET"
            service_name = "TestService"
            sdk_tag_name = "test_service_rpc_auth"
            include_url_in_signature = True

        auth = UrlInSignatureAuth()

        data = b'{"test": "data"}'
        url_path = "/test/endpoint"
        request = drf_request_from_request(
            RequestFactory().post(url_path, data=data, content_type="application/json")
        )

        signature = generate_service_request_signature(
            request.path_info,
            request.body,
            ["test-secret-key"],
            "TestService",
            include_url_in_signature=True,
        )
        request.META["HTTP_AUTHORIZATION"] = f"rpcsignature {signature}"

        auth_result = auth.authenticate(request)
        assert auth_result is not None
        user, token = auth_result
        assert user.is_anonymous
        assert token == signature

        # Signature without URL should fail

        request = drf_request_from_request(
            RequestFactory().post(url_path, data=data, content_type="application/json")
        )
        signature_without_url = generate_service_request_signature(
            request.path_info,
            request.body,
            ["test-secret-key"],
            "TestService",
            include_url_in_signature=False,
        )
        request.META["HTTP_AUTHORIZATION"] = f"rpcsignature {signature_without_url}"

        with pytest.raises(AuthenticationFailed):
            auth.authenticate(request)

    def test_authenticate_without_signature(self) -> None:
        request = drf_request_from_request(
            RequestFactory().post(
                "/test", data=b'{"test": "data"}', content_type="application/json"
            )
        )
        request.META["HTTP_AUTHORIZATION"] = "Bearer abcdef"

        assert self.auth.authenticate(request) is None

    @override_settings(TEST_SERVICE_RPC_SHARED_SECRET=["test-secret-key"])
    def test_authenticate_invalid_signature(self) -> None:
        request = drf_request_from_request(
            RequestFactory().post(
                "/test", data=b'{"test": "data"}', content_type="application/json"
            )
        )
        request.META["HTTP_AUTHORIZATION"] = "rpcsignature invalid_signature"

        with pytest.raises(AuthenticationFailed):
            self.auth.authenticate(request)

    def test_authenticate_no_shared_secret(self) -> None:
        request = drf_request_from_request(
            RequestFactory().post(
                "/test", data=b'{"test": "data"}', content_type="application/json"
            )
        )
        request.META["HTTP_AUTHORIZATION"] = "rpcsignature test_signature"

        with override_settings(TEST_SERVICE_RPC_SHARED_SECRET=None):
            with pytest.raises(RpcAuthenticationSetupException):
                self.auth.authenticate(request)

    def test_authenticate_empty_shared_secret(self) -> None:
        request = drf_request_from_request(
            RequestFactory().post(
                "/test", data=b'{"test": "data"}', content_type="application/json"
            )
        )
        request.META["HTTP_AUTHORIZATION"] = "rpcsignature test_signature"

        # Test with empty string secret
        with override_settings(TEST_SERVICE_RPC_SHARED_SECRET=[""]):
            with pytest.raises(RpcAuthenticationSetupException):
                self.auth.authenticate(request)

        # Test with whitespace-only secret
        with override_settings(TEST_SERVICE_RPC_SHARED_SECRET=[" "]):
            with pytest.raises(RpcAuthenticationSetupException):
                self.auth.authenticate(request)


class TestCompareServiceSignature(TestCase):
    def test_valid_signature(self) -> None:
        url = "/test/endpoint"
        body = b'{"test": "data"}'
        shared_secrets = ["secret-key"]
        service_name = "TestService"

        # Generate valid signature
        signature = generate_service_request_signature(url, body, shared_secrets, service_name)

        result = compare_service_signature(url, body, signature, shared_secrets, service_name)
        assert result is True

    def test_valid_signature_with_multiple_keys(self) -> None:
        url = "/test/endpoint"
        body = b'{"test": "data"}'
        shared_secrets = ["new-key", "old-key"]
        service_name = "TestService"

        # Sign with first key
        signature = generate_service_request_signature(url, body, ["new-key"], service_name)
        result = compare_service_signature(url, body, signature, shared_secrets, service_name)
        assert result is True

        # Sign with second key
        signature = generate_service_request_signature(url, body, ["old-key"], service_name)
        result = compare_service_signature(url, body, signature, shared_secrets, service_name)
        assert result is True

    def test_invalid_signature(self) -> None:
        url = "/test/endpoint"
        body = b'{"test": "data"}'
        shared_secrets = ["secret-key"]
        service_name = "TestService"

        result = compare_service_signature(
            url, body, "rpc0:invalid_signature", shared_secrets, service_name
        )
        assert result is False

    def test_no_shared_secrets(self) -> None:
        url = "/test/endpoint"
        body = b'{"test": "data"}'
        service_name = "TestService"

        with pytest.raises(RpcAuthenticationSetupException):
            compare_service_signature(url, body, "rpc0:signature", [], service_name)

    def test_empty_shared_secrets(self) -> None:
        url = "/test/endpoint"
        body = b'{"test": "data"}'
        service_name = "TestService"

        # Test list with empty string
        with pytest.raises(RpcAuthenticationSetupException):
            compare_service_signature(url, body, "rpc0:signature", [""], service_name)

        # Test list with whitespace-only string
        with pytest.raises(RpcAuthenticationSetupException):
            compare_service_signature(url, body, "rpc0:signature", [" "], service_name)

        # Test list with empty string mixed with valid secret
        with pytest.raises(RpcAuthenticationSetupException):
            compare_service_signature(
                url, body, "rpc0:signature", ["valid-secret", ""], service_name
            )

    def test_invalid_signature_prefix(self) -> None:
        url = "/test/endpoint"
        body = b'{"test": "data"}'
        shared_secrets = ["secret-key"]
        service_name = "TestService"

        result = compare_service_signature(
            url, body, "invalid:signature", shared_secrets, service_name
        )
        assert result is False

    def test_empty_body(self) -> None:
        url = "/test/endpoint"
        body = b""
        shared_secrets = ["secret-key"]
        service_name = "TestService"

        result = compare_service_signature(
            url, body, "rpc0:signature", shared_secrets, service_name
        )
        assert result is False

    def test_malformed_signature(self) -> None:
        url = "/test/endpoint"
        body = b'{"test": "data"}'
        shared_secrets = ["secret-key"]
        service_name = "TestService"

        # Test signature without colon
        result = compare_service_signature(url, body, "rpc0signature", shared_secrets, service_name)
        assert result is False


class TestGenerateServiceRequestSignature(TestCase):
    def test_generate_signature(self) -> None:
        url = "/test/endpoint"
        body = b'{"test": "data"}'
        shared_secrets = ["secret-key"]
        service_name = "TestService"

        signature = generate_service_request_signature(url, body, shared_secrets, service_name)

        assert signature.startswith("rpc0:")
        assert len(signature) > 5  # Should have actual signature data after prefix

    def test_generate_signature_uses_first_key(self) -> None:
        url = "/test/endpoint"
        body = b'{"test": "data"}'
        shared_secrets = ["first-key", "second-key"]
        service_name = "TestService"

        signature = generate_service_request_signature(url, body, shared_secrets, service_name)

        # Verify it uses the first key by checking it validates with first key only
        result = compare_service_signature(url, body, signature, ["first-key"], service_name)
        assert result is True

        # Should not validate with second key only
        result = compare_service_signature(url, body, signature, ["second-key"], service_name)
        assert result is False

    def test_generate_signature_no_shared_secrets(self) -> None:
        url = "/test/endpoint"
        body = b'{"test": "data"}'
        service_name = "TestService"

        with pytest.raises(RpcAuthenticationSetupException):
            generate_service_request_signature(url, body, [], service_name)

    def test_consistent_signatures(self) -> None:
        url = "/test/endpoint"
        body = b'{"test": "data"}'
        shared_secrets = ["secret-key"]
        service_name = "TestService"

        signature1 = generate_service_request_signature(url, body, shared_secrets, service_name)
        signature2 = generate_service_request_signature(url, body, shared_secrets, service_name)

        assert signature1 == signature2

    def test_different_bodies_different_signatures(self) -> None:
        url = "/test/endpoint"
        body1 = b'{"test": "data1"}'
        body2 = b'{"test": "data2"}'
        shared_secrets = ["secret-key"]
        service_name = "TestService"

        signature1 = generate_service_request_signature(url, body1, shared_secrets, service_name)
        signature2 = generate_service_request_signature(url, body2, shared_secrets, service_name)

        assert signature1 != signature2


@no_silo_test
class TestAuthTokens(TestCase):
    def test_system_tokens(self) -> None:
        sys_token = SystemToken()
        auth_token = AuthenticatedToken.from_token(sys_token)

        assert auth_token is not None
        assert auth_token.entity_id is None
        assert auth_token.user_id is None
        assert is_system_auth(sys_token) and is_system_auth(auth_token)
        assert auth_token.organization_id is None
        assert auth_token.application_id is None
        assert auth_token.allowed_origins == sys_token.get_allowed_origins()
        assert auth_token.scopes == sys_token.get_scopes()
        assert auth_token.audit_log_data == sys_token.get_audit_log_data()

    def test_api_tokens(self) -> None:
        app = self.create_sentry_app(user=self.user, organization_id=self.organization.id)
        app_install = self.create_sentry_app_installation(
            organization=self.organization, user=self.user, slug=app.slug
        )
        with assume_test_silo_mode(SiloMode.CONTROL):
            at = app_install.api_token
        assert at is not None
        with assume_test_silo_mode(SiloMode.CELL):
            atr = ApiTokenReplica.objects.get(apitoken_id=at.id)

        assert at.organization_id

        for token in [at, atr]:
            auth_token = AuthenticatedToken.from_token(token)

            assert auth_token is not None
            assert auth_token.entity_id == at.id
            assert auth_token.user_id == app.proxy_user_id
            assert is_api_token_auth(token) and is_api_token_auth(auth_token)
            assert auth_token.organization_id == self.organization.id
            assert auth_token.application_id == app.application_id
            assert auth_token.allowed_origins == token.get_allowed_origins()
            assert auth_token.scopes == token.get_scopes()
            assert auth_token.audit_log_data == token.get_audit_log_data()

    def test_api_keys(self) -> None:
        ak = self.create_api_key(organization=self.organization, scope_list=["projects:read"])
        with assume_test_silo_mode(SiloMode.CELL):
            akr = ApiKeyReplica.objects.get(apikey_id=ak.id)

        for token in [ak, akr]:
            auth_token = AuthenticatedToken.from_token(token)

            assert auth_token is not None
            assert auth_token.entity_id == ak.id
            assert auth_token.user_id is None
            assert is_api_key_auth(token) and is_api_key_auth(auth_token)
            assert auth_token.organization_id == self.organization.id
            assert auth_token.application_id is None
            assert auth_token.allowed_origins == token.get_allowed_origins()
            assert auth_token.scopes == token.get_scopes()
            assert auth_token.audit_log_data == token.get_audit_log_data()

    def test_org_auth_tokens(self) -> None:
        oat = OrgAuthToken.objects.create(
            organization_id=self.organization.id,
            name="token 1",
            token_hashed="ABCDEF",
            token_last_characters="xyz1",
            scope_list=["org:ci"],
            date_last_used=None,
        )
        with assume_test_silo_mode(SiloMode.CELL):
            oatr = OrgAuthTokenReplica.objects.get(orgauthtoken_id=oat.id)

        for token in (oat, oatr):
            auth_token = AuthenticatedToken.from_token(token)

            assert auth_token is not None
            assert auth_token.entity_id == oat.id
            assert auth_token.user_id is None
            assert is_org_auth_token_auth(token) and is_org_auth_token_auth(auth_token)
            assert auth_token.organization_id == self.organization.id
            assert auth_token.application_id is None
            assert auth_token.allowed_origins == token.get_allowed_origins()
            assert auth_token.scopes == token.get_scopes()
            assert auth_token.audit_log_data == token.get_audit_log_data()


class TestAuthenticateHeader:
    """Tests for RFC 6750 Section 3 compliance: WWW-Authenticate header."""

    def test_user_auth_token_returns_bearer_with_realm(self) -> None:
        auth = UserAuthTokenAuthentication()
        assert auth.authenticate_header(_drf_request()) == 'Bearer realm="api"'

    def test_org_auth_token_returns_bearer_with_realm(self) -> None:
        auth = OrgAuthTokenAuthentication()
        assert auth.authenticate_header(_drf_request()) == 'Bearer realm="api"'

    def test_dsn_authentication_returns_dsn_with_realm(self) -> None:
        auth = DSNAuthentication()
        assert auth.authenticate_header(_drf_request()) == 'Dsn realm="api"'


@no_silo_test
class TestViewerContextAuthentication(TestCase):
    SHARED_SECRET = "test-seer-api-shared-secret"

    def _make_request(
        self,
        viewer_context: str | None = None,
    ) -> Request:
        req = RequestFactory().get("/api/0/organizations/")
        if viewer_context is not None:
            req.META["HTTP_X_VIEWER_CONTEXT"] = viewer_context
        return drf_request_from_request(req)

    @override_settings(SEER_API_SHARED_SECRET=SHARED_SECRET)
    def test_valid_viewer_context_authenticates(self) -> None:
        context = encode_viewer_context(
            ViewerContext(actor=Actor(type=ActorType.USER, actor_id=self.user.id)),
            key=self.SHARED_SECRET,
        )

        request = self._make_request(viewer_context=context)
        result = ViewerContextAuthentication().authenticate(request)

        assert result is not None
        user, auth = result
        assert user.id == self.user.id
        assert auth is None

    @override_settings(SEER_API_SHARED_SECRET=SHARED_SECRET)
    def test_non_jwt_header_returns_none(self) -> None:
        context = orjson.dumps({"user_id": self.user.id, "actor_type": "user"}).decode()

        request = self._make_request(viewer_context=context)
        result = ViewerContextAuthentication().authenticate(request)

        assert result is None

    def test_missing_headers_returns_none(self) -> None:
        request = self._make_request()
        result = ViewerContextAuthentication().authenticate(request)

        assert result is None

    @override_settings(SEER_API_SHARED_SECRET=SHARED_SECRET)
    def test_unknown_user_id_returns_none(self) -> None:
        context = encode_viewer_context(
            ViewerContext(actor=Actor(type=ActorType.USER, actor_id=999999999)),
            key=self.SHARED_SECRET,
        )

        request = self._make_request(viewer_context=context)
        result = ViewerContextAuthentication().authenticate(request)

        assert result is None

    @override_settings(SEER_API_SHARED_SECRET=SHARED_SECRET)
    def test_missing_user_id_returns_none(self) -> None:
        context = encode_viewer_context(
            ViewerContext(actor=Actor(type=ActorType.SYSTEM)),
            key=self.SHARED_SECRET,
        )

        request = self._make_request(viewer_context=context)
        result = ViewerContextAuthentication().authenticate(request)

        assert result is None

    @override_settings(SEER_API_SHARED_SECRET="")
    def test_empty_secret_returns_none(self) -> None:
        context = encode_viewer_context(
            ViewerContext(actor=Actor(type=ActorType.USER, actor_id=self.user.id)),
            key=self.SHARED_SECRET,
        )

        request = self._make_request(viewer_context=context)
        result = ViewerContextAuthentication().authenticate(request)

        assert result is None

    @override_settings(SEER_API_SHARED_SECRET=SHARED_SECRET)
    def test_jwt_wrong_key_returns_none(self) -> None:
        vc = ViewerContext(actor=Actor(type=ActorType.USER, actor_id=self.user.id))
        token = encode_viewer_context(vc, key="wrong-key")

        request = self._make_request(viewer_context=token)
        result = ViewerContextAuthentication().authenticate(request)

        assert result is None

    @override_settings(SEER_API_SHARED_SECRET=SHARED_SECRET)
    def test_suspended_user_returns_none(self) -> None:
        self.user.update(is_suspended=True)

        context = encode_viewer_context(
            ViewerContext(actor=Actor(type=ActorType.USER, actor_id=self.user.id)),
            key=self.SHARED_SECRET,
        )

        request = self._make_request(viewer_context=context)
        result = ViewerContextAuthentication().authenticate(request)

        assert result is None

    @override_settings(SEER_API_SHARED_SECRET=SHARED_SECRET)
    def test_service_account_id_is_not_a_user(self) -> None:
        context = ViewerContext(
            actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=self.user.id),
            organization_id=self.organization.id,
        )
        request = self._make_request(
            viewer_context=encode_viewer_context(context, key=self.SHARED_SECRET)
        )
        assert ViewerContextAuthentication().authenticate(request) is None

    @override_settings(SEER_API_SHARED_SECRET=SHARED_SECRET)
    @with_feature("organizations:service-accounts")
    def test_service_account_authenticates_as_its_principal(self) -> None:
        service_account = self.create_service_account(
            organization=self.organization, scope_list=["project:read", "event:read"]
        )
        context = ViewerContext(
            actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=service_account.id),
            organization_id=self.organization.id,
        )
        request = self._make_request(
            viewer_context=encode_viewer_context(context, key=self.SHARED_SECRET)
        )

        result = ViewerContextAuthentication().authenticate(request)

        assert result is not None
        user, auth = result
        assert user == ServiceAccountPrincipal(
            service_account_id=service_account.id,
            organization_id=self.organization.id,
            name=service_account.name,
        )
        assert acting_user_id(user) is None
        assert is_service_account_auth(auth)
        assert auth.entity_id == service_account.id
        assert auth.organization_id == self.organization.id
        assert auth.scopes == ["event:read", "project:read"]

    @override_settings(SEER_API_SHARED_SECRET=SHARED_SECRET)
    def test_service_account_without_feature_returns_none(self) -> None:
        service_account = self.create_service_account(organization=self.organization)
        context = ViewerContext(
            actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=service_account.id),
            organization_id=self.organization.id,
        )
        request = self._make_request(
            viewer_context=encode_viewer_context(context, key=self.SHARED_SECRET)
        )

        assert ViewerContextAuthentication().authenticate(request) is None

    @override_settings(SEER_API_SHARED_SECRET=SHARED_SECRET)
    def test_service_account_in_other_org_returns_none(self) -> None:
        service_account = self.create_service_account(organization=self.create_organization())
        context = ViewerContext(
            actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=service_account.id),
            organization_id=self.organization.id,
        )
        request = self._make_request(
            viewer_context=encode_viewer_context(context, key=self.SHARED_SECRET)
        )

        assert ViewerContextAuthentication().authenticate(request) is None

    @override_settings(SEER_API_SHARED_SECRET=SHARED_SECRET)
    def test_service_account_in_control_silo_without_feature_returns_none(self) -> None:
        service_account = self.create_service_account(organization=self.organization)
        context = ViewerContext(
            actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=service_account.id),
            organization_id=self.organization.id,
        )
        request = self._make_request(
            viewer_context=encode_viewer_context(context, key=self.SHARED_SECRET)
        )

        with assume_test_silo_mode(SiloMode.CONTROL, can_be_monolith=False):
            assert ViewerContextAuthentication().authenticate(request) is None

    @override_settings(SEER_API_SHARED_SECRET=SHARED_SECRET)
    def test_agent_authenticates_delegate_not_agent_id(self) -> None:
        agent_user = self.create_user()
        context = ViewerContext(
            actor=Actor(
                type=ActorType.AGENT, actor_id=agent_user.id, delegated_user_id=self.user.id
            ),
            organization_id=self.organization.id,
        )
        request = self._make_request(
            viewer_context=encode_viewer_context(context, key=self.SHARED_SECRET)
        )
        result = ViewerContextAuthentication().authenticate(request)
        assert result is not None
        assert result[0].id == self.user.id
