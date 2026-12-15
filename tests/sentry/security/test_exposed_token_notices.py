from collections.abc import Callable, Iterator
from typing import Any
from unittest.mock import patch

import pytest
from django.core import mail
from django.core.mail import EmailMultiAlternatives
from django.db import DatabaseError
from django.utils import timezone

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

    def test_integration_token_revocations_wait_for_their_notice(self) -> None:
        app = self.create_internal_integration(organization=self.organization, name="deploy-bot")
        with outbox_runner():
            token = self.create_internal_integration_token(
                user=self.owner, internal_integration=app
            )
        org_plaintext, _ = self.create_org_token(self.organization.id, "ci")
        self.revoke([token.token, org_plaintext])

        with self.tasks():
            summary = send_exposed_token_notices(REFERENCE, dry_run=False)

        assert summary == NoticeSummary(sent=1)
        statuses = dict(
            ExposedTokenRevocation.objects.values_list("token_type", "notification_status")
        )
        assert statuses == {
            "sntryi_": ExposedTokenNotificationStatus.PENDING,
            "sntrys_": ExposedTokenNotificationStatus.SENT,
        }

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
