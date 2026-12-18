from django.core.management.base import BaseCommand, CommandParser
from django.db.models import Q

from sentry.security.models.exposedtokenpartnerfinding import (
    ExposedTokenPartnerFinding,
    PartnerFindingOutcome,
    PartnerFindingStatus,
)
from sentry.security.secret_scanning.partners import PARTNERS
from sentry.security.secret_scanning.tasks import queue_findings


class Command(BaseCommand):
    help = (
        "Queue every pending secret-scanning partner finding, and every unresolved one "
        "that couldn't be revoked, for processing again. During a dry run this revokes "
        "nothing and only logs each finding's outcome."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--partner", required=True, choices=sorted(PARTNERS))

    def handle(self, *args: object, **options: str) -> None:
        findings = ExposedTokenPartnerFinding.objects.filter(partner=options["partner"]).filter(
            Q(status=PartnerFindingStatus.PENDING)
            # Token kinds that couldn't be revoked when these were processed may be
            # supported now.
            | Q(
                status=PartnerFindingStatus.PROCESSED,
                outcome=PartnerFindingOutcome.SKIPPED_UNSUPPORTED,
                resolved_at__isnull=True,
            )
        )
        finding_ids = list(findings.order_by("id").values_list("id", flat=True))
        ExposedTokenPartnerFinding.objects.filter(
            id__in=finding_ids, status=PartnerFindingStatus.PROCESSED
        ).update(status=PartnerFindingStatus.PENDING)
        queue_findings(finding_ids)
        self.stdout.write(f"Queued {len(finding_ids)} finding(s).")
