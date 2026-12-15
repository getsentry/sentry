from django.core.management.base import BaseCommand, CommandParser

from sentry.security.models.exposedtokenpartnerfinding import (
    ExposedTokenPartnerFinding,
    PartnerFindingStatus,
)
from sentry.security.secret_scanning.partners import PARTNERS
from sentry.security.secret_scanning.tasks import queue_findings


class Command(BaseCommand):
    help = (
        "Queue every pending secret-scanning partner finding for processing again. "
        "During a dry run this revokes nothing and only logs each finding's outcome."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--partner", required=True, choices=sorted(PARTNERS))

    def handle(self, *args: object, **options: str) -> None:
        finding_ids = list(
            ExposedTokenPartnerFinding.objects.filter(
                partner=options["partner"], status=PartnerFindingStatus.PENDING
            )
            .order_by("id")
            .values_list("id", flat=True)
        )
        queue_findings(finding_ids)
        self.stdout.write(f"Queued {len(finding_ids)} pending finding(s).")
