import os
import tempfile
from io import StringIO

import pytest
from django.core import mail
from django.core.management import call_command
from django.core.management.base import CommandError

from sentry.models.orgauthtoken import OrgAuthToken
from sentry.security.models.exposedtokenrevocation import (
    REFERENCE_MAX_LENGTH,
    ExposedTokenNotificationStatus,
    ExposedTokenRevocation,
)
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.options import override_options
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import control_silo_test
from sentry.utils.security.orgauthtoken_token import generate_token, hash_token

REFERENCE = "SEC-1234"


@control_silo_test
class RevokeExposedTokensCommandTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(override_options({"system.security-email": "support@sentry.io"}))
        self.owner = self.create_user(email="owner@example.com")
        self.organization = self.create_organization(owner=self.owner)
        self.plaintext = generate_token(self.organization.slug, "https://us.sentry.io")
        with outbox_runner():
            self.token = self.create_org_auth_token(
                organization_id=self.organization.id,
                name="ci",
                token_hashed=hash_token(self.plaintext),
                token_last_characters=self.plaintext[-4:],
                scope_list=["org:ci"],
            )
        tokens_file = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False)
        tokens_file.write(f"{self.plaintext}\n\n{self.plaintext}\nsntrya_reported\n")
        tokens_file.close()
        self.path = tokens_file.name
        self.addCleanup(os.unlink, self.path)

    def run_command(self, *args: str) -> str:
        out = StringIO()
        with outbox_runner(), self.tasks():
            call_command("revoke_exposed_tokens", "--reference", REFERENCE, *args, stdout=out)
        return out.getvalue()

    def test_dry_run_changes_and_sends_nothing(self) -> None:
        output = self.run_command("--file", self.path)

        assert "Dry run" in output
        assert "revoked" in output and "skipped_unsupported" in output
        assert "Total: 2 unique token(s)." in output
        assert "Notices are sent after the revocations" in output
        assert self.plaintext not in output
        self.token.refresh_from_db()
        assert self.token.date_deactivated is None
        assert not ExposedTokenRevocation.objects.exists()
        assert not mail.outbox

    def test_execute_revokes_and_notifies(self) -> None:
        output = self.run_command("--file", self.path, "--execute", "--source", "scanner")

        assert "Sent 1 notice(s)." in output
        assert "owner@example.com" not in output
        assert self.plaintext not in output
        self.token.refresh_from_db()
        assert self.token.date_deactivated is not None
        assert ExposedTokenRevocation.objects.get().source == "scanner"
        assert [m.to for m in mail.outbox] == [["owner@example.com"]]
        assert "scanner" not in mail.outbox[0].body

    def test_no_notify_then_preview_then_resend(self) -> None:
        self.run_command("--file", self.path, "--execute", "--no-notify")
        assert not mail.outbox
        assert (
            ExposedTokenRevocation.objects.get().notification_status
            == ExposedTokenNotificationStatus.PENDING
        )

        self.run_command("--preview-email", "security@sentry.io")
        assert [m.to for m in mail.outbox] == [["security@sentry.io"]]

        output = self.run_command("--resend-notices", "--execute")
        assert "Sent 1 notice(s)." in output
        assert [m.to for m in mail.outbox][-1] == ["owner@example.com"]
        assert (
            ExposedTokenRevocation.objects.get().notification_status
            == ExposedTokenNotificationStatus.SENT
        )

    def test_reference_must_fit_the_column(self) -> None:
        out = StringIO()
        for reference in ("", "x" * (REFERENCE_MAX_LENGTH + 1)):
            with pytest.raises(CommandError):
                call_command("revoke_exposed_tokens", "--reference", reference, stdout=out)

    def test_file_is_required_when_revoking(self) -> None:
        with pytest.raises(CommandError):
            self.run_command("--execute")
        assert OrgAuthToken.objects.get(id=self.token.id).date_deactivated is None

    def test_preview_rejects_other_domains(self) -> None:
        with pytest.raises(CommandError):
            self.run_command("--preview-email", "owner@example.com")
        assert not mail.outbox

    def test_file_is_rejected_with_preview_or_resend(self) -> None:
        with pytest.raises(CommandError):
            self.run_command("--file", self.path, "--preview-email", "security@sentry.io")
        with pytest.raises(CommandError):
            self.run_command("--file", self.path, "--resend-notices")
        assert not mail.outbox

    def test_both_forms_of_a_user_token_count_once(self) -> None:
        with outbox_runner():
            user_token = self.create_user_auth_token(self.owner)
        plaintext = user_token.plaintext_token
        with open(self.path, "w") as f:
            f.write(f"{plaintext}\n{plaintext.removeprefix('sntryu_')}\n")

        output = self.run_command("--file", self.path)

        assert "Total: 1 unique token(s)." in output
