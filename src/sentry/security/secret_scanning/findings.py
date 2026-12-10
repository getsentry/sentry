import logging
from collections import Counter
from collections.abc import Iterable, Sequence
from datetime import datetime, timedelta

from django.db.models import Count, F, Q, QuerySet
from django.utils import timezone

from sentry import options
from sentry.db.postgres.base import remove_null
from sentry.security.exposed_token_notices import (
    PARTNER_REFERENCE_PREFIX,
    send_exposed_token_notices,
    unnotified_partner_references,
)
from sentry.security.exposed_tokens import ExposedToken, revoke_exposed_tokens
from sentry.security.models.exposedtokenpartnerfinding import (
    FINDING_ID_MAX_LENGTH,
    ExposedTokenPartnerFinding,
    PartnerFindingOutcome,
    PartnerFindingStatus,
)
from sentry.security.models.exposedtokenrevocation import ExposedTokenRevocation
from sentry.security.secret_scanning.partners import PARTNERS
from sentry.utils import metrics
from sentry.utils.security.orgauthtoken_token import hash_token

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
RETENTION = timedelta(days=90)
# Unresolved findings are kept longer, but not forever.
UNRESOLVED_RETENTION = timedelta(days=365)
# Not-found findings are rechecked daily for this long, since a legacy personal
# token only becomes matchable once its hash is backfilled.
NOT_FOUND_RECHECK = timedelta(days=30)
# Partner notices that weren't sent, or had no recipients, are retried this long.
NOTICE_RETRY = timedelta(days=7)
CLEANUP_BATCH_SIZE = 1000
CLEANUP_MAX_BATCHES = 50
REPORT_FINDING_IDS = 100


def _text(value: object) -> str:
    return remove_null(value) if isinstance(value, str) else ""


def normalize_finding_id(value: object, hashes: frozenset[str] = frozenset()) -> str:
    """
    The partner's id as stored: numbers as text, a digest when it's too long,
    or a stand-in from the token hash when it's missing, so retries dedupe.
    """
    finding_id = _text(str(value) if isinstance(value, int) else value)
    if len(finding_id) > FINDING_ID_MAX_LENGTH:
        return "sha256:" + hash_token(finding_id)
    return finding_id or ("token:" + min(hashes) if hashes else "")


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


def recheck_not_found_findings(now: datetime) -> list[int]:
    """
    Put recent unresolved not-found findings back to pending and return their
    ids, so tokens whose hash was backfilled since get revoked.
    """
    ids = list(
        ExposedTokenPartnerFinding.objects.filter(
            status=PartnerFindingStatus.PROCESSED,
            outcome=PartnerFindingOutcome.NOT_FOUND,
            resolved_at__isnull=True,
            received_at__gte=now - NOT_FOUND_RECHECK,
        )
        # Least recently checked first, so every finding gets its turn.
        .order_by("processed_at")
        .values_list("id", flat=True)[:SWEEP_LIMIT]
    )
    ExposedTokenPartnerFinding.objects.filter(
        id__in=ids, status=PartnerFindingStatus.PROCESSED
    ).update(status=PartnerFindingStatus.PENDING)
    return ids


def resolve_findings(partner: str, finding_ids: Iterable[str], now: datetime) -> int:
    """
    Mark processed findings as resolved, once the partner has been told that
    their tokens can't be revoked. Returns how many were resolved.
    """
    return ExposedTokenPartnerFinding.objects.filter(
        partner=partner,
        finding_id__in=[normalize_finding_id(finding_id) for finding_id in finding_ids],
        status=PartnerFindingStatus.PROCESSED,
        resolved_at__isnull=True,
    ).update(resolved_at=now)


def report_overdue_findings(now: datetime) -> dict[str, Counter[str]]:
    """
    Count, by outcome, each partner's findings that are older than the report
    age and still unresolved, and log some of their finding ids.
    """
    cutoff = now - timedelta(days=options.get("secret-scanning.partners.deadline-report-days"))
    report: dict[str, Counter[str]] = {}
    for slug in sorted(PARTNERS):
        overdue = ExposedTokenPartnerFinding.objects.filter(
            partner=slug, received_at__lt=cutoff, resolved_at__isnull=True
        )
        counts = Counter(
            {
                outcome or PartnerFindingStatus.PENDING: count
                for outcome, count in overdue.values_list("outcome")
                .annotate(count=Count("id"))
                .order_by()
            }
        )
        report[slug] = counts
        total = sum(counts.values())
        metrics.gauge("secret_scanning.partner.overdue_findings", total, tags={"partner": slug})
        if total:
            logger.warning(
                "secret_scanning.partner.overdue-findings",
                extra={
                    "partner": slug,
                    "count": total,
                    "outcomes": dict(sorted(counts.items())),
                    "finding_ids": list(
                        overdue.order_by("received_at").values_list("finding_id", flat=True)[
                            :REPORT_FINDING_IDS
                        ]
                    ),
                },
            )
    return report


def delete_old_findings(now: datetime) -> int:
    """
    Delete findings resolved long ago, and unresolved ones received even longer
    ago, in batches.
    """
    old = Q(resolved_at__lt=now - RETENTION) | Q(
        resolved_at__isnull=True, received_at__lt=now - UNRESOLVED_RETENTION
    )
    total = 0
    for _ in range(CLEANUP_MAX_BATCHES):
        ids = list(
            ExposedTokenPartnerFinding.objects.filter(old)
            .order_by("id")
            .values_list("id", flat=True)[:CLEANUP_BATCH_SIZE]
        )
        if not ids:
            break
        deleted, _ = ExposedTokenPartnerFinding.objects.filter(id__in=ids).delete()
        total += deleted
    return total
