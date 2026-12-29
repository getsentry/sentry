from collections import Counter
from collections.abc import Iterator, Sequence

from django.core.management.base import BaseCommand, CommandError, CommandParser

from sentry.models.organizationmapping import OrganizationMapping
from sentry.security.exposed_token_notices import (
    PreviewNotQueued,
    send_exposed_token_notices,
    send_preview_notice,
)
from sentry.security.exposed_tokens import ExposedToken, TokenResult, revoke_exposed_tokens
from sentry.security.models.exposedtokenrevocation import REFERENCE_MAX_LENGTH
from sentry.silo.base import SiloMode

BATCH_SIZE = 100


class Command(BaseCommand):
    help = (
        "Revoke Sentry tokens reported as exposed, record them under a reference, and "
        "notify the affected org owners and users. Does a dry run unless --execute is "
        "passed. Never prints tokens or email addresses."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--reference", required=True, help="Ticket key the revocations are recorded under."
        )
        tokens = parser.add_mutually_exclusive_group()
        tokens.add_argument("--file", help="File of plaintext tokens, one per line.")
        tokens.add_argument(
            "--hashes-file",
            help=(
                "File of hashed tokens instead of plaintext, one per line: the token's "
                "prefix, then the hex sha256 of the token. For a personal token, the "
                "prefix is sntryu_, followed by the hashes of both its forms, with and "
                "without the prefix."
            ),
        )
        parser.add_argument(
            "--source",
            help="Internal note on where the tokens were found. Stored, never emailed. "
            "Never name the reporter.",
        )
        parser.add_argument("--execute", action="store_true", help="Apply changes.")
        mode = parser.add_mutually_exclusive_group()
        mode.add_argument(
            "--no-notify",
            action="store_true",
            help="Revoke without sending notices; send them later with --resend-notices.",
        )
        mode.add_argument(
            "--resend-notices",
            action="store_true",
            help="Revoke nothing; send the notices under --reference that are still pending.",
        )
        mode.add_argument(
            "--preview-email",
            metavar="ADDRESS",
            help=(
                "Revoke nothing; send one pending notice to this address only. It must be at "
                "the domain of system.security-email. "
                "Always sends, even without --execute."
            ),
        )

    def handle(
        self,
        *,
        reference: str,
        file: str | None,
        hashes_file: str | None,
        source: str | None,
        execute: bool,
        no_notify: bool,
        resend_notices: bool,
        preview_email: str | None,
        **options: object,
    ) -> None:
        if SiloMode.get_current_mode() not in (SiloMode.CONTROL, SiloMode.MONOLITH):
            raise CommandError("Run this in the control silo, where the token tables live.")
        reference = reference.strip()
        if not reference or len(reference) > REFERENCE_MAX_LENGTH:
            raise CommandError(f"--reference must be 1 to {REFERENCE_MAX_LENGTH} characters.")
        if (file or hashes_file) and (resend_notices or preview_email):
            raise CommandError(
                "--file and --hashes-file can't be used with --resend-notices or --preview-email."
            )
        if preview_email:
            try:
                sent = send_preview_notice(reference, preview_email)
            except (ValueError, PreviewNotQueued) as e:
                raise CommandError(str(e)) from e
            self.stdout.write("Preview sent." if sent else f"No pending notices under {reference}.")
            return

        if not execute:
            self.stdout.write("Dry run: nothing will be changed or sent. Pass --execute to apply.")

        if not resend_notices:
            if file:
                tokens = _read_plaintexts(file)
            elif hashes_file:
                tokens = _read_hashes(hashes_file)
            else:
                raise CommandError(
                    "--file or --hashes-file is required unless --resend-notices or "
                    "--preview-email."
                )
            results = self._revoke(tokens, reference=reference, source=source, dry_run=not execute)
            self._print_revocation_summary(results)

        if no_notify:
            self.stdout.write("Notices not sent (--no-notify).")
        elif not execute and not resend_notices:
            # A dry run records no revocations, so there are no notices to count yet.
            self.stdout.write("Notices are sent after the revocations, with --execute.")
        else:
            notices = send_exposed_token_notices(reference, dry_run=not execute)
            verb = "Sent" if execute else "Would send"
            self.stdout.write(
                f"{verb} {notices.sent} notice(s). "
                f"{notices.no_recipients} org(s) or user(s) have no one to notify."
                + (
                    f" {notices.failed} failed to queue; re-run with --resend-notices."
                    if notices.failed
                    else ""
                )
            )

        if execute and not resend_notices:
            self.stdout.write(
                "Verify: look the token hashes up again in the control silo, then spot-check "
                "the token replica tables in each cell."
            )

    def _revoke(
        self,
        tokens: list[ExposedToken],
        *,
        reference: str,
        source: str | None,
        dry_run: bool,
    ) -> list[TokenResult]:
        results: list[TokenResult] = []
        try:
            for batch in _batches(tokens):
                # One token per call, so the summary on failure covers every
                # committed revocation, including those earlier in the batch.
                for token in batch:
                    results.extend(
                        revoke_exposed_tokens(
                            [token], reference=reference, source=source, dry_run=dry_run
                        )
                    )
                self.stdout.write(f"Processed {len(results)} token(s)...")
        except Exception as e:
            # Each token commits on its own, so show what ran before the failure.
            self.stderr.write("Stopped early. Tokens processed before the error:")
            self._print_revocation_summary(results)
            self.stderr.write(
                "Fix the error, then re-run the same command. Tokens it already revoked show "
                "as already_inactive (personal tokens as not_found, since they're deleted), "
                "and their pending notices are sent."
            )
            # Re-raising would let the SDK report the traceback, whose frame locals
            # hold plaintext tokens. Django handles CommandError without reporting
            # it. Only the type is shown, since database errors can quote values.
            raise CommandError(f"Stopped early: {type(e).__name__}") from None
        return results

    def _print_revocation_summary(self, results: Sequence[TokenResult]) -> None:
        cells = dict(
            OrganizationMapping.objects.filter(
                organization_id__in={r.organization_id for r in results if r.organization_id}
            ).values_list("organization_id", "cell_name")
        )
        rows = Counter(
            (
                result.outcome,
                result.token_type,
                cells.get(result.organization_id, "-") if result.organization_id else "-",
            )
            for result in results
        )
        self.stdout.write(f"{'outcome':<20} {'type':<8} {'cell':<10} count")
        for (outcome, token_type, cell), count in sorted(rows.items()):
            self.stdout.write(f"{outcome:<20} {token_type:<8} {cell:<10} {count}")
        self.stdout.write(f"Total: {len(results)} unique token(s).")


def _read_plaintexts(path: str) -> list[ExposedToken]:
    # Duplicates are dropped across the whole file, so a token repeated, or
    # reported in another form, is only counted once.
    with open(path) as f:
        return list(dict.fromkeys(ExposedToken.from_plaintext(line) for line in f if line.strip()))


def _read_hashes(path: str) -> list[ExposedToken]:
    tokens: list[ExposedToken] = []
    with open(path) as f:
        for number, line in enumerate(f, start=1):
            if not line.strip():
                continue
            token_type, *hashes = line.split()
            try:
                tokens.append(ExposedToken.from_hashes(token_type, hashes))
            except ValueError as e:
                raise CommandError(f"Line {number} of --hashes-file: {e}") from None
    return list(dict.fromkeys(tokens))


def _batches(tokens: list[ExposedToken]) -> Iterator[list[ExposedToken]]:
    for start in range(0, len(tokens), BATCH_SIZE):
        yield tokens[start : start + BATCH_SIZE]
