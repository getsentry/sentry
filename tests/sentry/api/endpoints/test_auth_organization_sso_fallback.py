import re
from collections.abc import Generator
from typing import Any
from unittest.mock import patch

import pytest
from django.core import mail
from django.test import override_settings
from django.urls import reverse
from redis.exceptions import RedisError
from rest_framework.response import Response
from rest_framework.test import APIClient

from sentry import audit_log
from sentry.auth.authenticators.totp import TotpInterface
from sentry.models.auditlogentry import AuditLogEntry
from sentry.models.authidentity import AuthIdentity
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers import override_options
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import no_silo_test
from sentry.users.models.user import User
from sentry.utils.auth import SSO_EXPIRY_TIME


@no_silo_test
class AuthOrganizationSsoFallbackTest(APITestCase):
    endpoint = "sentry-api-0-auth-organization-sso-fallback"
    method = "post"

    @pytest.fixture(autouse=True)
    def enable_fallback(self) -> Generator[None]:
        with (
            override_options({"auth.sso-owner-fallback.rollout-rate": 1.0}),
            # Tests keep emails in memory, which counts as having no outgoing email.
            override_settings(SENTRY_SMTP_DISABLED_BACKENDS=frozenset()),
        ):
            yield

    def setUp(self) -> None:
        self.owner = self.create_user("owner@example.com")
        self.organization = self.create_organization(name="Acme", slug="acme", owner=self.owner)
        self.auth_provider = self.create_auth_provider(
            organization_id=self.organization.id, provider="dummy"
        )
        self.login_as(self.owner)

    def add_owner(self, email: str) -> User:
        user = self.create_user(email)
        self.create_member(organization=self.organization, user=user, role="owner")
        return user

    def link_sso(self, user: User) -> None:
        self.create_auth_identity(auth_provider=self.auth_provider, user=user, ident=user.email)

    def open_organization(self) -> Response:
        return self.client.get(
            reverse("sentry-api-0-organization-details", args=[self.organization.slug])
        )

    def config(self) -> dict[str, Any]:
        return self.client.get(
            reverse("sentry-api-0-auth-organization-config", args=[self.organization.slug])
        ).data

    def start(self, **kwargs: str) -> Response:
        with self.tasks():
            return self.get_response(self.organization.slug, **kwargs)

    def verify(self, code: str) -> Response:
        with self.tasks(), outbox_runner():
            return self.client.post(reverse("sentry-api-0-auth-login-verify"), data={"code": code})

    def pass_second_factor(self) -> Response:
        with (
            self.tasks(),
            outbox_runner(),
            patch.object(TotpInterface, "validate_otp", return_value=True),
        ):
            return self.client.post(
                reverse("sentry-api-0-auth-2fa"), data={"method": "totp", "otp": "123456"}
            )

    def emailed_code(self) -> str:
        match = re.search(r"^\d{8}$", str(mail.outbox[-1].body), re.MULTILINE)
        assert match is not None
        return match.group()

    def assert_needs_sso(self) -> None:
        response = self.open_organization()
        assert response.status_code == 401
        assert response.data["detail"]["code"] == "sso-required"

    def test_owner_is_sent_to_sso_first(self) -> None:
        self.assert_needs_sso()

        config = self.config()
        assert config["memberAuthenticated"] is False
        assert config["canSkipSso"] is True

        page = self.client.get(f"/organizations/{self.organization.slug}/issues/")
        assert page.status_code == 302
        assert page["Location"].startswith(f"/auth/login/{self.organization.slug}/")

    def test_continues_with_emailed_code(self) -> None:
        response = self.start(next=f"/settings/{self.organization.slug}/auth/")

        assert response.status_code == 202
        assert response.data == {
            "emailVerificationRequired": True,
            "maskedEmail": "o***@example.com",
        }
        self.assert_needs_sso()

        assert self.verify("00000000").status_code == 400
        self.assert_needs_sso()

        response = self.verify(self.emailed_code())
        assert response.status_code == 200
        assert response.data["nextUri"] == f"/settings/{self.organization.slug}/auth/"
        assert self.open_organization().status_code == 200
        config = self.config()
        assert config["memberAuthenticated"] is True
        assert config["canSkipSso"] is False

    def test_continues_with_second_factor(self) -> None:
        TotpInterface().enroll(self.owner)

        response = self.start()

        assert response.status_code == 202
        assert response.data == {"mfaRequired": True, "mfaMethods": [{"id": "totp"}]}
        assert len(mail.outbox) == 0
        self.assert_needs_sso()

        response = self.pass_second_factor()
        assert response.status_code == 200
        assert response.data["nextUri"] == f"/organizations/{self.organization.slug}/issues/"
        assert self.open_organization().status_code == 200

    def test_asks_for_second_factor_again_after_sign_in(self) -> None:
        TotpInterface().enroll(self.owner)
        self.session["mfa"] = str(self.owner.id)
        self.save_session()

        assert self.start().status_code == 202
        self.assert_needs_sso()

    def test_continues_when_the_owner_cannot_verify(self) -> None:
        with override_settings(
            SENTRY_SMTP_DISABLED_BACKENDS=frozenset(
                {"django.core.mail.backends.locmem.EmailBackend"}
            )
        ):
            response = self.start()

        assert response.status_code == 200
        assert self.open_organization().status_code == 200

    def test_tells_owners_and_the_audit_log(self) -> None:
        self.add_owner("other-owner@example.com")
        self.create_member(
            organization=self.organization, user=self.create_user("member@example.com")
        )
        self.start()
        code = self.emailed_code()
        mail.outbox.clear()

        self.verify(code)

        assert sorted(message.to[0] for message in mail.outbox) == [
            "other-owner@example.com",
            "owner@example.com",
        ]
        assert mail.outbox[0].subject.endswith("An owner signed in to Acme without SSO")
        body = str(mail.outbox[0].body)
        assert body.startswith("owner@example.com signed in to Acme without SSO.")
        assert "IP address: 127.0.0.1" in body
        assert f"/settings/{self.organization.slug}/audit-log/" in body
        entry = AuditLogEntry.objects.get(
            organization_id=self.organization.id, event=audit_log.get_event_id("SSO_SKIP")
        )
        assert entry.actor_id == self.owner.id
        assert entry.ip_address == "127.0.0.1"
        assert audit_log.get(entry.event).render(entry) == "signed in without SSO"

    def test_wrong_code_tells_nobody(self) -> None:
        self.start()
        mail.outbox.clear()

        self.verify("00000000")

        assert len(mail.outbox) == 0
        assert not AuditLogEntry.objects.filter(event=audit_log.get_event_id("SSO_SKIP")).exists()

    def test_applies_to_one_organization(self) -> None:
        other = self.create_organization(owner=self.owner)
        self.create_auth_provider(organization_id=other.id, provider="dummy")
        self.start()
        self.verify(self.emailed_code())

        response = self.client.get(reverse("sentry-api-0-organization-details", args=[other.slug]))

        assert response.status_code == 401

    def test_applies_to_one_session(self) -> None:
        self.start()
        self.verify(self.emailed_code())

        self.client = APIClient()
        self.login_as(self.owner)

        self.assert_needs_sso()

    def test_ends_when_another_owner_links_sso(self) -> None:
        self.start()
        self.verify(self.emailed_code())

        self.link_sso(self.add_owner("other-owner@example.com"))

        self.assert_needs_sso()
        assert self.config()["canSkipSso"] is False
        assert self.start().status_code == 403

    def test_expires_like_sso(self) -> None:
        with freeze_time("2026-01-05 12:00:00") as frozen_time:
            self.login_as(self.owner)
            self.start()
            self.verify(self.emailed_code())
            frozen_time.shift(SSO_EXPIRY_TIME.total_seconds() - 1)
            assert self.open_organization().status_code == 200
            frozen_time.shift(2)
            self.assert_needs_sso()

    def test_other_sign_in_does_not_finish_an_earlier_request(self) -> None:
        self.start()
        self.session.set_test_cookie()
        self.save_session()
        with self.tasks(), override_options({"auth.sign-in-verification.rollout-rate": 1.0}):
            response = self.client.post(
                reverse("sentry-api-0-auth-login"),
                data={"username": self.owner.username, "password": "admin"},
            )
        assert response.data["emailVerificationRequired"] is True

        assert self.verify(self.emailed_code()).status_code == 200

        self.assert_needs_sso()

    def test_cancelled_second_factor_does_not_continue(self) -> None:
        TotpInterface().enroll(self.owner)
        self.start()

        self.client.delete(reverse("sentry-api-0-auth-2fa"))

        assert self.pass_second_factor().status_code == 401
        self.assert_needs_sso()

    def test_code_cannot_be_sent(self) -> None:
        with patch("sentry.auth.sign_in_verification._redis_client", side_effect=RedisError):
            response = self.start()

        assert response.status_code == 503
        self.assert_needs_sso()

    def test_keeps_the_page_the_owner_came_from(self) -> None:
        self.session["_next"] = f"/settings/{self.organization.slug}/members/"
        self.save_session()

        # Asking for another code keeps it too.
        self.start()
        self.start()
        response = self.verify(self.emailed_code())

        assert response.data["nextUri"] == f"/settings/{self.organization.slug}/members/"

    def test_rejects_external_destination(self) -> None:
        self.start(next="https://evil.example.com/")

        response = self.verify(self.emailed_code())

        assert response.data["nextUri"] == f"/organizations/{self.organization.slug}/issues/"

    def test_rejects_people_who_cannot_skip_sso(self) -> None:
        manager = self.create_user("manager@example.com")
        self.create_member(organization=self.organization, user=manager, role="manager")
        linked_owner = self.add_owner("linked-owner@example.com")
        self.link_sso(linked_owner)

        for user in (manager, linked_owner, self.owner):
            self.login_as(user)
            response = self.start()
            assert response.status_code == 403
            assert response.data == {
                "detail": "This organization requires SSO. Sign in with SSO to continue."
            }
        assert len(mail.outbox) == 0

    def test_linked_owner_with_expired_session_cannot_skip_sso(self) -> None:
        self.link_sso(self.owner)

        assert self.config()["canSkipSso"] is False
        assert self.start().status_code == 403

    def test_rejects_outsiders_and_anonymous_requests(self) -> None:
        self.login_as(self.create_user("outsider@example.com"))
        assert self.start().status_code == 404

        self.client = APIClient()
        assert self.start().status_code == 401

    def test_rejects_tokens(self) -> None:
        token = self.create_user_auth_token(user=self.owner, scope_list=["org:admin"])
        self.client = APIClient()

        response = self.get_response(
            self.organization.slug, extra_headers={"HTTP_AUTHORIZATION": f"Bearer {token.token}"}
        )

        assert response.status_code == 401

    def test_requires_csrf_token(self) -> None:
        client = APIClient(enforce_csrf_checks=True)
        client.cookies.update(self.client.cookies)
        self.client = client

        assert self.start().status_code == 403

    def test_not_asked_when_rolled_back(self) -> None:
        with override_options({"auth.sso-owner-fallback.rollout-rate": 0.0}):
            assert self.open_organization().status_code == 200
            assert self.config()["canSkipSso"] is False

    def test_not_asked_when_sso_is_optional(self) -> None:
        AuthIdentity.objects.all().delete()
        self.auth_provider.flags.allow_unlinked = True
        with outbox_runner():
            self.auth_provider.save()

        assert self.open_organization().status_code == 200
        assert self.config()["canSkipSso"] is False
