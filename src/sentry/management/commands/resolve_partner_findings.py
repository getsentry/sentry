from django.core.management.base import BaseCommand, CommandParser
from django.utils import timezone

from sentry.security.secret_scanning.findings import resolve_findings
from sentry.security.secret_scanning.partners import PARTNERS


class Command(BaseCommand):
    help = (
        "Mark secret-scanning partner findings as resolved, after telling the partner "
        "that their tokens can't be revoked."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--partner", required=True, choices=sorted(PARTNERS))
        parser.add_argument(
            "--finding-ids-file",
            required=True,
            help="File with one partner finding id per line.",
        )

    def handle(self, *args: object, **options: str) -> None:
        with open(options["finding_ids_file"]) as f:
            finding_ids = {line.strip() for line in f if line.strip()}
        resolved = resolve_findings(options["partner"], finding_ids, timezone.now())
        self.stdout.write(f"Resolved {resolved} of {len(finding_ids)} finding(s).")
