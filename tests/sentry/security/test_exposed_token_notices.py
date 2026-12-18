from collections.abc import Callable, Iterator
from typing import Any
from unittest.mock import patch

import pytest
from django.core import mail
from django.core.mail import EmailMessage, EmailMultiAlternatives
from django.db import DatabaseError
from django.utils import timezone

from sentry.models.apiapplication import ApiApplication
from sentry.models.apitoken import ApiToken
from sentry.models.organizationmapping import OrganizationMapping
from sentry.models.orgauthtoken import OrgAuthToken
from sentry.security import exposed_token_notices
from sentry.security.exposed_token_notices import (
    NoticeSummary,
    PreviewNotQueued,
    send_exposed_token_notices,
    send_preview_notice,
)
from sentry.security.exposed_tokens import ExposedToken, revoke_exposed_tokens
from sentry.security.models.exposedtokenrevocation import (
    ExposedTokenNotificationStatus,
    ExposedTokenRevocation,
)
from sentry.sentry_apps.models.sentry_app import SentryApp
from sentry.tasks.email import send_email_control
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.options import override_options
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import control_silo_test
from sentry.utils.security.orgauthtoken_token import generate_token, hash_token

REFERENCE = "SEC-1234"


@control_silo_test
class ExposedTokenNoticesTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(override_options({"system.security-email": "support@sentry.io"}))
        self.owner = self.create_user(email="owner@example.com")
        self.organization = self.create_organization(owner=self.owner, name="Acme & Sons")
        self.project = self.create_project(organization=self.organization, slug="frontend")
        self.create_member(
            organization=self.organization, user=self.create_user("member@example.com")
        )

    def create_org_token(self, organization_id: int, name: str) -> tuple[str, OrgAuthToken]:
        plaintext = generate_token("acme", "https://us.sentry.io")
        with outbox_runner():
            token = self.create_org_auth_token(
                organization_id=organization_id,
                name=name,
                token_hashed=hash_token(plaintext),
                token_last_characters=plaintext[-4:],
                scope_list=["org:ci"],
                created_by=self.owner,
                date_last_used=timezone.now(),
                project_last_used_id=self.project.id,
            )
        return plaintext, token

    def revoke(self, tokens: list[str]) -> None:
        with outbox_runner():
            revoke_exposed_tokens(
                [ExposedToken.from_plaintext(t) for t in tokens], reference=REFERENCE, dry_run=False
            )

    def test_one_notice_per_org_to_its_owners(self) -> None:
        first, first_token = self.create_org_token(self.organization.id, "ci")
        second, _ = self.create_org_token(self.organization.id, "deploys")
        self.revoke([first, second])

        with self.tasks():
            summary = send_exposed_token_notices(REFERENCE, dry_run=False)

        assert summary == NoticeSummary(sent=1)
        assert len(mail.outbox) == 1
        message = mail.outbox[0]
        assert message.to == ["owner@example.com"]
        assert message.subject.endswith("Sentry revoked exposed auth tokens for Acme & Sons")
        assert "Sentry revoked auth tokens for your organization Acme & Sons" in message.body
        assert "Revoked tokens (2):" in message.body
        assert f"/settings/{self.organization.slug}/audit-log/" in message.body
        assert "you're an owner of the Acme & Sons organization" in message.body
        assert '"ci"' in message.body and '"deploys"' in message.body
        assert f"ending in {first_token.token_last_characters}" in message.body
        assert f"SHA-256:   {first_token.token_hashed}" in message.body
        assert "Created:" in message.body and "by owner@example.com" in message.body
        assert "Scopes:    org:ci" in message.body
        assert "(project frontend)" in message.body
        assert message.body.count(f"/settings/{self.organization.slug}/auth-tokens/") == 1
        assert (
            "Questions? Contact support@sentry.io. Never include a token in your message."
            in message.body
        )
        rows = ExposedTokenRevocation.objects.all()
        assert {row.notification_status for row in rows} == {ExposedTokenNotificationStatus.SENT}
        assert all(row.notified_at is not None for row in rows)

    def test_personal_token_notice_goes_to_its_user(self) -> None:
        with outbox_runner():
            token = self.create_user_auth_token(self.owner)
        self.revoke([token.plaintext_token])

        with self.tasks():
            summary = send_exposed_token_notices(REFERENCE, dry_run=False)

        assert summary == NoticeSummary(sent=1)
        assert [m.to for m in mail.outbox] == [["owner@example.com"]]
        message = mail.outbox[0]
        assert message.subject.endswith("Sentry revoked exposed personal auth token")
        assert "Sentry revoked a personal auth token on your account" in message.body
        assert "Personal Token" in message.body
        assert "audit-log" not in message.body
        assert "this token belongs to your Sentry account" in message.body
        assert "shasum" not in message.body and "Get-FileHash" not in message.body

    def test_single_token_notice_uses_singular_copy(self) -> None:
        plaintext, _ = self.create_org_token(self.organization.id, "ci")
        self.revoke([plaintext])

        with self.tasks():
            send_exposed_token_notices(REFERENCE, dry_run=False)

        message = mail.outbox[0]
        assert message.subject.endswith("Sentry revoked exposed auth token for Acme & Sons")
        assert "Sentry revoked an auth token for your organization" in message.body
        assert "because it was publicly exposed. It no longer works" in message.body
        assert "Revoked token:" in message.body
        assert isinstance(message, EmailMultiAlternatives)
        html = message.alternatives[0][0]
        assert isinstance(html, str)
        assert f"/settings/{self.organization.slug}/audit-log/" in html
        assert "Revoked token</h4>" in html

    def test_dry_run_sends_nothing(self) -> None:
        plaintext, _ = self.create_org_token(self.organization.id, "ci")
        self.revoke([plaintext])

        with self.tasks():
            summary = send_exposed_token_notices(REFERENCE, dry_run=True)

        assert summary == NoticeSummary(sent=1)
        assert not mail.outbox
        assert (
            ExposedTokenRevocation.objects.get().notification_status
            == ExposedTokenNotificationStatus.PENDING
        )

    def test_rerun_only_sends_pending_notices(self) -> None:
        plaintext, _ = self.create_org_token(self.organization.id, "ci")
        self.revoke([plaintext])

        with self.tasks():
            send_exposed_token_notices(REFERENCE, dry_run=False)
            summary = send_exposed_token_notices(REFERENCE, dry_run=False)

        assert summary == NoticeSummary()
        assert len(mail.outbox) == 1

    def test_org_without_owners_is_counted_and_retried(self) -> None:
        ownerless = self.create_organization(name="Ownerless")
        plaintext, _ = self.create_org_token(ownerless.id, "ci")
        self.revoke([plaintext])

        with self.tasks():
            summary = send_exposed_token_notices(REFERENCE, dry_run=False)

        assert summary == NoticeSummary(no_recipients=1)
        assert not mail.outbox
        row = ExposedTokenRevocation.objects.get()
        assert row.notification_status == ExposedTokenNotificationStatus.NO_RECIPIENTS
        assert row.notified_at is None

        self.create_member(
            organization=ownerless, user=self.create_user("late@example.com"), role="owner"
        )
        with self.tasks():
            summary = send_exposed_token_notices(REFERENCE, dry_run=False)

        assert summary == NoticeSummary(sent=1)
        assert [m.to for m in mail.outbox] == [["late@example.com"]]

    def test_org_deleted_before_notices_is_counted_without_recipients(self) -> None:
        plaintext, _ = self.create_org_token(self.organization.id, "ci")
        self.revoke([plaintext])
        OrganizationMapping.objects.filter(organization_id=self.organization.id).delete()

        with self.tasks():
            summary = send_exposed_token_notices(REFERENCE, dry_run=False)

        assert summary == NoticeSummary(no_recipients=1)
        assert not mail.outbox

    def test_each_org_gets_only_its_own_notice(self) -> None:
        other_owner = self.create_user(email="other@example.com")
        other = self.create_organization(owner=other_owner, name="Other")
        first, _ = self.create_org_token(self.organization.id, "acme-ci")
        second, _ = self.create_org_token(other.id, "other-ci")
        self.revoke([first, second])

        # Run every queued send after the loop, as one outer commit would, so each
        # email must still carry its own org's recipients and tokens.
        callbacks: list[Callable[[], object]] = []
        with patch(
            "sentry.security.exposed_token_notices.transaction.on_commit",
            side_effect=lambda callback, using: callbacks.append(callback),
        ):
            summary = send_exposed_token_notices(REFERENCE, dry_run=False)
        with self.tasks():
            for callback in callbacks:
                callback()

        assert summary == NoticeSummary(sent=2)
        bodies = {tuple(m.to): m.body for m in mail.outbox}
        assert set(bodies) == {("owner@example.com",), ("other@example.com",)}
        assert '"acme-ci"' in bodies[("owner@example.com",)]
        assert '"other-ci"' not in bodies[("owner@example.com",)]
        assert '"other-ci"' in bodies[("other@example.com",)]

    def test_preview_goes_only_to_the_preview_address(self) -> None:
        plaintext, _ = self.create_org_token(self.organization.id, "ci")
        self.revoke([plaintext])

        with self.tasks():
            assert send_preview_notice(REFERENCE, "security@sentry.io")

        assert [m.to for m in mail.outbox] == [["security@sentry.io"]]
        assert (
            ExposedTokenRevocation.objects.get().notification_status
            == ExposedTokenNotificationStatus.PENDING
        )

    def test_preview_that_cannot_be_queued_raises(self) -> None:
        plaintext, _ = self.create_org_token(self.organization.id, "ci")
        self.revoke([plaintext])

        with (
            patch.object(send_email_control, "delay", side_effect=Exception("broker down")),
            pytest.raises(PreviewNotQueued),
        ):
            send_preview_notice(REFERENCE, "security@sentry.io")

        assert (
            ExposedTokenRevocation.objects.get().notification_status
            == ExposedTokenNotificationStatus.PENDING
        )

    def test_preview_accepts_any_case_and_rejects_other_domains(self) -> None:
        plaintext, _ = self.create_org_token(self.organization.id, "ci")
        self.revoke([plaintext])
        with self.tasks():
            assert send_preview_notice(REFERENCE, "Security@Sentry.IO")
        assert [m.to for m in mail.outbox] == [["Security@Sentry.IO"]]
        mail.outbox.clear()

        for address in ("owner@example.com", "Owner <owner@example.com>, a@sentry.io"):
            with pytest.raises(ValueError):
                send_preview_notice(REFERENCE, address)
        assert not mail.outbox

    def test_preview_requires_a_security_email(self) -> None:
        plaintext, _ = self.create_org_token(self.organization.id, "ci")
        self.revoke([plaintext])

        with override_options(
            {"system.security-email": "", "system.admin-email": "admin@corp.example"}
        ):
            with pytest.raises(ValueError):
                send_preview_notice(REFERENCE, "admin@corp.example")

        assert not mail.outbox

    def test_no_email_when_marking_fails(self) -> None:
        plaintext, _ = self.create_org_token(self.organization.id, "ci")
        self.revoke([plaintext])

        with (
            self.tasks(),
            patch(
                "sentry.security.exposed_token_notices._mark_notified",
                side_effect=DatabaseError,
            ),
            pytest.raises(DatabaseError),
        ):
            send_exposed_token_notices(REFERENCE, dry_run=False)

        assert not mail.outbox
        assert (
            ExposedTokenRevocation.objects.get().notification_status
            == ExposedTokenNotificationStatus.PENDING
        )

    def test_failed_queueing_leaves_rows_pending_and_continues(self) -> None:
        other = self.create_organization(owner=self.create_user("other@example.com"), name="Other")
        first, _ = self.create_org_token(self.organization.id, "ci")
        second, _ = self.create_org_token(other.id, "other-ci")
        self.revoke([first, second])
        real_delay = send_email_control.delay

        def broker_down(**kwargs: Any) -> None:
            raise ConnectionError

        # The broker is down for the first notice only.
        sends: Iterator[Callable[..., Any]] = iter([broker_down, real_delay])
        with (
            self.tasks(),
            patch.object(send_email_control, "delay", lambda **kwargs: next(sends)(**kwargs)),
        ):
            summary = send_exposed_token_notices(REFERENCE, dry_run=False)

        assert summary == NoticeSummary(sent=1, failed=1)
        assert len(mail.outbox) == 1
        statuses = sorted(
            ExposedTokenRevocation.objects.values_list("notification_status", flat=True)
        )
        assert statuses == [
            ExposedTokenNotificationStatus.PENDING,
            ExposedTokenNotificationStatus.SENT,
        ]

    def test_notice_queued_for_some_owners_counts_as_sent(self) -> None:
        self.create_member(
            organization=self.organization,
            user=self.create_user("second-owner@example.com"),
            role="owner",
        )
        token, _ = self.create_org_token(self.organization.id, "ci")
        self.revoke([token])
        real_delay = send_email_control.delay

        def broker_down(**kwargs: Any) -> None:
            raise ConnectionError

        # Queueing fails for one of the two owners.
        sends: Iterator[Callable[..., Any]] = iter([broker_down, real_delay])
        with (
            self.tasks(),
            patch.object(send_email_control, "delay", lambda **kwargs: next(sends)(**kwargs)),
        ):
            summary = send_exposed_token_notices(REFERENCE, dry_run=False)
            # A later run doesn't mail the owner who already has it.
            send_exposed_token_notices(REFERENCE, dry_run=False)

        assert summary == NoticeSummary(sent=1)
        assert len(mail.outbox) == 1
        assert (
            ExposedTokenRevocation.objects.get().notification_status
            == ExposedTokenNotificationStatus.SENT
        )

    def test_rows_claimed_by_another_run_are_not_resent(self) -> None:
        first, _ = self.create_org_token(self.organization.id, "ci")
        second, _ = self.create_org_token(self.organization.id, "deploys")
        self.revoke([first, second])
        claimed = ExposedTokenRevocation.objects.order_by("id").first()
        assert claimed is not None

        real_mark = exposed_token_notices._mark_notified

        def claim_one_first(rows, status, notified_at):  # type: ignore[no-untyped-def]
            ExposedTokenRevocation.objects.filter(id=claimed.id).update(
                notification_status=ExposedTokenNotificationStatus.SENT
            )
            return real_mark(rows, status, notified_at)

        with (
            self.tasks(),
            patch.object(exposed_token_notices, "_mark_notified", claim_one_first),
        ):
            summary = send_exposed_token_notices(REFERENCE, dry_run=False)

        assert summary == NoticeSummary()
        assert not mail.outbox
        assert (
            ExposedTokenRevocation.objects.exclude(id=claimed.id).get().notification_status
            == ExposedTokenNotificationStatus.PENDING
        )


@control_silo_test
class AppTokenNoticesTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(override_options({"system.security-email": "support@sentry.io"}))
        self.owner = self.create_user(email="owner@example.com")
        self.organization = self.create_organization(owner=self.owner, name="Acme & Sons")
        self.create_member(
            organization=self.organization, user=self.create_user("member@example.com")
        )
        self.oauth_user = self.create_user(email="dev@example.com")

    def revoke(self, *tokens: str) -> None:
        with outbox_runner():
            revoke_exposed_tokens(
                [ExposedToken.from_plaintext(t) for t in tokens], reference=REFERENCE, dry_run=False
            )

    def send(self) -> NoticeSummary:
        with self.tasks():
            return send_exposed_token_notices(REFERENCE, dry_run=False)

    def create_internal_token(
        self, name: str = "Deploy Bot", provider: str | None = None
    ) -> tuple[SentryApp, ApiToken]:
        app = self.create_internal_integration(
            organization=self.organization, name=name, scopes=["project:read"]
        )
        if provider is not None:
            self.create_sentry_app_installation_for_provider(
                sentry_app_id=app.id, organization_id=self.organization.id, provider=provider
            )
        with outbox_runner():
            token = self.create_internal_integration_token(
                user=self.owner, internal_integration=app
            )
        return app, token

    def create_oauth_token(self, *, public: bool) -> tuple[ApiApplication, ApiToken]:
        kwargs = {"client_secret": None} if public else {}
        application = self.create_api_application(
            owner=self.create_user(), name="Sentry CLI", **kwargs
        )
        with outbox_runner():
            token = ApiToken.objects.create(
                user=self.oauth_user,
                application=application,
                scope_list=["org:read"],
                scoping_organization_id=self.organization.id,
            )
        return application, token

    def assert_html_rendered(self, message: EmailMessage, *texts: str) -> None:
        assert isinstance(message, EmailMultiAlternatives)
        html = message.alternatives[0][0]
        assert isinstance(html, str)
        for text in texts:
            assert text in html

    def test_internal_integration_notice_goes_to_the_installing_orgs_owners(self) -> None:
        app, token = self.create_internal_token()
        self.revoke(token.token)

        assert self.send() == NoticeSummary(sent=1)

        (message,) = mail.outbox
        assert message.to == ["owner@example.com"]
        assert message.subject.endswith(
            "Sentry revoked an exposed integration token for Acme & Sons"
        )
        body = message.body
        assert (
            'Sentry revoked a token for the internal integration "Deploy Bot" in your '
            "organization Acme & Sons because it was found in a public location." in body
        )
        assert "Revoked token:" in body
        assert f"- Internal Integration Token, ending in {token.token_last_characters}" in body
        assert "  Integration: Deploy Bot" in body
        assert "  Scopes:    project:read" in body
        assert f"  SHA-256:   {hash_token(token.token)}" in body
        assert f"/settings/{self.organization.slug}/audit-log/" in body
        assert (
            "   Settings > Custom Integrations > Deploy Bot: "
            f"http://testserver/settings/{self.organization.slug}/developer-settings/{app.slug}/"
        ) in body
        assert "Questions? Contact support@sentry.io." in body
        assert "you're an owner of the Acme & Sons organization on Sentry" in body
        self.assert_html_rendered(message, "Deploy Bot", hash_token(token.token))

    def test_scim_notice_uses_scim_copy(self) -> None:
        app, token = self.create_internal_token(name="Okta SCIM", provider="okta_scim")
        self.revoke(token.token)

        assert self.send() == NoticeSummary(sent=1)

        (message,) = mail.outbox
        assert message.to == ["owner@example.com"]
        assert message.subject.endswith("Sentry revoked an exposed SCIM token for Acme & Sons")
        assert "Sentry revoked the SCIM token for your organization Acme & Sons" in message.body
        assert f"- SCIM Token, ending in {token.token_last_characters}" in message.body
        assert "3. Create a new token for the SCIM integration" in message.body
        assert (
            "   Settings > Custom Integrations > Okta SCIM: "
            f"http://testserver/settings/{self.organization.slug}/developer-settings/{app.slug}/"
        ) in message.body
        self.assert_html_rendered(message, "Exposed SCIM token revoked")

    def test_public_integration_notice_goes_only_to_the_vendors_owners(self) -> None:
        vendor_owner = self.create_user(email="vendor@example.com")
        vendor = self.create_organization(owner=vendor_owner, name="Vendor")
        app = self.create_sentry_app(organization=vendor, name="Vendor App", published=True)
        with outbox_runner():
            install = self.create_sentry_app_installation(
                organization=self.organization, slug=app.slug, user=self.owner
            )
        token = install.api_token
        assert token is not None
        self.revoke(token.token)

        assert self.send() == NoticeSummary(sent=1)

        (message,) = mail.outbox
        assert message.to == ["vendor@example.com"]
        assert message.subject.endswith(
            "Sentry expired an exposed token for your integration Vendor App"
        )
        body = message.body
        assert f"- Integration access token, ending in {token.token_last_characters}" in body
        assert f"  Installation: {install.uuid}" in body
        assert (
            "   Settings > Developer Settings > Vendor App: "
            f"http://testserver/settings/{vendor.slug}/developer-settings/{app.slug}/"
        ) in body
        assert "you're an owner of Vendor, which owns the Vendor App integration" in body
        assert "Acme" not in body
        self.assert_html_rendered(message, "Vendor App", install.uuid)

    def test_expired_oauth_token_notice_goes_to_the_user(self) -> None:
        _, token = self.create_oauth_token(public=False)
        self.revoke(token.token)

        assert self.send() == NoticeSummary(sent=1)

        (message,) = mail.outbox
        assert message.to == ["dev@example.com"]
        assert message.subject.endswith("Sentry expired an exposed access token for Sentry CLI")
        body = message.body
        assert "Sentry expired an access token that Sentry CLI uses" in body
        assert f"- Access token for Sentry CLI, ending in {token.token_last_characters}" in body
        assert "  Organizations: Acme & Sons" in body
        assert (
            "   Settings > Authorized Applications: "
            "http://testserver/settings/account/authorizations/"
        ) in body
        assert "this token belongs to your Sentry account" in body
        self.assert_html_rendered(message, "Sentry CLI")

    def test_revoked_oauth_authorization_notice_names_the_exposed_credential(self) -> None:
        _, access = self.create_oauth_token(public=True)
        self.revoke(access.token)
        _, refreshed = self.create_oauth_token(public=False)
        assert refreshed.refresh_token is not None
        self.revoke(refreshed.refresh_token)

        assert self.send() == NoticeSummary(sent=2)

        first, second = mail.outbox
        for message in (first, second):
            assert message.subject.endswith("Sentry revoked Sentry CLI's access to your account")
        assert f"- Sentry CLI, exposed access token ending in {access.token_last_characters}" in (
            first.body
        )
        assert (
            f"- Sentry CLI, exposed refresh token ending in {refreshed.refresh_token[-4:]}"
            in second.body
        )
        assert f"  SHA-256:   {hash_token(refreshed.refresh_token)}" in second.body
        self.assert_html_rendered(second, "refresh token")

    def test_expired_and_revoked_tokens_of_one_oauth_app_share_the_revoked_notice(self) -> None:
        _, token = self.create_oauth_token(public=False)
        assert token.refresh_token is not None
        self.revoke(token.token)
        self.revoke(token.refresh_token)

        assert self.send() == NoticeSummary(sent=1)

        (message,) = mail.outbox
        assert message.subject.endswith("Sentry revoked Sentry CLI's access to your account")
        assert f"exposed access token ending in {token.token_last_characters}" in message.body
        assert f"exposed refresh token ending in {token.refresh_token[-4:]}" in message.body
        assert "Sentry expired" not in message.body

    def test_tokens_of_one_kind_and_app_share_a_notice(self) -> None:
        app, first = self.create_internal_token(name="Deploy Bot")
        with outbox_runner():
            second = self.create_internal_integration_token(
                user=self.owner, internal_integration=app
            )
        self.revoke(first.token, second.token)

        assert self.send() == NoticeSummary(sent=1)

        (message,) = mail.outbox
        assert message.to == ["owner@example.com"]
        assert message.subject.endswith("Sentry revoked exposed integration tokens for Acme & Sons")
        body = message.body
        assert (
            'Sentry revoked tokens for the internal integration "Deploy Bot" in your '
            "organization Acme & Sons because they were found in a public location. "
            "They no longer work, so anything still using them" in body
        )
        assert "Revoked tokens (2):" in body
        for token in (first, second):
            assert f"ending in {token.token_last_characters}" in body
            assert f"  SHA-256:   {hash_token(token.token)}" in body
        assert body.count("Settings > Custom Integrations > Deploy Bot") == 1
        self.assert_html_rendered(
            message, "Revoked tokens (2)", hash_token(first.token), hash_token(second.token)
        )

    def test_other_apps_and_kinds_get_their_own_notices(self) -> None:
        _, deploy = self.create_internal_token(name="Deploy Bot")
        _, release = self.create_internal_token(name="Release Bot")
        _, scim = self.create_internal_token(name="Okta SCIM", provider="okta_scim")
        org_plaintext = generate_token("acme", "https://us.sentry.io")
        with outbox_runner():
            self.create_org_auth_token(
                organization_id=self.organization.id,
                name="ci",
                token_hashed=hash_token(org_plaintext),
                token_last_characters=org_plaintext[-4:],
                scope_list=["org:ci"],
            )
        self.revoke(deploy.token, release.token, scim.token, org_plaintext)

        assert self.send() == NoticeSummary(sent=4)

        subjects = sorted(m.subject.removeprefix("[Sentry]") for m in mail.outbox)
        assert subjects == [
            "Sentry revoked an exposed SCIM token for Acme & Sons",
            "Sentry revoked an exposed integration token for Acme & Sons",
            "Sentry revoked an exposed integration token for Acme & Sons",
            "Sentry revoked exposed auth token for Acme & Sons",
        ]

    def test_oauth_notices_group_per_user(self) -> None:
        application, first = self.create_oauth_token(public=False)
        other_user = self.create_user(email="other@example.com")
        with outbox_runner():
            second = ApiToken.objects.create(
                user=self.oauth_user, application=application, scope_list=["org:read"]
            )
            other = ApiToken.objects.create(
                user=other_user, application=application, scope_list=["org:read"]
            )
        self.revoke(first.token, second.token, other.token)

        assert self.send() == NoticeSummary(sent=2)

        by_recipient = {message.to[0]: message for message in mail.outbox}
        grouped = by_recipient["dev@example.com"]
        assert grouped.subject.endswith("Sentry expired exposed access tokens for Sentry CLI")
        assert "Sentry expired access tokens that Sentry CLI uses" in grouped.body
        assert "Those tokens no longer work" in grouped.body
        assert "Expired tokens (2):" in grouped.body
        assert "  Organizations: Acme & Sons" in grouped.body
        assert (
            "  Organizations: any organization you belong to, limited by the token's scopes"
            in grouped.body
        )
        assert "these tokens belong to your Sentry account" in grouped.body
        single = by_recipient["other@example.com"]
        assert single.subject.endswith("Sentry expired an exposed access token for Sentry CLI")
        assert "Expired token:" in single.body
        assert f"ending in {other.token_last_characters}" in single.body
        assert f"ending in {first.token_last_characters}" not in single.body

    def test_public_integration_installations_share_the_vendors_notice(self) -> None:
        vendor = self.create_organization(
            owner=self.create_user(email="vendor@example.com"), name="Vendor"
        )
        app = self.create_sentry_app(organization=vendor, name="Vendor App", published=True)
        installs = []
        for org in (self.organization, self.create_organization()):
            with outbox_runner():
                installs.append(
                    self.create_sentry_app_installation(organization=org, slug=app.slug)
                )
        tokens = [install.api_token for install in installs]
        self.revoke(*(token.token for token in tokens if token is not None))

        assert self.send() == NoticeSummary(sent=1)

        (message,) = mail.outbox
        assert message.to == ["vendor@example.com"]
        assert message.subject.endswith(
            "Sentry expired exposed tokens for your integration Vendor App"
        )
        body = message.body
        assert (
            "Sentry expired access tokens for installations of your integration Vendor App "
            "because they were found in a public location. Those tokens no longer work. "
            "The installations are still active" in body
        )
        assert "Expired tokens (2):" in body
        for install in installs:
            assert f"  Installation: {install.uuid}" in body
        self.assert_html_rendered(message, installs[0].uuid, installs[1].uuid)

    def test_integration_refresh_token_sends_no_notice(self) -> None:
        app = self.create_sentry_app(organization=self.organization, name="App", published=True)
        with outbox_runner():
            install = self.create_sentry_app_installation(
                organization=self.create_organization(), slug=app.slug
            )
        assert install.api_token is not None and install.api_token.refresh_token is not None
        self.revoke(install.api_token.refresh_token)

        assert self.send() == NoticeSummary()
        assert not mail.outbox
        assert (
            ExposedTokenRevocation.objects.get().notification_status
            == ExposedTokenNotificationStatus.NOT_NEEDED
        )
