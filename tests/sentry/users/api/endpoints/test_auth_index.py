import logging
from datetime import datetime, timedelta, timezone
from unittest import mock
from urllib.parse import urlencode

from django.conf import settings
from django.test import override_settings

from sentry.api.validators.auth import MISSING_PASSWORD_OR_U2F_CODE
from sentry.auth.superuser import COOKIE_NAME
from sentry.models.authidentity import AuthIdentity
from sentry.models.authprovider import AuthProvider
from sentry.testutils.cases import APITestCase, AuthProviderTestCase
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.helpers.options import override_options
from sentry.testutils.silo import control_silo_test
from sentry.users.models.authenticator import Authenticator
from sentry.users.models.user import User
from sentry.utils.auth import SSO_EXPIRY_TIME, SsoSession
from sudo.settings import COOKIE_NAME as SUDO_COOKIE_NAME


def create_authenticator(user: User) -> None:
    Authenticator.objects.create(
        type=3,  # u2f
        user=user,
        config={
            "devices": [
                {
                    "binding": {
                        "publicKey": "aowekroawker",
                        "keyHandle": "devicekeyhandle",
                        "appId": "https://testserver/auth/2fa/u2fappid.json",
                    },
                    "name": "Amused Beetle",
                    "ts": 1512505334,
                },
                {
                    "binding": {
                        "publicKey": "publickey",
                        "keyHandle": "aowerkoweraowerkkro",
                        "appId": "https://testserver/auth/2fa/u2fappid.json",
                    },
                    "name": "Sentry",
                    "ts": 1512505334,
                },
            ]
        },
    )


@control_silo_test
class AuthDetailsEndpointTest(APITestCase):
    path = "/api/0/auth/"

    def test_logged_in(self) -> None:
        user = self.create_user("foo@example.com")
        self.login_as(user)
        response = self.client.get(self.path)
        assert response.status_code == 200
        assert response.data["id"] == str(user.id)

    def test_logged_out(self) -> None:
        response = self.client.get(self.path)
        assert response.status_code == 400

    def test_basic_auth_is_not_supported(self) -> None:
        user = self.create_user("foo@example.com")
        for password in ("admin", "wrong"):
            header = self.create_basic_auth_header(user.username, password)
            response = self.client.get(self.path, HTTP_AUTHORIZATION=header)
            assert response.status_code == 400
            assert response.data is None

            response = self.client.post(self.path, HTTP_AUTHORIZATION=header)
            assert response.status_code == 405
            assert settings.SESSION_COOKIE_NAME not in response.cookies


@control_silo_test
class AuthVerifyEndpointTest(APITestCase):
    path = "/api/0/auth/"

    @mock.patch("sentry.api.endpoints.auth_index.metrics")
    def test_valid_password(self, mock_metrics: mock.MagicMock) -> None:
        user = self.create_user("foo@example.com")
        self.login_as(user)
        response = self.client.put(self.path, data={"password": "admin"})
        assert response.status_code == 200
        assert response.data["id"] == str(user.id)
        mock_metrics.incr.assert_any_call(
            "auth.password.success", sample_rate=1.0, skip_internal=False
        )

    @mock.patch("sentry.api.endpoints.auth_index.metrics")
    def test_invalid_password(self, mock_metrics: mock.MagicMock) -> None:
        user = self.create_user("foo@example.com")
        self.login_as(user)
        response = self.client.put(self.path, data={"password": "foobar"})
        assert response.status_code == 403
        assert (
            mock.call("auth.password.success", sample_rate=1.0, skip_internal=False)
            not in mock_metrics.incr.call_args_list
        )

    def test_no_password_no_u2f(self) -> None:
        user = self.create_user("foo@example.com")
        self.login_as(user)
        response = self.client.put(self.path, data={})
        assert response.status_code == 400
        assert response.data["detail"]["code"] == MISSING_PASSWORD_OR_U2F_CODE

    @mock.patch("sentry.api.endpoints.auth_index.metrics")
    @mock.patch("sentry.auth.authenticators.U2fInterface.is_available", return_value=True)
    @mock.patch("sentry.auth.authenticators.U2fInterface.validate_response", return_value=True)
    def test_valid_password_u2f(
        self,
        validate_response: mock.MagicMock,
        is_available: mock.MagicMock,
        mock_metrics: mock.MagicMock,
    ) -> None:
        user = self.create_user("foo@example.com")
        self.org = self.create_organization(owner=user, name="foo")
        self.login_as(user)
        create_authenticator(user)
        response = self.client.put(
            self.path,
            user=user,
            data={
                "password": "admin",
                "challenge": """{"challenge":"challenge"}""",
                "response": """{"response":"response"}""",
            },
        )
        assert response.status_code == 200
        assert validate_response.call_count == 1
        assert {"challenge": "challenge"} in validate_response.call_args[0]
        assert {"response": "response"} in validate_response.call_args[0]
        assert SUDO_COOKIE_NAME in response.cookies
        mock_metrics.incr.assert_any_call("auth.2fa.success", sample_rate=1.0, skip_internal=False)

    def test_u2f_not_enrolled_does_not_log_the_password(self) -> None:
        self.login_as(self.create_user("foo@example.com"))

        with self.assertLogs("sentry.api.endpoints.auth_index", logging.WARNING) as logs:
            response = self.client.put(
                self.path,
                data={"password": "hunter2-hunter2", "challenge": "{}", "response": "{}"},
            )

        assert response.status_code == 403
        [record] = logs.records
        assert record.getMessage() == "u2f_authentication.interface_not_enrolled"
        assert "hunter2-hunter2" not in repr(record.__dict__)

    @mock.patch("sentry.auth.authenticators.U2fInterface.is_available", return_value=True)
    def test_valid_password_with_2fa(self, is_available: mock.MagicMock) -> None:
        user = self.create_user("foo@example.com")
        self.login_as(user)
        create_authenticator(user)

        response = self.client.put(self.path, data={"password": "admin"})

        assert response.status_code == 200
        assert SUDO_COOKIE_NAME in response.cookies

    def test_expired_password_does_not_grant_sudo(self) -> None:
        user = self.create_user("foo@example.com")
        self.login_as(user)
        user.update(is_password_expired=True)

        response = self.client.put(self.path, data={"password": "admin"})

        assert response.status_code == 403
        assert response.data["code"] == "password-expired"
        assert SUDO_COOKIE_NAME not in response.cookies

    @mock.patch("sentry.api.endpoints.auth_index.metrics")
    @mock.patch("sentry.auth.authenticators.U2fInterface.is_available", return_value=True)
    @mock.patch("sentry.auth.authenticators.U2fInterface.validate_response", return_value=False)
    def test_invalid_password_u2f(
        self,
        validate_response: mock.MagicMock,
        is_available: mock.MagicMock,
        mock_metrics: mock.MagicMock,
    ) -> None:
        user = self.create_user("foo@example.com")
        self.org = self.create_organization(owner=user, name="foo")
        self.login_as(user)
        create_authenticator(user)
        response = self.client.put(
            self.path,
            user=user,
            data={
                "password": "admin",
                "challenge": """{"challenge":"challenge"}""",
                "response": """{"response":"response"}""",
            },
        )
        assert response.status_code == 403
        assert validate_response.call_count == 1
        assert {"challenge": "challenge"} in validate_response.call_args[0]
        assert {"response": "response"} in validate_response.call_args[0]
        assert (
            mock.call("auth.2fa.success", sample_rate=1.0, skip_internal=False)
            not in mock_metrics.incr.call_args_list
        )

    def test_suspended_user_cannot_verify(self) -> None:
        user = self.create_user("foo@example.com")
        self.login_as(user)
        user.update(is_suspended=True)
        resp = self.client.put(
            self.path,
            data={"password": "admin"},
        )
        assert resp.status_code == 401

    @override_settings(SENTRY_SELF_HOSTED=False)
    def test_rate_limit(self) -> None:
        user = self.create_user("foo@example.com")
        self.login_as(user)
        with freeze_time("2025-02-13"):
            for _ in range(20 + 1):
                response = self.client.put(self.path, data={"password": "wrongguess"})
            assert response.status_code == 429


@control_silo_test
class AuthVerifyEndpointSuperuserTest(AuthProviderTestCase, APITestCase):
    path = "/api/0/auth/"

    @mock.patch("sentry.auth.authenticators.U2fInterface.is_available", return_value=True)
    @mock.patch("sentry.auth.authenticators.U2fInterface.validate_response", return_value=True)
    def test_superuser_sso_user_no_password_saas_product(
        self, validate_response: mock.MagicMock, is_available: mock.MagicMock
    ) -> None:
        org_provider = AuthProvider.objects.create(
            organization_id=self.organization.id, provider="dummy"
        )

        user = self.create_user("foo@example.com", is_superuser=True)

        create_authenticator(user)

        user.update(password="")

        AuthIdentity.objects.create(user=user, auth_provider=org_provider)

        with mock.patch("sentry.api.endpoints.auth_index.SUPERUSER_ORG_ID", self.organization.id):
            self.login_as(user, organization_id=self.organization.id)
            response = self.client.put(
                self.path,
                data={
                    "isSuperuserModal": True,
                    "challenge": """{"challenge":"challenge"}""",
                    "response": """{"response":"response"}""",
                    "superuserAccessCategory": "for_unit_test",
                    "superuserReason": "for testing",
                },
            )
            assert response.status_code == 200
            assert COOKIE_NAME in response.cookies

    @mock.patch("sentry.auth.authenticators.U2fInterface.is_available", return_value=True)
    @mock.patch("sentry.auth.authenticators.U2fInterface.validate_response", return_value=False)
    def test_superuser_expired_sso_user_no_password_saas_product(
        self, validate_response: mock.MagicMock, is_available: mock.MagicMock
    ) -> None:
        org_provider = AuthProvider.objects.create(
            organization_id=self.organization.id, provider="dummy"
        )

        user = self.create_user("foo@example.com", is_superuser=True)

        create_authenticator(user)

        user.update(password="")

        AuthIdentity.objects.create(user=user, auth_provider=org_provider)

        with mock.patch("sentry.api.endpoints.auth_index.SUPERUSER_ORG_ID", self.organization.id):
            self.login_as(user, organization_id=self.organization.id)

            sso_session_expired = SsoSession(
                self.organization.id,
                datetime.now(tz=timezone.utc) - SSO_EXPIRY_TIME - timedelta(hours=1),
            )
            self.session[sso_session_expired.session_key] = sso_session_expired.to_dict()
            self.save_session()

            response = self.client.put(
                self.path,
                data={
                    "isSuperuserModal": True,
                    "challenge": """{"challenge":"challenge"}""",
                    "response": """{"response":"response"}""",
                    "superuserAccessCategory": "for_unit_test",
                    "superuserReason": "for testing",
                },
            )
            # status code of 401 means invalid SSO session
            assert response.status_code == 401
            assert response.data == {
                "detail": {
                    "code": "sso-required",
                    "extra": {
                        "loginUrl": f"/auth/login/{self.organization.slug}/",
                        "organizationSlug": self.organization.slug,
                    },
                    "message": "Must login via SSO",
                }
            }
            assert COOKIE_NAME not in response.cookies

    @mock.patch("sentry.auth.authenticators.U2fInterface.is_available", return_value=True)
    @mock.patch("sentry.auth.authenticators.U2fInterface.validate_response", return_value=False)
    def test_superuser_expired_sso_user_no_password_saas_product_customer_domain(
        self, validate_response: mock.MagicMock, is_available: mock.MagicMock
    ) -> None:
        # An organization that a superuser is not a member of, but will try to access.
        other_org = self.create_organization(name="other_org")

        org_provider = AuthProvider.objects.create(
            organization_id=self.organization.id, provider="dummy"
        )

        user = self.create_user("foo@example.com", is_superuser=True)

        create_authenticator(user)

        user.update(password="")

        AuthIdentity.objects.create(user=user, auth_provider=org_provider)

        with mock.patch("sentry.api.endpoints.auth_index.SUPERUSER_ORG_ID", self.organization.id):
            self.login_as(user, organization_id=self.organization.id)

            sso_session_expired = SsoSession(
                self.organization.id,
                datetime.now(tz=timezone.utc) - SSO_EXPIRY_TIME - timedelta(hours=1),
            )
            self.session[sso_session_expired.session_key] = sso_session_expired.to_dict()
            self.save_session()

            referrer = f"http://{other_org.slug}.testserver/issues/"

            response = self.client.put(
                self.path,
                data={
                    "isSuperuserModal": True,
                    "challenge": """{"challenge":"challenge"}""",
                    "response": """{"response":"response"}""",
                    "superuserAccessCategory": "for_unit_test",
                    "superuserReason": "for testing",
                },
                HTTP_HOST=f"{other_org.slug}.testserver",
                HTTP_REFERER=referrer,
            )
            # status code of 401 means invalid SSO session
            assert response.status_code == 401
            query_string = urlencode({"next": referrer})
            assert response.data == {
                "detail": {
                    "code": "sso-required",
                    "extra": {
                        "loginUrl": f"http://{self.organization.slug}.testserver/auth/login/{self.organization.slug}/?{query_string}",
                        "organizationSlug": self.organization.slug,
                    },
                    "message": "Must login via SSO",
                }
            }
            assert COOKIE_NAME not in response.cookies

    def test_superuser_sso_user_no_u2f_saas_product(self) -> None:
        org_provider = AuthProvider.objects.create(
            organization_id=self.organization.id, provider="dummy"
        )

        user = self.create_user("foo@example.com", is_superuser=True)

        create_authenticator(user)

        AuthIdentity.objects.create(user=user, auth_provider=org_provider)

        with mock.patch("sentry.api.endpoints.auth_index.SUPERUSER_ORG_ID", self.organization.id):
            self.login_as(user, organization_id=self.organization.id)
            response = self.client.put(
                self.path,
                data={
                    "isSuperuserModal": True,
                    "superuserReason": "for testing",
                },
            )
            assert response.status_code == 400
            assert response.data["detail"]["code"] == MISSING_PASSWORD_OR_U2F_CODE

    @mock.patch("sentry.auth.authenticators.U2fInterface.is_available", return_value=True)
    @mock.patch("sentry.auth.authenticators.U2fInterface.validate_response", return_value=True)
    def test_superuser_sso_user_has_password_saas_product(
        self, validate_response: mock.MagicMock, is_available: mock.MagicMock
    ) -> None:
        org_provider = AuthProvider.objects.create(
            organization_id=self.organization.id, provider="dummy"
        )

        user = self.create_user("foo@example.com", is_superuser=True)

        create_authenticator(user)

        AuthIdentity.objects.create(user=user, auth_provider=org_provider)

        with mock.patch("sentry.api.endpoints.auth_index.SUPERUSER_ORG_ID", self.organization.id):
            self.login_as(user, organization_id=self.organization.id)
            response = self.client.put(
                self.path,
                data={
                    "isSuperuserModal": True,
                    "challenge": """{"challenge":"challenge"}""",
                    "response": """{"response":"response"}""",
                    "superuserAccessCategory": "for_unit_test",
                    "superuserReason": "for testing",
                },
            )
            assert response.status_code == 200
            assert COOKIE_NAME in response.cookies

    @mock.patch("sentry.auth.authenticators.U2fInterface.is_available", return_value=True)
    @mock.patch("sentry.auth.authenticators.U2fInterface.validate_response", return_value=True)
    def test_superuser_no_sso_user_has_password_saas_product(
        self, validate_response: mock.MagicMock, is_available: mock.MagicMock
    ) -> None:
        AuthProvider.objects.create(organization_id=self.organization.id, provider="dummy")

        user = self.create_user("foo@example.com", is_superuser=True)

        create_authenticator(user)

        with mock.patch("sentry.api.endpoints.auth_index.SUPERUSER_ORG_ID", self.organization.id):
            self.login_as(user)
            response = self.client.put(
                self.path,
                data={
                    "password": "admin",
                    "isSuperuserModal": True,
                    "superuserAccessCategory": "for_unit_test",
                    "superuserReason": "for testing",
                },
            )
            assert response.status_code == 401

    @override_settings(SENTRY_SELF_HOSTED=True)
    def test_superuser_no_sso_user_has_password_self_hosted(self) -> None:
        AuthProvider.objects.create(organization_id=self.organization.id, provider="dummy")

        user = self.create_user("foo@example.com", is_superuser=True)

        with mock.patch("sentry.api.endpoints.auth_index.SUPERUSER_ORG_ID", None):
            self.login_as(user)
            response = self.client.put(
                self.path,
                data={
                    "password": "admin",
                    "isSuperuserModal": True,
                },
            )
            assert response.status_code == 200

    @override_settings(SENTRY_SELF_HOSTED=True)
    def test_superuser_no_sso_user_no_password_or_u2f_self_hosted(self) -> None:
        AuthProvider.objects.create(organization_id=self.organization.id, provider="dummy")

        user = self.create_user("foo@example.com", is_superuser=True)

        with mock.patch("sentry.api.endpoints.auth_index.SUPERUSER_ORG_ID", None):
            self.login_as(user)
            response = self.client.put(
                self.path,
                data={
                    "isSuperuserModal": True,
                },
            )
            assert response.status_code == 400
            assert response.data["detail"]["code"] == MISSING_PASSWORD_OR_U2F_CODE

    @override_settings(SENTRY_SELF_HOSTED=False)
    # su form is disabled by overriding local dev setting which skip checks
    @mock.patch("sentry.api.endpoints.auth_index.DISABLE_SSO_CHECK_FOR_LOCAL_DEV", True)
    @mock.patch("sentry.api.endpoints.auth_index.has_completed_sso", return_value=True)
    @mock.patch("sentry.auth.superuser.has_completed_sso", return_value=True)
    def test_superuser_no_sso_user_no_password_or_u2f_sso_disabled_local_dev_saas(
        self,
        mock_endpoint_has_completed_sso: mock.MagicMock,
        mock_superuser_has_completed_sso: mock.MagicMock,
    ) -> None:
        AuthProvider.objects.create(organization_id=self.organization.id, provider="dummy")

        user = self.create_user("foo@example.com", is_superuser=True)

        with mock.patch("sentry.api.endpoints.auth_index.SUPERUSER_ORG_ID", self.organization.id):
            self.login_as(user)
            response = self.client.put(
                self.path,
                data={
                    "isSuperuserModal": True,
                },
            )
            assert response.status_code == 200
            assert COOKIE_NAME in response.cookies

    @override_settings(SENTRY_SELF_HOSTED=True)
    def test_superuser_no_sso_user_has_password_su_form_on_self_hosted(self) -> None:
        AuthProvider.objects.create(organization_id=self.organization.id, provider="dummy")

        user = self.create_user("foo@example.com", is_superuser=True)

        with mock.patch("sentry.api.endpoints.auth_index.SUPERUSER_ORG_ID", None):
            self.login_as(user)
            response = self.client.put(
                self.path,
                data={
                    "password": "admin",
                    "isSuperuserModal": True,
                },
            )
            assert response.status_code == 200

    @override_settings(SENTRY_SELF_HOSTED=True)
    def test_superuser_no_sso_su_form_on_no_password_or_u2f_self_hosted(self) -> None:
        AuthProvider.objects.create(organization_id=self.organization.id, provider="dummy")

        user = self.create_user("foo@example.com", is_superuser=True)

        with mock.patch("sentry.api.endpoints.auth_index.SUPERUSER_ORG_ID", None):
            self.login_as(user)
            response = self.client.put(
                self.path,
                data={
                    "isSuperuserModal": True,
                },
            )
            assert response.status_code == 400
            assert response.data["detail"]["code"] == MISSING_PASSWORD_OR_U2F_CODE

    def test_superuser_no_sso_with_referrer(self) -> None:
        org_provider = AuthProvider.objects.create(
            organization_id=self.organization.id, provider="dummy"
        )
        user = self.create_user("foo@example.com", is_superuser=True)
        create_authenticator(user)
        AuthIdentity.objects.create(user=user, auth_provider=org_provider)

        with mock.patch("sentry.api.endpoints.auth_index.SUPERUSER_ORG_ID", self.organization.id):
            self.login_as(user)
            response = self.client.put(
                self.path,
                HTTP_REFERER="http://testserver/bar",
                data={
                    "password": "admin",
                    "isSuperuserModal": True,
                    "superuserAccessCategory": "for_unit_test",
                    "superuserReason": "for testing",
                },
            )
            assert response.status_code == 401
            assert self.client.session["_next"] == "http://testserver/bar"

    def test_superuser_no_sso_with_bad_referrer(self) -> None:
        org_provider = AuthProvider.objects.create(
            organization_id=self.organization.id, provider="dummy"
        )
        user = self.create_user("foo@example.com", is_superuser=True)
        create_authenticator(user)
        AuthIdentity.objects.create(user=user, auth_provider=org_provider)

        with mock.patch("sentry.api.endpoints.auth_index.SUPERUSER_ORG_ID", self.organization.id):
            self.login_as(user)
            response = self.client.put(
                self.path,
                HTTP_REFERER="http://hacktheplanet/bar",
                data={
                    "password": "admin",
                    "isSuperuserModal": True,
                    "superuserAccessCategory": "for_unit_test",
                    "superuserReason": "for testing",
                },
            )
            assert response.status_code == 401
            assert self.client.session.get("_next") is None


@control_silo_test
class AuthVerifyEndpointSuperuserOrgAuthTest(APITestCase):
    path = "/api/0/auth/"

    def test_org_auth_valid(self) -> None:
        user = self.create_user("foo@example.com", is_superuser=True)
        org = self.create_organization()
        self.login_as(user, superuser=True)
        response = self.client.put(
            self.path,
            data={
                "isSuperuserOrgAuth": True,
                "orgSlug": org.slug,
                "superuserAccessCategory": "for_unit_test",
                "superuserReason": "for testing",
            },
        )
        assert response.status_code == 200

    def test_org_auth_missing_slug(self) -> None:
        user = self.create_user("foo@example.com", is_superuser=True)
        self.login_as(user, superuser=True)
        response = self.client.put(
            self.path,
            data={
                "isSuperuserOrgAuth": True,
                "superuserAccessCategory": "for_unit_test",
                "superuserReason": "for testing",
            },
        )
        assert response.status_code == 400

    def test_org_auth_nonexistent_org(self) -> None:
        user = self.create_user("foo@example.com", is_superuser=True)
        self.login_as(user, superuser=True)
        response = self.client.put(
            self.path,
            data={
                "isSuperuserOrgAuth": True,
                "orgSlug": "does-not-exist",
                "superuserAccessCategory": "for_unit_test",
                "superuserReason": "for testing",
            },
        )
        assert response.status_code == 404

    def test_org_auth_expired_session(self) -> None:
        user = self.create_user("foo@example.com", is_superuser=True)
        self.login_as(user)
        response = self.client.put(
            self.path,
            data={
                "isSuperuserOrgAuth": True,
                "orgSlug": "some-org",
                "superuserAccessCategory": "for_unit_test",
                "superuserReason": "for testing",
            },
        )
        assert response.status_code == 403
        assert response.data["detail"]["code"] == "superuser-required"

    def test_org_auth_missing_reason(self) -> None:
        user = self.create_user("foo@example.com", is_superuser=True)
        org = self.create_organization()
        self.login_as(user, superuser=True)
        response = self.client.put(
            self.path,
            data={
                "isSuperuserOrgAuth": True,
                "orgSlug": org.slug,
            },
        )
        assert response.status_code == 400

    def test_org_auth_non_superuser(self) -> None:
        user = self.create_user("foo@example.com", is_superuser=False)
        self.login_as(user)
        response = self.client.put(
            self.path,
            data={
                "isSuperuserOrgAuth": True,
                "orgSlug": "some-org",
                "superuserAccessCategory": "for_unit_test",
                "superuserReason": "for testing",
            },
        )
        # Falls through to normal auth flow which needs password/u2f
        assert response.status_code == 400


@control_silo_test
class AuthLogoutEndpointTest(APITestCase):
    path = "/api/0/auth/"

    def test_logged_in(self) -> None:
        user = self.create_user("foo@example.com")
        self.login_as(user)
        response = self.client.delete(self.path)
        assert response.status_code == 204
        assert list(self.client.session.keys()) == []

    def test_logged_out(self) -> None:
        user = self.create_user("foo@example.com")
        self.login_as(user)
        response = self.client.delete(self.path)
        assert response.status_code == 204
        assert list(self.client.session.keys()) == []
        updated = type(user).objects.get(pk=user.id)
        assert updated.session_nonce != user.session_nonce


@control_silo_test
class AuthLogoutEndpointDemoUserTest(APITestCase):
    path = "/api/0/auth/"

    def setUp(self) -> None:
        self.normal_user = self.create_user("foo@example.com")
        self.readonly_user = self.create_user("bar@example.com")

    def test_log_out_single_session(self) -> None:
        with override_options(
            {"demo-mode.enabled": True, "demo-mode.users": [self.readonly_user.id]}
        ):
            self.login_as(self.normal_user)
            response = self.client.delete(self.path)
            assert response.status_code == 204
            assert list(self.client.session.keys()) == []

            self.login_as(self.readonly_user)
            response = self.client.delete(self.path)
            assert response.status_code == 204
            assert list(self.client.session.keys()) == []

    def test_log_out_all_sessions(self) -> None:
        with override_options(
            {"demo-mode.enabled": True, "demo-mode.users": [self.readonly_user.id]}
        ):
            self.login_as(self.normal_user)
            response = self.client.delete(self.path, {"all": True})
            assert response.status_code == 204
            assert list(self.client.session.keys()) == []

            self.login_as(self.readonly_user)
            response = self.client.delete(self.path, {"all": True})
            assert response.status_code == 403
            assert len(list(self.client.session.keys())) > 0
