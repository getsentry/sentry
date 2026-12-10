import logging
import re
from collections.abc import Callable, Generator, Iterable
from contextlib import contextmanager
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Self

from django.db import router, transaction
from django.db.models import Q
from django.utils import timezone

from sentry import audit_log
from sentry.hybridcloud.models.outbox import OutboxDatabaseError, OutboxFlushError, outbox_context
from sentry.models.apitoken import ApiToken
from sentry.models.orgauthtoken import OrgAuthToken
from sentry.security.models.exposedtokenrevocation import ExposedTokenRevocation
from sentry.sentry_apps.models.sentry_app_installation_token import SentryAppInstallationToken
from sentry.service_accounts.audit import token_audit_log_data
from sentry.service_accounts.models import ServiceAccountToken
from sentry.types.token import AuthTokenType
from sentry.utils import metrics
from sentry.utils.audit import create_system_audit_entry
from sentry.utils.security.orgauthtoken_token import hash_token

logger = logging.getLogger(__name__)

REVOKED_BY_LABEL = "Sentry Security Revoker"

_NON_USER_PREFIXES = (
    AuthTokenType.ORG,
    AuthTokenType.SERVICE_ACCOUNT,
    AuthTokenType.USER_APP,
    AuthTokenType.INTEGRATION,
)


class Outcome(StrEnum):
    REVOKED = "revoked"
    ALREADY_INACTIVE = "already_inactive"
    NOT_FOUND = "not_found"
    SKIPPED_UNSUPPORTED = "skipped_unsupported"


_SHA256_HEX = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class ExposedToken:
    """
    A reported token, as the type its prefix names and the sha256 hashes it may be
    stored under. Two reports of the same token are equal.

    A legacy personal token has two hashes, since it may have been issued with or
    without the `sntryu_` prefix. `plaintexts` holds both forms of a legacy
    personal token read from plaintext, because tokens created before hashing may
    have no hash yet and can only be matched by value.
    """

    token_type: str
    hashes: frozenset[str]
    plaintexts: frozenset[str] = frozenset()

    @classmethod
    def recognize(cls, token: str) -> Self | None:
        """
        Like `from_plaintext`, but None when `token` isn't shaped like a Sentry
        token, prefixed or legacy, instead of reading it as a legacy one.
        """
        token = token.strip()
        if token.startswith(tuple(AuthTokenType)) or _SHA256_HEX.fullmatch(token):
            return cls.from_plaintext(token)
        return None

    @classmethod
    def from_plaintext(cls, token: str) -> Self:
        token = token.strip()
        if token.startswith(_NON_USER_PREFIXES):
            token_type = next(p for p in _NON_USER_PREFIXES if token.startswith(p))
            return cls(token_type, frozenset({hash_token(token)}))
        unprefixed = token.removeprefix(AuthTokenType.USER)
        plaintexts = frozenset({unprefixed, AuthTokenType.USER + unprefixed})
        return cls(
            AuthTokenType.USER,
            frozenset(hash_token(p) for p in plaintexts),
            plaintexts,
        )

    @classmethod
    def from_hashes(cls, token_type: str, hashes: Iterable[str]) -> Self:
        """
        A token reported as hashes, for callers that never see the plaintext. A
        personal token takes the hashes of both its forms, with and without the
        `sntryu_` prefix; every other type takes exactly one. Raises ValueError.
        """
        if token_type not in set(AuthTokenType):
            raise ValueError("Unknown token type.")
        hash_set = frozenset(hashes)
        if not all(_SHA256_HEX.fullmatch(h) for h in hash_set):
            raise ValueError("Hashes must be lowercase hex sha256 digests.")
        max_hashes = 2 if token_type == AuthTokenType.USER else 1
        if not 1 <= len(hash_set) <= max_hashes:
            raise ValueError(f"A {token_type} token takes 1 to {max_hashes} hash(es).")
        return cls(token_type, hash_set)


@dataclass(frozen=True)
class TokenResult:
    token_type: str
    outcome: Outcome
    organization_id: int | None = None


def revoke_exposed_tokens(
    tokens: Iterable[ExposedToken],
    *,
    reference: str,
    source: str | None = None,
    dry_run: bool = True,
) -> list[TokenResult]:
    """
    Revoke every active token in `tokens` (already deduplicated) and record each
    revocation under `reference`. With `dry_run`, report what would happen and
    change nothing.

    Each token is revoked, recorded and audit logged in its own transaction, so a
    failure leaves earlier revocations in place, and a re-run doesn't repeat any.
    """
    return [
        _revoke_token(token, reference=reference, source=source, dry_run=dry_run)
        for token in tokens
    ]


def _revoke_token(
    token: ExposedToken, *, reference: str, source: str | None, dry_run: bool
) -> TokenResult:
    if token.token_type in (AuthTokenType.USER_APP, AuthTokenType.INTEGRATION):
        # Revoking these breaks the customer's app or integration install, and
        # their refresh tokens can mint new access tokens, so they're handled manually.
        return TokenResult(token.token_type, Outcome.SKIPPED_UNSUPPORTED)
    if token.token_type == AuthTokenType.ORG:
        (token_hash,) = token.hashes
        return _deactivate_token(
            OrgAuthToken,
            AuthTokenType.ORG,
            token_hash,
            reference=reference,
            source=source,
            dry_run=dry_run,
            audit_event="ORGAUTHTOKEN_REMOVE",
            audit_data=lambda t: t.get_audit_log_data(),
        )
    if token.token_type == AuthTokenType.SERVICE_ACCOUNT:
        (token_hash,) = token.hashes
        return _deactivate_token(
            ServiceAccountToken,
            AuthTokenType.SERVICE_ACCOUNT,
            token_hash,
            reference=reference,
            source=source,
            dry_run=dry_run,
            audit_event="SERVICE_ACCOUNT_TOKEN_REMOVE",
            audit_data=lambda t: token_audit_log_data(t.service_account, t),
        )
    return _delete_user_token(token, reference=reference, source=source, dry_run=dry_run)


def _deactivate_token(
    model: type[OrgAuthToken] | type[ServiceAccountToken],
    token_type: str,
    token_hash: str,
    *,
    reference: str,
    source: str | None,
    dry_run: bool,
    audit_event: str,
    audit_data: Callable[[Any], dict[str, Any]],
) -> TokenResult:
    now = timezone.now()
    match = Q(token_hashed=token_hash)
    if model is ServiceAccountToken:
        # An OAuth token's refresh token can mint a new access token, so it's revoked too.
        match |= Q(refresh_token_hashed=token_hash)
    with _revocation_transaction(model):
        try:
            token = model.objects.select_for_update().get(match)
        except model.DoesNotExist:
            return TokenResult(token_type, Outcome.NOT_FOUND)

        inactive = token.date_deactivated is not None or (
            isinstance(token, ServiceAccountToken)
            and (
                not token.service_account.is_active
                # An expired OAuth token can still be refreshed.
                or (
                    token.refresh_token_hashed is None
                    and token.date_expires is not None
                    and token.date_expires <= now
                )
            )
        )
        result = TokenResult(
            token_type,
            Outcome.ALREADY_INACTIVE if inactive else Outcome.REVOKED,
            organization_id=token.organization_id,
        )
        if dry_run or inactive:
            return result

        token.date_deactivated = now
        token.save()
        _record(
            token, token_type, token_hash, reference, source, organization_id=token.organization_id
        )
        # No OrgAuthTokenDeleted analytics event: it tracks deletions made by users,
        # and counting security's bulk revocations would skew it.
        create_system_audit_entry(
            organization_id=token.organization_id,
            target_object=token.id,
            event=audit_log.get_event_id(audit_event),
            data={**audit_data(token), "revoked_by": REVOKED_BY_LABEL, "reference": reference},
        )
    return result


def _delete_user_token(
    token: ExposedToken, *, reference: str, source: str | None, dry_run: bool
) -> TokenResult:
    # Both forms of a legacy token can exist as separate tokens, so every match is
    # revoked. Tokens created before hashing may have no hash yet, and
    # authentication still accepts them by plaintext, so they're matched by value
    # when the plaintext is known.
    outcomes: set[Outcome] = set()
    match = Q(hashed_token__in=token.hashes)
    if token.plaintexts:
        match |= Q(token__in=token.plaintexts)
    with _revocation_transaction(ApiToken):
        matches = ApiToken.objects.select_for_update().filter(match).order_by("id")
        recorded: set[str] = set()
        for api_token in matches:
            if (
                api_token.application_id is not None
                or SentryAppInstallationToken.objects.filter(api_token_id=api_token.id).exists()
            ):
                outcomes.add(Outcome.SKIPPED_UNSUPPORTED)
                continue
            if api_token.is_expired():
                outcomes.add(Outcome.ALREADY_INACTIVE)
                continue
            outcomes.add(Outcome.REVOKED)
            if dry_run:
                continue

            # User tokens aren't org-scoped, so there's no org audit log entry; the
            # revocation record is the audit trail.
            token_hash = api_token.hashed_token or hash_token(api_token.token)
            if token_hash not in recorded:
                recorded.add(token_hash)
                _record(
                    api_token,
                    AuthTokenType.USER,
                    token_hash,
                    reference,
                    source,
                    user_id=api_token.user_id,
                )
            api_token.delete()

    # A skipped match needs manual handling even when another match was revoked,
    # so it's reported first.
    for outcome in (Outcome.SKIPPED_UNSUPPORTED, Outcome.REVOKED, Outcome.ALREADY_INACTIVE):
        if outcome in outcomes:
            return TokenResult(AuthTokenType.USER, outcome)
    return TokenResult(AuthTokenType.USER, Outcome.NOT_FOUND)


@contextmanager
def _revocation_transaction(
    model: type[OrgAuthToken] | type[ServiceAccountToken] | type[ApiToken],
) -> Generator[None]:
    """
    Runs a revocation in a transaction that writes the token's outboxes, which is
    how the revocation reaches the replicas that cells authenticate against.
    """
    body_finished = False
    try:
        with outbox_context(transaction.atomic(using=router.db_for_write(model))):
            yield
            body_finished = True
    except (OutboxDatabaseError, OutboxFlushError):
        if not body_finished:
            raise
        # The revocation and its outboxes are committed, so the replicas catch up
        # the next time the outboxes drain.
        metrics.incr("exposed_tokens.outbox_flush_failure")
        logger.warning("exposed_tokens.outbox-flush-failure", exc_info=True)


def _record(
    token: OrgAuthToken | ServiceAccountToken | ApiToken,
    token_type: str,
    token_hash: str,
    reference: str,
    source: str | None,
    *,
    organization_id: int | None = None,
    user_id: int | None = None,
) -> None:
    if isinstance(token, ApiToken):
        created_by_id, date_last_used, project_last_used_id = token.user_id, None, None
    else:
        created_by_id, date_last_used = token.created_by_id, token.date_last_used
        project_last_used_id = (
            token.project_last_used_id if isinstance(token, OrgAuthToken) else None
        )
    ExposedTokenRevocation.objects.create(
        token_hash=token_hash,
        token_type=token_type,
        token_id=token.id,
        token_last_characters=token.token_last_characters,
        token_name=token.name,
        scopes=sorted(token.scope_list),
        token_date_added=token.date_added,
        created_by_id=created_by_id,
        date_last_used=date_last_used,
        project_last_used_id=project_last_used_id,
        organization_id=organization_id,
        user_id=user_id,
        reference=reference,
        source=source,
    )
