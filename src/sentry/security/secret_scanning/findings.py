import logging
from collections.abc import Sequence
from datetime import datetime, timedelta

from django.db.models import F, QuerySet
from django.utils import timezone

from sentry.security.exposed_token_notices import (
    PARTNER_REFERENCE_PREFIX,
    send_exposed_token_notices,
    unnotified_partner_references,
)
from sentry.security.exposed_tokens import ExposedToken, revoke_exposed_tokens
from sentry.security.models.exposedtokenpartnerfinding import (
    ExposedTokenPartnerFinding,
    PartnerFindingOutcome,
    PartnerFindingStatus,
)
from sentry.security.models.exposedtokenrevocation import ExposedTokenRevocation
from sentry.utils import metrics

logger = logging.getLogger(__name__)

UNRECOGNIZED_TOKEN_TYPE = "unrecognized"

# Nothing more is owed for these. An unrecognized token isn't a Sentry token.
_RESOLVED_OUTCOMES = (
    PartnerFindingOutcome.REVOKED,
    PartnerFindingOutcome.ALREADY_INACTIVE,
    PartnerFindingOutcome.UNRECOGNIZED,
)

# Findings per processing task. Each one is revoked in its own transaction.
TASK_BATCH_SIZE = 10

STALE_PENDING = timedelta(minutes=10)
STALE_PROCESSING = timedelta(hours=1)
# A finding that fails this many times is recorded as failed instead of retried.
MAX_ATTEMPTS = 10
SWEEP_LIMIT = 1000
# Partner notices that weren't sent, or had no recipients, are retried this long.
NOTICE_RETRY = timedelta(days=7)


def process_findings(finding_ids: Sequence[int]) -> None:
    """
    Revoke the token of each pending finding and record the outcome. A finding
    that fails goes back to pending for the sweeper to retry. Notices are left
    to the sweeper, so an organization gets one email per sweep rather than one
    per token.
    """
    rows = ExposedTokenPartnerFinding.objects.in_bulk(finding_ids)
    for finding_id in finding_ids:
        finding = rows.get(finding_id)
        if finding is None or not _claim(finding):
            continue
        try:
            outcome = _process(finding)
        except Exception:
            logger.exception(
                "secret_scanning.partner.finding-failure", extra={"finding": finding.id}
            )
            _record_failed_attempt(
                ExposedTokenPartnerFinding.objects.filter(
                    id=finding.id, status=PartnerFindingStatus.PROCESSING
                )
            )
            continue
        _finish(finding, outcome)
        metrics.incr(
            "secret_scanning.partner.findings",
            tags={"partner": finding.partner, "outcome": outcome},
        )


def _claim(finding: ExposedTokenPartnerFinding) -> bool:
    # Claim first, so a finding delivered twice is revoked once: a second run
    # would find a deleted personal token gone and record it as not found.
    return bool(
        ExposedTokenPartnerFinding.objects.filter(
            id=finding.id, status=PartnerFindingStatus.PENDING
        ).update(status=PartnerFindingStatus.PROCESSING, processed_at=timezone.now())
    )


def _process(finding: ExposedTokenPartnerFinding) -> PartnerFindingOutcome:
    if finding.token_type == UNRECOGNIZED_TOKEN_TYPE:
        return PartnerFindingOutcome.UNRECOGNIZED

    reference = f"{PARTNER_REFERENCE_PREFIX}{finding.partner}:{timezone.now().date().isoformat()}"
    (result,) = revoke_exposed_tokens(
        [ExposedToken.from_hashes(finding.token_type, finding.hashes)],
        reference=reference,
        source=f"{finding.source} {finding.url}".strip(),
        dry_run=False,
    )
    outcome = PartnerFindingOutcome(result.outcome)
    if (
        outcome == PartnerFindingOutcome.NOT_FOUND
        and ExposedTokenRevocation.objects.filter(token_hash__in=finding.hashes).exists()
    ):
        # Revoking a personal token deletes it, so a later report of the same
        # token finds nothing.
        outcome = PartnerFindingOutcome.ALREADY_INACTIVE
    return outcome


def _finish(finding: ExposedTokenPartnerFinding, outcome: PartnerFindingOutcome) -> None:
    now = timezone.now()
    ExposedTokenPartnerFinding.objects.filter(
        id=finding.id, status=PartnerFindingStatus.PROCESSING
    ).update(
        status=PartnerFindingStatus.PROCESSED,
        outcome=outcome,
        processed_at=now,
        resolved_at=now if outcome in _RESOLVED_OUTCOMES else None,
    )


def _record_failed_attempt(rows: QuerySet[ExposedTokenPartnerFinding]) -> None:
    """
    Count a failed attempt for processing `rows`: put them back to pending, or
    record them as failed once they reach the attempt limit.
    """
    rows.filter(attempts__gte=MAX_ATTEMPTS - 1).update(
        status=PartnerFindingStatus.PROCESSED,
        outcome=PartnerFindingOutcome.FAILED,
        attempts=MAX_ATTEMPTS,
        processed_at=timezone.now(),
    )
    rows.update(status=PartnerFindingStatus.PENDING, attempts=F("attempts") + 1)


def stale_finding_ids(now: datetime) -> list[int]:
    """
    Put findings whose processing died back to pending, and return the ids of
    findings that have been pending too long, oldest first.
    """
    # A run that died counts as a failed attempt.
    _record_failed_attempt(
        ExposedTokenPartnerFinding.objects.filter(
            status=PartnerFindingStatus.PROCESSING, processed_at__lt=now - STALE_PROCESSING
        )
    )
    return list(
        ExposedTokenPartnerFinding.objects.filter(
            status=PartnerFindingStatus.PENDING, received_at__lt=now - STALE_PENDING
        )
        .order_by("id")
        .values_list("id", flat=True)[:SWEEP_LIMIT]
    )


def send_pending_notices(now: datetime) -> None:
    """
    Send recent partner notices that are still pending, one per organization or
    user for each day's reference.
    """
    for reference in unnotified_partner_references(now - NOTICE_RETRY):
        try:
            send_exposed_token_notices(reference, dry_run=False)
        except Exception:
            # Keep going, so one bad reference doesn't hold up the others.
            logger.exception("secret_scanning.partner.notice-failure")
