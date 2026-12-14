import os
import tempfile
from io import StringIO
from unittest.mock import patch

import pytest
from django.core import mail
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import DatabaseError

from sentry.models.orgauthtoken import OrgAuthToken
from sentry.security.exposed_tokens import ExposedToken, TokenResult, revoke_exposed_tokens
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

    def test_failure_mid_run_raises_without_tokens(self) -> None:
        def fail_on_second(
            tokens: list[ExposedToken], *, reference: str, source: str | None, dry_run: bool
        ) -> list[TokenResult]:
            if tokens != [ExposedToken.from_plaintext(self.plaintext)]:
                # Database errors can quote the values they failed on.
                raise DatabaseError(f"Key (token)=({tokens[0]}) already exists")
            return revoke_exposed_tokens(
                tokens, reference=reference, source=source, dry_run=dry_run
            )

        with (
            patch(
                "sentry.management.commands.revoke_exposed_tokens.revoke_exposed_tokens",
                side_effect=fail_on_second,
            ),
            pytest.raises(CommandError) as excinfo,
        ):
            self.run_command("--file", self.path, "--execute")

        # A CommandError is handled by Django instead of reaching the SDK, and the
        # original error, whose traceback holds the plaintext tokens, isn't chained.
        assert str(excinfo.value) == "Stopped early: DatabaseError"
        assert excinfo.value.__cause__ is None
        assert excinfo.value.__suppress_context__
        self.token.refresh_from_db()
        assert self.token.date_deactivated is not None

    def test_both_forms_of_a_user_token_count_once(self) -> None:
        with outbox_runner():
            user_token = self.create_user_auth_token(self.owner)
        plaintext = user_token.plaintext_token
        with open(self.path, "w") as f:
            f.write(f"{plaintext}\n{plaintext.removeprefix('sntryu_')}\n")

        output = self.run_command("--file", self.path)

        assert "Total: 1 unique token(s)." in output

    def write_hashes(self, content: str) -> str:
        hashes_file = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False)
        hashes_file.write(content)
        hashes_file.close()
        self.addCleanup(os.unlink, hashes_file.name)
        return hashes_file.name

    def test_hashes_file_revokes_without_plaintext(self) -> None:
        digest = hash_token(self.plaintext)
        path = self.write_hashes(f"sntrys_ {digest}\n\nsntrys_ {digest}\n")

        dry_run = self.run_command("--hashes-file", path)
        assert "Total: 1 unique token(s)." in dry_run
        assert OrgAuthToken.objects.get(id=self.token.id).date_deactivated is None

        output = self.run_command("--hashes-file", path, "--execute")
        assert "Sent 1 notice(s)." in output
        assert OrgAuthToken.objects.get(id=self.token.id).date_deactivated is not None
        assert ExposedTokenRevocation.objects.get().token_hash == digest

    def test_malformed_hashes_file_names_the_line_and_changes_nothing(self) -> None:
        path = self.write_hashes(f"sntrys_ {hash_token(self.plaintext)}\n{self.plaintext}\n")

        with pytest.raises(CommandError) as excinfo:
            self.run_command("--hashes-file", path, "--execute")

        assert str(excinfo.value).startswith("Line 2 of --hashes-file:")
        assert self.plaintext not in str(excinfo.value)
        assert OrgAuthToken.objects.get(id=self.token.id).date_deactivated is None

    def test_file_and_hashes_file_are_exclusive(self) -> None:
        with pytest.raises(CommandError):
            self.run_command("--file", self.path, "--hashes-file", self.path)
