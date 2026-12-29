"""Credentials with a format their column can't hold are rejected as invalid."""

import base64
import hashlib
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from unittest.mock import patch

import pytest
from django.db import connections, router
from django.db.models import Model
from django.test import RequestFactory, override_settings
from django.test.utils import CaptureQueriesContext
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.request import Request

from sentry.api.authentication import ApiKeyAuthentication, UserAuthTokenAuthentication
from sentry.api.helpers.oauth_device import InvalidDeviceRequest, get_device_request
from sentry.auth.system import is_system_auth
from sentry.hybridcloud.models import ApiKeyReplica, ApiTokenReplica
from sentry.models.apiapplication import ApiApplicationStatus
from sentry.models.apidevicecode import ApiDeviceCode
from sentry.models.apigrant import ApiGrant
from sentry.models.apikey import ApiKey
from sentry.models.apitoken import ApiToken, generate_token
from sentry.sentry_apps.token_exchange.grant_exchanger import GrantExchanger
from sentry.sentry_apps.token_exchange.refresher import Refresher
from sentry.sentry_apps.token_exchange.util import GrantTypes
from sentry.sentry_apps.utils.errors import SentryAppIntegratorError
from sentry.silo.base import SiloMode
from sentry.testutils.cases import TestCase
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.requests import drf_request_from_request
from sentry.testutils.silo import (
    all_silo_test,
    assume_test_silo_mode,
    cell_silo_test,
    control_silo_test,
)
from sentry.types.token import AuthTokenType

NOT_ASCII = "é"
OAUTH_CREDENTIALS: tuple[tuple[type[Model], str, str], ...] = (
    (ApiToken, "refresh_token", GrantTypes.REFRESH),
    (ApiGrant, "code", GrantTypes.AUTHORIZATION),
    (ApiDeviceCode, "device_code", GrantTypes.DEVICE_CODE),
)


def unstorable(model: type[Model], field_name: str) -> str:
    """A value the column can't hold."""
    max_length = getattr(model._meta.get_field(field_name), "max_length", None)
    assert max_length is not None
    return "a" * (max_length + 1)


def bearer(token: str) -> Request:
    request = drf_request_from_request(RequestFactory().get("/example"))
    request.META["HTTP_AUTHORIZATION"] = f"Bearer {token}"
    return request


def authenticate_user_token(token: str) -> tuple[Any, Any]:
    result = UserAuthTokenAuthentication().authenticate(bearer(token))
    assert result is not None
    return result


@contextmanager
def assert_not_looked_up(model: type[Model], value: str) -> Iterator[None]:
    with CaptureQueriesContext(connections[router.db_for_read(model)]) as ctx:
        yield
    digest = hashlib.sha256(value.encode()).hexdigest()
    assert [q["sql"] for q in ctx.captured_queries if value in q["sql"] or digest in q["sql"]] == []


class UserTokenFormatMixin(TestCase):
    __test__ = False
    model: type[Model]

    def create_token(self) -> str:
        with outbox_runner():
            return self.create_user_auth_token(user=self.user).plaintext_token

    def test_invalid_format(self) -> None:
        value = generate_token(AuthTokenType.USER) + "0"
        assert len(value) == 72
        with assert_not_looked_up(self.model, value), pytest.raises(AuthenticationFailed) as e:
            authenticate_user_token(value)
        assert str(e.value.detail) == "Invalid token"

    def test_request_with_invalid_format(self) -> None:
        # Runs the authentication middleware as well as the endpoint's own authenticators.
        value = unstorable(ApiToken, "token")
        with assert_not_looked_up(self.model, value):
            response = self.client.get(
                "/api/0/organizations/", HTTP_AUTHORIZATION=f"Bearer {value}"
            )
        assert response.status_code == 401

    def test_not_ascii(self) -> None:
        with assert_not_looked_up(self.model, NOT_ASCII), pytest.raises(AuthenticationFailed):
            UserAuthTokenAuthentication().authenticate_token(bearer("unused"), NOT_ASCII)

    def test_valid_token(self) -> None:
        token = self.create_token()
        assert len(token) == 71
        user, _ = authenticate_user_token(token)
        assert user.id == self.user.id

    def test_token_without_prefix(self) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL), outbox_runner():
            ApiToken.objects.create(user=self.user, token="0" * 64)
        user, _ = authenticate_user_token("0" * 64)
        assert user.id == self.user.id

    def test_system_token_format(self) -> None:
        token = unstorable(ApiToken, "token")
        with override_settings(SENTRY_SYSTEM_TOKEN=token):
            with patch("sentry.auth.system.is_internal_ip", return_value=True):
                _, auth = authenticate_user_token(token)
        assert is_system_auth(auth)


@cell_silo_test
class CellUserTokenFormatTest(UserTokenFormatMixin):
    __test__ = True
    model = ApiTokenReplica


@control_silo_test
class ControlUserTokenFormatTest(UserTokenFormatMixin):
    __test__ = True
    model = ApiToken

    def test_userinfo(self) -> None:
        value = unstorable(ApiToken, "token")
        with assert_not_looked_up(ApiToken, value):
            response = self.client.get("/oauth/userinfo/", HTTP_AUTHORIZATION=f"Bearer {value}")
        assert response.status_code == 401


@all_silo_test
class ApiKeyFormatTest(TestCase):
    @property
    def model(self) -> type[Model]:
        return ApiKeyReplica if SiloMode.get_current_mode() == SiloMode.CELL else ApiKey

    def _authenticate(self, key: str) -> tuple[Any, Any]:
        request = drf_request_from_request(RequestFactory().get("/example"))
        encoded = base64.b64encode(f"{key}:".encode()).decode()
        request.META["HTTP_AUTHORIZATION"] = f"Basic {encoded}"
        result = ApiKeyAuthentication().authenticate(request)
        assert result is not None
        return result

    def test_invalid_format(self) -> None:
        value = unstorable(ApiKey, "key")
        with assert_not_looked_up(self.model, value), pytest.raises(AuthenticationFailed) as e:
            self._authenticate(value)
        assert str(e.value.detail) == "API key is not valid"

    def test_valid_key(self) -> None:
        with outbox_runner():
            key = self.create_api_key(organization=self.organization)
        _, auth = self._authenticate(key.key)
        assert auth.organization_id == self.organization.id


@control_silo_test
class OAuthCodeFormatTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.application = self.create_api_application()

    def _exchange(self, **params: str) -> Any:
        return self.client.post(
            "/oauth/token/",
            {
                "client_id": self.application.client_id,
                "client_secret": self.application.client_secret,
                **params,
            },
        )

    def assert_rejected(
        self, model: type[Model], field_name: str, grant_type: str, value: str
    ) -> None:
        with assert_not_looked_up(model, value):
            response = self._exchange(**{"grant_type": grant_type, field_name: value})
        assert response.status_code == 400
        assert response.json()["error"] == "invalid_grant"

    def test_body_credentials(self) -> None:
        for model, field_name, grant_type in OAUTH_CREDENTIALS:
            for value in (unstorable(model, field_name), NOT_ASCII):
                with self.subTest(field_name=field_name, value=value):
                    self.assert_rejected(model, field_name, grant_type, value)

    def test_body_credentials_for_inactive_application(self) -> None:
        self.application.update(status=ApiApplicationStatus.inactive)
        for model, field_name, grant_type in OAUTH_CREDENTIALS:
            with self.subTest(field_name=field_name):
                self.assert_rejected(model, field_name, grant_type, unstorable(model, field_name))

    def test_user_code(self) -> None:
        value = unstorable(ApiDeviceCode, "user_code").upper()
        with assert_not_looked_up(ApiDeviceCode, value), pytest.raises(InvalidDeviceRequest):
            get_device_request(value, "127.0.0.1")

    def test_sentry_app_grant_code(self) -> None:
        install = self.create_sentry_app_installation()
        application, user = install.sentry_app.application, install.sentry_app.proxy_user
        assert application is not None and user is not None
        value = unstorable(ApiGrant, "code")
        exchanger = GrantExchanger(
            install=install, client_id=application.client_id, code=value, user=user
        )
        with assert_not_looked_up(ApiGrant, value), pytest.raises(SentryAppIntegratorError) as e:
            exchanger.grant
        assert e.value.status_code == 401

    def test_sentry_app_refresh_token(self) -> None:
        install = self.create_sentry_app_installation()
        application, user = install.sentry_app.application, install.sentry_app.proxy_user
        assert application is not None and user is not None
        value = unstorable(ApiToken, "refresh_token")
        refresher = Refresher(
            install=install,
            client_id=application.client_id,
            refresh_token=value,
            user=user,
        )
        with assert_not_looked_up(ApiToken, value), pytest.raises(SentryAppIntegratorError) as e:
            refresher.token
        assert e.value.status_code == 401
