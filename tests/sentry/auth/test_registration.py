from datetime import UTC, datetime, timedelta
from unittest import mock

from django.contrib.auth.hashers import check_password

from sentry.auth.email_verification import DEFAULT_MAX_AGE_MINUTES
from sentry.auth.registration import (
    clear_pending_password_signup_session,
    complete_pending_password_signup,
    create_password_user,
    create_pending_password_signup,
    get_pending_password_signup,
    send_pending_password_signup_verification,
)
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.silo import control_silo_test
from sentry.users.models.pending_user import PendingUser
from sentry.users.models.useremail import UserEmail

NOW = datetime(2024, 1, 15, 12, 0, tzinfo=UTC)


@control_silo_test
class CreatePasswordUserTest(TestCase):
    def test_creates_unverified_user(self) -> None:
        user = create_password_user(email="new@example.com", name="New User", password="hunter22")

        assert user.username == "new@example.com"
        assert user.email_unique == "new@example.com"
        assert user.name == "New User"
        assert user.check_password("hunter22")
        assert not UserEmail.objects.get(user=user, email="new@example.com").is_verified

    def test_marks_primary_email_verified(self) -> None:
        user = create_password_user(
            email="new@example.com", name="New User", password="hunter22", email_verified=True
        )

        assert UserEmail.objects.get(user=user, email="new@example.com").is_verified


@control_silo_test
@freeze_time(NOW)
class CreatePendingPasswordSignupTest(TestCase):
    def test_stores_hashed_password_and_form_data(self) -> None:
        pending = create_pending_password_signup(
            email="new@example.com",
            name="New User",
            password="hunter22",
            organization_name="Acme",
            data_storage_location="us",
            subscribe=True,
        )

        pending.refresh_from_db()
        assert pending.email == "new@example.com"
        assert pending.name == "New User"
        assert pending.password != "hunter22"
        assert check_password("hunter22", pending.password)
        assert pending.organization_name == "Acme"
        assert pending.data_storage_location == "us"
        assert pending.subscribe is True
        assert pending.expires_at == NOW + timedelta(minutes=DEFAULT_MAX_AGE_MINUTES)

    def test_resubmission_replaces_record_with_new_id(self) -> None:
        # A resubmitted signup for the same email must not reuse the old ID, or a
        # session holding the first ID could complete signup with the second password.
        first = create_pending_password_signup(
            email="new@example.com", name="First", password="first-password"
        )
        second = create_pending_password_signup(
            email="new@example.com", name="Second", password="second-password"
        )

        assert second.id != first.id
        assert list(PendingUser.objects.filter(email="new@example.com")) == [second]
        assert (
            get_pending_password_signup(pending_user_id=first.id, verified_email="new@example.com")
            is None
        )


@control_silo_test
@freeze_time(NOW)
class GetPendingPasswordSignupTest(TestCase):
    def setUp(self) -> None:
        self.pending = create_pending_password_signup(
            email="new@example.com", name="New User", password="hunter22"
        )

    def test_returns_matching_record(self) -> None:
        assert (
            get_pending_password_signup(
                pending_user_id=self.pending.id, verified_email="new@example.com"
            )
            == self.pending
        )

    def test_rejects_different_verified_email(self) -> None:
        assert (
            get_pending_password_signup(
                pending_user_id=self.pending.id, verified_email="other@example.com"
            )
            is None
        )

    def test_rejects_expired_record(self) -> None:
        with freeze_time(NOW + timedelta(minutes=DEFAULT_MAX_AGE_MINUTES, seconds=1)):
            assert (
                get_pending_password_signup(
                    pending_user_id=self.pending.id, verified_email="new@example.com"
                )
                is None
            )


@control_silo_test
@freeze_time(NOW)
class CompletePendingPasswordSignupTest(TestCase):
    def test_creates_verified_user_and_consumes_pending_record(self) -> None:
        pending = create_pending_password_signup(
            email="new@example.com", name="New User", password="hunter22"
        )

        user = complete_pending_password_signup(
            email=pending.email, name=pending.name, password_hash=pending.password
        )

        assert user.username == "new@example.com"
        assert user.name == "New User"
        assert user.password == pending.password
        assert user.check_password("hunter22")
        assert user.last_password_change == NOW
        assert user.is_password_expired is False
        assert UserEmail.objects.get(user=user, email="new@example.com").is_verified
        assert not PendingUser.objects.filter(email="new@example.com").exists()


@control_silo_test
@freeze_time(NOW)
class PendingPasswordSignupSessionTest(TestCase):
    def setUp(self) -> None:
        self.pending = create_pending_password_signup(
            email="new@example.com", name="New User", password="hunter22"
        )
        self.request = self.make_request()

    @mock.patch("sentry.auth.registration.send_signup_verification_email")
    def test_send_verification_tracks_pending_signup_in_session(
        self, mock_send: mock.MagicMock
    ) -> None:
        send_pending_password_signup_verification(
            self.request, self.pending, url_name="sentry-signup-verify-email", email_hash="abc123"
        )

        mock_send.assert_called_once_with(
            email="new@example.com",
            url_name="sentry-signup-verify-email",
            max_age_minutes=DEFAULT_MAX_AGE_MINUTES,
            email_hash="abc123",
        )
        # Sessions from signups already in flight use these literal keys.
        assert self.request.session["pending_signup_verification_email"] == "new@example.com"
        assert self.request.session["pending_user_id"] == self.pending.id

    @mock.patch("sentry.auth.registration.send_signup_verification_email")
    def test_clear_session_removes_pending_signup(self, mock_send: mock.MagicMock) -> None:
        send_pending_password_signup_verification(
            self.request, self.pending, url_name="sentry-signup-verify-email"
        )
        self.request.session["unrelated"] = "kept"

        clear_pending_password_signup_session(self.request)

        assert "pending_signup_verification_email" not in self.request.session
        assert "pending_user_id" not in self.request.session
        assert self.request.session["unrelated"] == "kept"

    def test_clear_session_without_pending_signup(self) -> None:
        clear_pending_password_signup_session(self.request)

        assert "pending_user_id" not in self.request.session
