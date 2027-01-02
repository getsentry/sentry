from __future__ import annotations

from datetime import timedelta
from typing import Any
from unittest import mock

from django.conf import settings
from django.test import override_settings
from django.urls import reverse

from sentry.auth.email_verification import verify_signup_link
from sentry.auth.signup_verification_code import issue_signup_code
from sentry.testutils.cases import TestCase
from sentry.testutils.silo import control_silo_test
from sentry.utils.http import absolute_uri
from sentry.web.frontend.signup_email_verification import (
    PENDING_EXPIRY_TEXT_SESSION_KEY,
    PENDING_VERIFICATION_CODE_SESSION_KEY,
    PENDING_VERIFICATION_SESSION_KEY,
)

SIGNUP_URL = "https://test.sentry.io/signup/"


@control_silo_test
@override_settings(SENTRY_SIGNUP_URL=SIGNUP_URL)
class SignupVerificationPendingViewTest(TestCase):
    def _get_url(self) -> str:
        return reverse("sentry-signup-verify-email-pending")

    def test_renders_with_session_data(self) -> None:
        session = self.client.session
        session[PENDING_VERIFICATION_SESSION_KEY] = "user@example.com"
        session.save()
        self.client.cookies[settings.SESSION_COOKIE_NAME] = session.session_key or ""

        response = self.client.get(self._get_url())

        assert response.status_code == 200
        assert b"user@example.com" in response.content
        assert b"2 hours" in response.content

    def test_renders_with_expiry_from_session(self) -> None:
        session = self.client.session
        session[PENDING_VERIFICATION_SESSION_KEY] = "user@example.com"
        session[PENDING_EXPIRY_TEXT_SESSION_KEY] = 60
        session.save()
        self.client.cookies[settings.SESSION_COOKIE_NAME] = session.session_key or ""

        response = self.client.get(self._get_url())

        assert response.status_code == 200
        assert b"user@example.com" in response.content
        assert b"1 hour" in response.content
        assert b"2 hours" not in response.content

    def test_redirects_without_session_data(self) -> None:
        response = self.client.get(self._get_url())

        assert response.status_code == 302
        assert response["Location"] == SIGNUP_URL


@control_silo_test
@override_settings(SENTRY_SIGNUP_URL=SIGNUP_URL)
class SignupVerificationCodeTest(TestCase):
    email = "user@example.com"
    url_name = "sentry-signup-verify-email-sso"

    def _start_signup(self, with_code: bool = True) -> str:
        session = self.client.session
        session[PENDING_VERIFICATION_SESSION_KEY] = self.email
        code = ""
        if with_code:
            issued = issue_signup_code(self.email, timedelta(minutes=120))
            session[PENDING_VERIFICATION_CODE_SESSION_KEY] = {
                "verification_id": issued.verification_id,
                "url_name": self.url_name,
            }
            code = issued.code
        session.save()
        self.client.cookies[settings.SESSION_COOKIE_NAME] = session.session_key or ""
        return code

    def _post_code(self, code: str) -> Any:
        return self.client.post(reverse("sentry-signup-verify-email-pending"), {"code": code})

    def test_shows_code_form_when_email_has_code(self) -> None:
        self._start_signup()

        response = self.client.get(reverse("sentry-signup-verify-email-pending"))

        assert b'autocomplete="one-time-code"' in response.content

    def test_hides_code_form_for_link_only_signup(self) -> None:
        self._start_signup(with_code=False)

        response = self.client.get(reverse("sentry-signup-verify-email-pending"))

        assert b'name="code"' not in response.content

    def test_correct_code_continues_through_link_view(self) -> None:
        code = self._start_signup()

        response = self._post_code(code.lower())

        assert response.status_code == 302
        prefix = absolute_uri("/auth/signup/verify-email/sso/")
        assert response["Location"].startswith(prefix)
        signed_data = response["Location"].removeprefix(prefix).rstrip("/")
        assert verify_signup_link(signed_data)["email"] == self.email
        assert PENDING_VERIFICATION_CODE_SESSION_KEY not in self.client.session

    def test_wrong_code_shows_error(self) -> None:
        code = self._start_signup()
        wrong = "".join(reversed(code)) if code != code[::-1] else "ZZZZZZZZ"

        response = self._post_code(wrong)

        assert response.status_code == 400
        assert b"That code didn&#x27;t work" in response.content
        assert PENDING_VERIFICATION_CODE_SESSION_KEY in self.client.session

    def test_link_only_signup_rejects_code(self) -> None:
        self._start_signup(with_code=False)

        response = self._post_code("ABCD2345")

        assert response.status_code == 302
        assert response["Location"] == reverse("sentry-signup-verify-email-pending")

    @mock.patch("sentry.web.frontend.signup_verification_pending.ratelimiter.backend.is_limited")
    def test_rate_limited(self, mock_is_limited: mock.MagicMock) -> None:
        mock_is_limited.return_value = True
        code = self._start_signup()

        response = self._post_code(code)

        assert response.status_code == 400
        assert b"Too many attempts" in response.content

    def test_post_without_pending_signup_redirects(self) -> None:
        response = self._post_code("ABCD2345")

        assert response.status_code == 302
        assert response["Location"] == SIGNUP_URL
