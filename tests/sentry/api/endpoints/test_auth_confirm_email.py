from datetime import timedelta
from typing import Any
from unittest.mock import MagicMock, patch

from django.urls import reverse
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.test import APIClient

from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.silo import control_silo_test
from sentry.users.models.useremail import UserEmail


@control_silo_test
@freeze_time("2026-03-15 12:00:00")
class AuthConfirmEmailEndpointTest(APITestCase):
    endpoint = "sentry-api-0-auth-confirm-email"

    def setUp(self) -> None:
        super().setUp()
        self.user_email = UserEmail.objects.create(user=self.user, email="new@example.com")
        self.login_as(self.user)

    def lookup(self, token: str | None = None, user_id: int | None = None) -> Response:
        response: Response[Any] = self.client.get(
            reverse(self.endpoint),
            data={
                "userId": str(user_id or self.user.id),
                "token": token or self.user_email.validation_hash,
            },
        )
        return response

    def confirm(self, token: str | None = None, user_id: int | None = None) -> Response:
        response: Response[Any] = self.client.post(
            reverse(self.endpoint),
            data={
                "userId": str(user_id or self.user.id),
                "token": token or self.user_email.validation_hash,
            },
        )
        return response

    def test_lookup(self) -> None:
        response = self.lookup()

        assert response.status_code == 200
        assert response.data == {"valid": True, "email": "new@example.com"}
        self.user_email.refresh_from_db()
        assert not self.user_email.is_verified

    def test_lookup_invalid_token(self) -> None:
        response = self.lookup(token="WrongValidationHashRightHere1234")

        assert response.status_code == 200
        assert response.data == {"valid": False, "email": None}

    def test_lookup_expired_token(self) -> None:
        self.user_email.update(date_hash_added=timezone.now() - timedelta(hours=49))

        response = self.lookup()

        assert response.status_code == 200
        assert response.data == {"valid": False, "email": None}

    def test_lookup_another_users_token(self) -> None:
        other_user = self.create_user()
        other_email = UserEmail.objects.create(user=other_user, email="other@example.com")

        response = self.lookup(user_id=other_user.id, token=other_email.validation_hash)

        assert response.status_code == 200
        assert response.data == {"valid": False, "email": None}

    def test_lookup_requires_user_and_token(self) -> None:
        response = self.client.get(reverse(self.endpoint))

        assert response.status_code == 400
        assert set(response.data) == {"userId", "token"}

    def test_lookup_requires_authentication(self) -> None:
        self.client.logout()

        response = self.lookup()

        assert response.status_code == 403

    @patch(
        "sentry.api.endpoints.auth_confirm_email.ratelimiter.backend.is_limited",
        return_value=True,
    )
    def test_lookup_rate_limited(self, is_limited: MagicMock) -> None:
        response = self.lookup()

        assert response.status_code == 429

    @patch("sentry.api.endpoints.auth_confirm_email.email_verified.send")
    def test_confirm(self, email_verified_send: MagicMock) -> None:
        response = self.confirm()

        assert response.status_code == 204
        self.user_email.refresh_from_db()
        assert self.user_email.is_verified
        assert self.user_email.validation_hash == ""
        email_verified_send.assert_called_once_with(email="new@example.com", sender=self.user_email)

    def test_confirm_token_only_works_once(self) -> None:
        token = self.user_email.validation_hash
        assert self.confirm(token=token).status_code == 204

        response = self.confirm(token=token)

        assert response.status_code == 400
        assert response.data == {"detail": "Invalid or expired email confirmation link"}

    def test_confirm_invalid_token(self) -> None:
        response = self.confirm(token="WrongValidationHashRightHere1234")

        assert response.status_code == 400
        self.user_email.refresh_from_db()
        assert not self.user_email.is_verified

    def test_confirm_expired_token(self) -> None:
        self.user_email.update(date_hash_added=timezone.now() - timedelta(hours=49))

        response = self.confirm()

        assert response.status_code == 400
        self.user_email.refresh_from_db()
        assert not self.user_email.is_verified

    def test_confirm_userid_mismatch(self) -> None:
        # An attacker adds the victim's address to their own account and
        # sends the confirmation link to the victim, who is signed in.
        victim = self.create_user(email="victim@example.com")
        attacker_email = UserEmail.objects.create(user=self.user, email="victim@example.com")
        self.login_as(victim)

        response = self.confirm(user_id=self.user.id, token=attacker_email.validation_hash)

        assert response.status_code == 400
        attacker_email.refresh_from_db()
        assert not attacker_email.is_verified

    def test_confirm_requires_authentication(self) -> None:
        self.client.logout()

        response = self.confirm()

        assert response.status_code == 403
        self.user_email.refresh_from_db()
        assert not self.user_email.is_verified

    def test_confirm_rejects_api_token(self) -> None:
        self.client.logout()
        token = self.create_user_auth_token(self.user, scope_list=["member:read"])

        response = self.client.post(
            reverse(self.endpoint),
            data={"userId": str(self.user.id), "token": self.user_email.validation_hash},
            HTTP_AUTHORIZATION=f"Bearer {token.token}",
        )

        assert response.status_code == 403
        self.user_email.refresh_from_db()
        assert not self.user_email.is_verified

    def test_confirm_requires_csrf_token(self) -> None:
        client = APIClient(enforce_csrf_checks=True)
        client.force_login(self.user)

        response = client.post(
            reverse(self.endpoint),
            data={"userId": str(self.user.id), "token": self.user_email.validation_hash},
        )

        assert response.status_code == 403
        self.user_email.refresh_from_db()
        assert not self.user_email.is_verified

    @patch(
        "sentry.api.endpoints.auth_confirm_email.ratelimiter.backend.is_limited",
        return_value=True,
    )
    def test_confirm_rate_limited(self, is_limited: MagicMock) -> None:
        response = self.confirm()

        assert response.status_code == 429
        self.user_email.refresh_from_db()
        assert not self.user_email.is_verified
