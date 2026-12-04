from __future__ import annotations

import time
from datetime import timedelta
from typing import Any
from unittest import mock

from django.conf import settings
from django.db import IntegrityError
from django.http import HttpRequest
from django.http.response import HttpResponseBase
from django.test import override_settings
from django.urls import path, reverse
from django.utils import timezone
from django.views.generic import RedirectView

from sentry.auth.email_verification import PENDING_VERIFICATION_SESSION_KEY, hash_email
from sentry.auth.registration import PENDING_USER_ID_SESSION_KEY, create_pending_password_signup
from sentry.testutils.cases import TestCase
from sentry.testutils.silo import control_silo_test
from sentry.users.models.pending_user import PendingUser
from sentry.users.models.user import User
from sentry.users.models.useremail import UserEmail
from sentry.utils.signing import sign
from sentry.web.frontend.base import control_silo_view
from sentry.web.frontend.password_signup_verification import PasswordSignupVerificationView
from sentry.web.frontend.signup_email_verification import BaseSignupVerificationView

SIGNUP_URL = "https://test.sentry.io/signup/"


@control_silo_view
class _TestVerificationView(BaseSignupVerificationView):
    def handle_verified_email(self, request: HttpRequest, email: str) -> HttpResponseBase:
        return self.redirect(SIGNUP_URL)


# The two stub verification routes use different names for the same view class.
# signup_method is derived from request.resolver_match.url_name, so hitting each one
# should produce a different signup_method — that's what distinguishes it from a
# hardcoded class attribute.
urlpatterns = [
    path("auth/login/", RedirectView.as_view(url="/"), name="sentry-login"),
    path(
        "auth/signup/verify-email/password/<signed_data>/",
        PasswordSignupVerificationView.as_view(),
        name="test-password-signup-verification",
    ),
    path(
        "auth/signup/verify-email/test/<signed_data>/",
        _TestVerificationView.as_view(),
        name="test-signup-verify-email",
    ),
    path(
        "auth/signup/verify-email/test-alt/<signed_data>/",
        _TestVerificationView.as_view(),
        name="test-signup-verify-email-alt",
    ),
]


def _make_signed_blob(email: str = "test@example.com", expires_at: float | None = None) -> str:
    if expires_at is None:
        expires_at = time.time() + 3600
    return sign(salt=settings.SIGNUP_VERIFICATION_EMAIL_SALT, email=email, expires_at=expires_at)


@control_silo_test
@override_settings(
    SENTRY_SIGNUP_URL=SIGNUP_URL,
    ROOT_URLCONF="tests.sentry.web.frontend.test_signup_email_verification",
)
class BaseSignupVerificationViewTest(TestCase):
    def _get_path(self, signed_data: str, url_name: str = "test-signup-verify-email") -> str:
        return reverse(url_name, args=[signed_data])

    def _get_with_session(
        self,
        email: str = "test@example.com",
        url_name: str = "test-signup-verify-email",
        **blob_kwargs: Any,
    ) -> Any:
        session = self.client.session
        session["pending_signup_verification_email"] = email
        session.save()
        assert session.session_key is not None
        self.client.cookies[settings.SESSION_COOKIE_NAME] = session.session_key

        signed = _make_signed_blob(email=email, **blob_kwargs)

        return self.client.get(self._get_path(signed, url_name=url_name))

    def test_expired_link_renders_error_page(self) -> None:
        resp = self._get_with_session(expires_at=time.time() - 1)
        assert resp.status_code == 400
        assert "Link expired" in resp.content.decode()

    def test_tampered_signature_renders_error_page(self) -> None:
        resp = self.client.get(self._get_path("totally-bogus-data"))
        assert resp.status_code == 400
        assert "Verification error" in resp.content.decode()

    def test_email_mismatch_renders_error_page(self) -> None:
        session = self.client.session
        session["pending_signup_verification_email"] = "other@example.com"
        session.save()
        assert session.session_key is not None
        self.client.cookies[settings.SESSION_COOKIE_NAME] = session.session_key

        resp = self.client.get(self._get_path(_make_signed_blob(email="attacker@example.com")))
        assert resp.status_code == 400

    def test_no_pending_email_in_session_renders_error_page(self) -> None:
        resp = self.client.get(self._get_path(_make_signed_blob()))
        assert resp.status_code == 400

    def test_valid_link_redirects(self) -> None:
        resp = self._get_with_session(email="user@example.com")
        assert resp.status_code == 302

    @mock.patch("sentry.web.frontend.signup_email_verification.logger")
    def test_signup_method_reflects_resolved_url_name(self, mock_logger: mock.MagicMock) -> None:
        resp = self._get_with_session(email="user@example.com", url_name="test-signup-verify-email")
        assert resp.status_code == 302
        mock_logger.info.assert_any_call(
            "signup_verification.clicked",
            extra={
                "email_hash": hash_email("user@example.com"),
                "outcome": "success",
                "signup_method": "test-signup-verify-email",
            },
        )

        resp = self._get_with_session(
            email="other-user@example.com", url_name="test-signup-verify-email-alt"
        )
        assert resp.status_code == 302
        mock_logger.info.assert_any_call(
            "signup_verification.clicked",
            extra={
                "email_hash": hash_email("other-user@example.com"),
                "outcome": "success",
                "signup_method": "test-signup-verify-email-alt",
            },
        )


@control_silo_test
@override_settings(ROOT_URLCONF="tests.sentry.web.frontend.test_signup_email_verification")
class PasswordSignupVerificationViewTest(TestCase):
    email = "test@example.com"
    password = "example-password"

    def _start_signup(self) -> PendingUser:
        return create_pending_password_signup(
            email=self.email, name="Test User", password=self.password
        )

    def _verify(self, pending_user_id: int | None = None) -> HttpResponseBase:
        session = self.client.session
        session[PENDING_VERIFICATION_SESSION_KEY] = self.email
        if pending_user_id is not None:
            session[PENDING_USER_ID_SESSION_KEY] = pending_user_id

        session["_next"] = "/account/settings/"
        session.save()
        assert session.session_key is not None
        self.client.cookies[settings.SESSION_COOKIE_NAME] = session.session_key
        return self.client.get(
            reverse("test-password-signup-verification", args=[_make_signed_blob(self.email)])
        )

    def test_no_pending_user_in_session(self) -> None:
        response = self._verify()
        assert response.status_code == 400
        assert "Could not find your signup data" in response.content.decode()

    def test_pending_user_missing(self) -> None:
        response = self._verify(pending_user_id=99999)
        assert response.status_code == 400
        assert "Could not find your signup data" in response.content.decode()

    def test_pending_user_expired(self) -> None:
        pending = self._start_signup()
        pending.update(expires_at=timezone.now() - timedelta(minutes=1))

        response = self._verify(pending.id)
        assert response.status_code == 400
        assert "expired" in response.content.decode()

    def test_verifies_account_and_consumes_pending_signup(self) -> None:
        pending = self._start_signup()

        response = self._verify(pending.id)

        assert response.status_code == 302
        assert response["Location"] == "/account/settings/"
        user = User.objects.get(email=self.email)
        assert user.check_password(self.password)
        assert UserEmail.objects.get(user=user, email=self.email).is_verified
        assert not PendingUser.objects.filter(id=pending.id).exists()
        session = self.client.session
        assert session["_auth_user_id"] == str(user.id)
        assert PENDING_VERIFICATION_SESSION_KEY not in session
        assert PENDING_USER_ID_SESSION_KEY not in session

    @mock.patch(
        "sentry.web.frontend.password_signup_verification.complete_pending_password_signup",
        side_effect=IntegrityError("duplicate key value violates unique constraint"),
    )
    def test_duplicate_account_renders_error(self, mock_create: mock.MagicMock) -> None:
        pending = self._start_signup()

        response = self._verify(pending.id)

        assert response.status_code == 400
        assert "already exists" in response.content.decode()
