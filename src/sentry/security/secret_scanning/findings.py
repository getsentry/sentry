import logging
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import meteorjson as orjson
from django.db.models import Count, F, Q, QuerySet
from django.utils import timezone

from sentry import options
from sentry.db.postgres.base import remove_null
from sentry.security.exposed_token_notices import (
    PARTNER_REFERENCE_PREFIX,
    SELF_REPORT_REFERENCE_PREFIX,
    send_exposed_token_notices,
    unnotified_public_references,
)
from sentry.security.exposed_tokens import ExposedToken, revoke_exposed_tokens
from sentry.security.models.exposedtokenpartnerfinding import (
    FINDING_ID_MAX_LENGTH,
    SOURCE_MAX_LENGTH,
    URL_MAX_LENGTH,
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

# The `partner` value stored for tokens submitted to the public self-service
# revocation endpoint, which has no signed partner behind it.
PUBLIC_PARTNER = "public"

# The `partner` value stored for tokens GitHub's secret scanning reports. GitHub
# has its own endpoint and signature scheme, so it has no `PartnerConfig`.
GITHUB_PARTNER = "github"

# Nothing more is owed for these. An unrecognized token isn't a Sentry token.
_RESOLVED_OUTCOMES = (
    PartnerFindingOutcome.REVOKED,
    PartnerFindingOutcome.ALREADY_INACTIVE,
    PartnerFindingOutcome.UNRECOGNIZED,
)

MAX_FINDINGS = 100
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


class InvalidPayload(Exception):
    pass


class TooManyFindings(InvalidPayload):
    pass


@dataclass(frozen=True)
class ParsedFinding:
    finding_id: str
    token_type: str
    hashes: frozenset[str]
    url: str
    source: str


def parse_findings(payload: bytes) -> list[ParsedFinding]:
    """
    Parse a partner delivery, a JSON array of {id, token, url, source}, into
    findings that hold only the token's type and hashes. Raises InvalidPayload
    when the body isn't an array. Malformed findings are skipped, so they don't
    hold up the rest of the delivery.
    """
    try:
        items = orjson.loads(payload)
    except orjson.JSONDecodeError as e:
        raise InvalidPayload("Body is not JSON") from e
    if not isinstance(items, list):
        raise InvalidPayload("Body is not a JSON array")
    if len(items) > MAX_FINDINGS:
        raise TooManyFindings(f"At most {MAX_FINDINGS} findings per request")
    findings = []
    for item in items:
        try:
            findings.append(_parse_finding(item))
        except InvalidPayload:
            metrics.incr("secret_scanning.partner.invalid_findings", sample_rate=1.0)
    return findings


def parse_self_reported_tokens(tokens: Iterable[str]) -> list[ParsedFinding]:
    """
    Parse the plaintext tokens a public caller submitted into findings that hold
    only each token's type and hashes. A token not shaped like a Sentry token is
    dropped rather than stored, and the caller returns the same response either
    way, so this is no validity oracle. Duplicates collapse to one finding.
    """
    return _recognized_findings((token, "", "") for token in tokens)


def parse_github_findings(alerts: Iterable[dict[str, Any]]) -> list[ParsedFinding]:
    """
    Parse GitHub secret scanning alerts into findings, the same way as
    `parse_self_reported_tokens` but keeping where each token was found.
    """
    return _recognized_findings(
        (alert["token"], _text(alert.get("url")), _text(alert.get("source"))) for alert in alerts
    )


def _recognized_findings(reports: Iterable[tuple[str, str, str]]) -> list[ParsedFinding]:
    """A finding for each distinct token that looks like ours, from (token, url, source)."""
    findings: list[ParsedFinding] = []
    seen: set[str] = set()
    for token, url, source in reports:
        exposed = ExposedToken.recognize(token)
        if exposed is None:
            continue
        finding_id = normalize_finding_id(None, exposed.hashes)
        if finding_id in seen:
            continue
        seen.add(finding_id)
        findings.append(
            ParsedFinding(
                finding_id=finding_id,
                token_type=exposed.token_type,
                hashes=exposed.hashes,
                url=url[:URL_MAX_LENGTH],
                source=source[:SOURCE_MAX_LENGTH],
            )
        )
    return findings


def _parse_finding(item: object) -> ParsedFinding:
    if not isinstance(item, dict):
        raise InvalidPayload("Finding is not an object")
    token = item.get("token")
    token = token.strip() if isinstance(token, str) else ""
    if not token:
        raise InvalidPayload("Finding has no token")
    token_type, hashes = _classify(token)
    # Anything else that's off is fixed up rather than dropping a live token.
    return ParsedFinding(
        finding_id=normalize_finding_id(item.get("id"), hashes),
        token_type=token_type,
        hashes=hashes,
        url=_text(item.get("url"))[:URL_MAX_LENGTH],
        source=_text(item.get("source"))[:SOURCE_MAX_LENGTH],
    )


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


def _classify(token: str) -> tuple[str, frozenset[str]]:
    exposed = ExposedToken.recognize(token)
    if exposed is not None:
        return exposed.token_type, exposed.hashes
    # Recorded rather than rejected, so the partner doesn't retry it forever.
    return UNRECOGNIZED_TOKEN_TYPE, frozenset({hash_token(token)})


def save_findings(
    partner: str, findings: Sequence[ParsedFinding], *, pending_only: bool = True
) -> list[int]:
    """
    Save new findings as pending and return finding ids for the submitted
    findings. A finding delivered before is not saved again.

    By default only the ids still pending are returned. Pass pending_only=False
    to get every submitted finding's id regardless of status, so the caller can
    enqueue an amount of work that doesn't depend on which tokens already matched.
    """
    if not findings:
        return []
    ExposedTokenPartnerFinding.objects.bulk_create(
        [
            ExposedTokenPartnerFinding(
                partner=partner,
                finding_id=finding.finding_id,
                token_type=finding.token_type,
                hashes=sorted(finding.hashes),
                url=finding.url,
                source=finding.source,
            )
            for finding in findings
        ],
        ignore_conflicts=True,
    )
    rows = ExposedTokenPartnerFinding.objects.filter(
        partner=partner,
        finding_id__in=[finding.finding_id for finding in findings],
    )
    if pending_only:
        rows = rows.filter(status=PartnerFindingStatus.PENDING)
    return list(rows.order_by("id").values_list("id", flat=True))


# Sources with their own dry-run flag, apart from the shared partner flag, so
# each can roll out while the others are still a dry run.
_SOURCE_DRY_RUN_OPTIONS = {
    PUBLIC_PARTNER: "secret-scanning.public.dry-run",
    GITHUB_PARTNER: "secret-scanning.github.dry-run",
}


def _is_dry_run(finding: ExposedTokenPartnerFinding) -> bool:
    """Whether the finding's source is in dry run."""
    return options.get(
        _SOURCE_DRY_RUN_OPTIONS.get(finding.partner, "secret-scanning.partners.dry-run")
    )


def _live_source_filter() -> Q | None:
    """
    Limits a sweep to findings whose source is live. Returns None when every
    source is live (no filter needed), or a Q that matches nothing when every
    source is in dry run. During a source's dry run its findings are checked once
    on delivery and then left for the sweeper to pick up once the dry run ends.
    """
    dry = [partner for partner, option in _SOURCE_DRY_RUN_OPTIONS.items() if options.get(option)]
    if not options.get("secret-scanning.partners.dry-run"):
        # Every partner is live, so only the sources still in dry run are left out.
        return ~Q(partner__in=dry) if dry else None
    # The partners are in dry run, so only the other sources that are live sweep.
    live = [partner for partner in _SOURCE_DRY_RUN_OPTIONS if partner not in dry]
    return Q(partner__in=live) if live else Q(pk__in=())


def process_findings(finding_ids: Sequence[int]) -> None:
    """
    Revoke the token of each pending finding and record the outcome. A finding
    that fails goes back to pending for the sweeper to retry. Notices are left
    to the sweeper, so an organization gets one email per sweep rather than one
    per token.

    In a dry run, log the outcome a revocation would have, revoke nothing, and
    leave the finding pending.
    """
    rows = ExposedTokenPartnerFinding.objects.in_bulk(finding_ids)
    for finding_id in finding_ids:
        finding = rows.get(finding_id)
        if finding is None or not _claim(finding):
            continue
        dry_run = _is_dry_run(finding)
        try:
            result = _process(finding, dry_run=dry_run)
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
        if finding.partner == PUBLIC_PARTNER and result.outcome == PartnerFindingOutcome.NOT_FOUND:
            _discard(finding)
        elif dry_run:
            _release(finding)
        else:
            _finish(finding, result.outcome)
        # The organization stays out of the metric tags to keep them low cardinality.
        logger.info(
            "secret_scanning.partner.finding-processed",
            extra={
                "finding": finding.id,
                "partner": finding.partner,
                "outcome": result.outcome,
                "token_type": result.token_type,
                "token_kind": result.token_kind,
                "organization_id": result.organization_id,
                "dry_run": dry_run,
                "source": finding.source,
            },
        )
        metrics.incr(
            "secret_scanning.partner.findings",
            tags={
                "partner": finding.partner,
                "outcome": result.outcome,
                "token_type": result.token_type,
                "token_kind": result.token_kind or "none",
                "dry_run": dry_run,
            },
            sample_rate=1.0,
        )


def _claim(finding: ExposedTokenPartnerFinding) -> bool:
    # Claim first, so a finding delivered twice is revoked once: a second run
    # would find a deleted personal token gone and record it as not found.
    return bool(
        ExposedTokenPartnerFinding.objects.filter(
            id=finding.id, status=PartnerFindingStatus.PENDING
        ).update(status=PartnerFindingStatus.PROCESSING, processed_at=timezone.now())
    )


@dataclass(frozen=True)
class _ProcessedFinding:
    outcome: PartnerFindingOutcome
    token_type: str
    organization_id: int | None = None
    token_kind: str | None = None


def _process(finding: ExposedTokenPartnerFinding, *, dry_run: bool) -> _ProcessedFinding:
    if finding.token_type == UNRECOGNIZED_TOKEN_TYPE:
        return _ProcessedFinding(PartnerFindingOutcome.UNRECOGNIZED, finding.token_type)

    today = timezone.now().date().isoformat()
    if finding.partner == PUBLIC_PARTNER:
        reference = f"{SELF_REPORT_REFERENCE_PREFIX}{today}"
    else:
        reference = f"{PARTNER_REFERENCE_PREFIX}{finding.partner}:{today}"
    (result,) = revoke_exposed_tokens(
        [ExposedToken.from_hashes(finding.token_type, finding.hashes)],
        reference=reference,
        source=f"{finding.source} {finding.url}".strip(),
        dry_run=dry_run,
    )
    outcome = PartnerFindingOutcome(result.outcome)
    if (
        outcome == PartnerFindingOutcome.NOT_FOUND
        and ExposedTokenRevocation.objects.filter(token_hash__in=finding.hashes).exists()
    ):
        # Revoking a personal token deletes it, so a later report of the same
        # token finds nothing.
        outcome = PartnerFindingOutcome.ALREADY_INACTIVE
    return _ProcessedFinding(outcome, result.token_type, result.organization_id, result.token_kind)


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


def _release(finding: ExposedTokenPartnerFinding) -> None:
    ExposedTokenPartnerFinding.objects.filter(
        id=finding.id, status=PartnerFindingStatus.PROCESSING
    ).update(status=PartnerFindingStatus.PENDING, processed_at=None)


def _discard(finding: ExposedTokenPartnerFinding) -> None:
    # A public self-report that matches no token is arbitrary untrusted input, so
    # drop it rather than keep a durable row or recheck it daily. Done in a dry
    # run too: a token that matches nothing now has nothing to revoke later.
    ExposedTokenPartnerFinding.objects.filter(
        id=finding.id, status=PartnerFindingStatus.PROCESSING
    ).delete()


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
    pending = ExposedTokenPartnerFinding.objects.filter(
        status=PartnerFindingStatus.PENDING, received_at__lt=now - STALE_PENDING
    )
    live = _live_source_filter()
    if live is not None:
        pending = pending.filter(live)
    return list(pending.order_by("id").values_list("id", flat=True)[:SWEEP_LIMIT])


def send_pending_notices(now: datetime) -> None:
    """
    Send recent found-in-public notices that are still pending, one per organization or
    user for each day's reference.
    """
    for reference in unnotified_public_references(now - NOTICE_RETRY):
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
    not_found = ExposedTokenPartnerFinding.objects.filter(
        status=PartnerFindingStatus.PROCESSED,
        outcome=PartnerFindingOutcome.NOT_FOUND,
        resolved_at__isnull=True,
        received_at__gte=now - NOT_FOUND_RECHECK,
    )
    live = _live_source_filter()
    if live is not None:
        not_found = not_found.filter(live)
    ids = list(
        # Least recently checked first, so every finding gets its turn.
        not_found.order_by("processed_at").values_list("id", flat=True)[:SWEEP_LIMIT]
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
        metrics.gauge(
            "secret_scanning.partner.overdue_findings",
            total,
            tags={"partner": slug},
            sample_rate=1.0,
        )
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
