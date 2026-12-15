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

from sentry import audit_log, deletions
from sentry.hybridcloud.models.outbox import OutboxDatabaseError, OutboxFlushError, outbox_context
from sentry.models.apiauthorization import ApiAuthorization
from sentry.models.apigrant import ApiGrant
from sentry.models.apitoken import ApiToken
from sentry.models.orgauthtoken import OrgAuthToken
from sentry.security.models.exposedtokenrevocation import (
    ExposedTokenAction,
    ExposedTokenCredential,
    ExposedTokenKind,
    ExposedTokenNotificationStatus,
    ExposedTokenRevocation,
)
from sentry.sentry_apps.models.sentry_app import SentryApp
from sentry.sentry_apps.models.sentry_app_installation import SentryAppInstallation
from sentry.sentry_apps.models.sentry_app_installation_for_provider import (
    SentryAppInstallationForProvider,
)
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
    # Set for ApiTokens that belong to an integration or OAuth application.
    token_kind: ExposedTokenKind | None = None


_INTEGRATION_KINDS = (
    ExposedTokenKind.INTERNAL_INTEGRATION,
    ExposedTokenKind.SCIM,
    ExposedTokenKind.PUBLIC_INTEGRATION,
)
# The revocation record's token_type. Sentry doesn't issue these prefixes, so
# the tokens arrive unprefixed and are told apart by what they belong to.
_KIND_TOKEN_TYPES: dict[ExposedTokenKind, str] = {
    ExposedTokenKind.INTERNAL_INTEGRATION: AuthTokenType.INTEGRATION,
    ExposedTokenKind.SCIM: AuthTokenType.INTEGRATION,
    ExposedTokenKind.PUBLIC_INTEGRATION: AuthTokenType.INTEGRATION,
    ExposedTokenKind.OAUTH_CONFIDENTIAL: AuthTokenType.USER_APP,
    ExposedTokenKind.OAUTH_PUBLIC: AuthTokenType.USER_APP,
}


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
    return _revoke_api_tokens(token, reference=reference, source=source, dry_run=dry_run)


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
    with _revocation_transaction(model):
        try:
            token = model.objects.select_for_update().get(token_hashed=token_hash)
        except model.DoesNotExist:
            return TokenResult(token_type, Outcome.NOT_FOUND)

        inactive = token.date_deactivated is not None or (
            isinstance(token, ServiceAccountToken)
            and (
                not token.service_account.is_active
                or (token.date_expires is not None and token.date_expires <= now)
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


@dataclass(frozen=True)
class _AppToken:
    """What an ApiToken with an application belongs to."""

    kind: ExposedTokenKind
    sentry_app: SentryApp | None = None
    installation: SentryAppInstallation | None = None
    install_token: SentryAppInstallationToken | None = None


def _revoke_api_tokens(
    token: ExposedToken, *, reference: str, source: str | None, dry_run: bool
) -> TokenResult:
    # Both forms of a legacy token can exist as separate tokens, so every match is
    # revoked. Tokens created before hashing may have no hash yet, and
    # authentication still accepts them by plaintext, so they're matched by value
    # when the plaintext is known. A reported refresh token matches the access
    # token it belongs to.
    results: list[TokenResult] = []
    match = Q(hashed_token__in=token.hashes) | Q(hashed_refresh_token__in=token.hashes)
    if token.plaintexts:
        match |= Q(token__in=token.plaintexts) | Q(refresh_token__in=token.plaintexts)
    with _revocation_transaction(ApiToken):
        matches = ApiToken.objects.select_for_update().filter(match).order_by("id")
        recorded: set[str] = set()
        deleted: set[int] = set()
        for api_token in matches:
            if api_token.id in deleted:
                continue
            app_token = _classify(api_token)
            if app_token is None:
                results.append(
                    _delete_user_token(
                        api_token,
                        reference=reference,
                        source=source,
                        dry_run=dry_run,
                        recorded=recorded,
                    )
                )
                continue
            access = api_token.hashed_token in token.hashes or api_token.token in token.plaintexts
            if access:
                result = _revoke_app_access_token(
                    api_token,
                    app_token,
                    reference=reference,
                    source=source,
                    dry_run=dry_run,
                    recorded=recorded,
                    deleted=deleted,
                )
            else:
                result = _revoke_app_refresh_token(
                    api_token,
                    app_token,
                    reference=reference,
                    source=source,
                    dry_run=dry_run,
                    recorded=recorded,
                    deleted=deleted,
                )
            results.append(result)

    # A skipped match needs manual handling even when another match was revoked,
    # so it's reported first.
    for outcome in (Outcome.SKIPPED_UNSUPPORTED, Outcome.REVOKED, Outcome.ALREADY_INACTIVE):
        for result in results:
            if result.outcome == outcome:
                return result
    return TokenResult(token.token_type, Outcome.NOT_FOUND)


def _classify(api_token: ApiToken) -> _AppToken | None:
    """None for a personal token."""
    # An installation token belongs to one installation, as its token endpoint assumes.
    install_token = SentryAppInstallationToken.objects.select_related(
        "sentry_app_installation__sentry_app"
    ).get_or_none(api_token_id=api_token.id)
    installation: SentryAppInstallation | None
    if install_token is not None:
        installation = install_token.sentry_app_installation
    else:
        installation = SentryAppInstallation.objects.select_related("sentry_app").get_or_none(
            api_token_id=api_token.id
        )
    if installation is not None:
        sentry_app = installation.sentry_app
        if not sentry_app.is_internal:
            kind = ExposedTokenKind.PUBLIC_INTEGRATION
        elif SentryAppInstallationForProvider.objects.filter(
            sentry_app_installation_id=installation.id, provider__endswith="_scim"
        ).exists():
            kind = ExposedTokenKind.SCIM
        else:
            kind = ExposedTokenKind.INTERNAL_INTEGRATION
        return _AppToken(kind, sentry_app, installation, install_token)

    if api_token.application_id is None:
        return None
    unclaimed_app = SentryApp.objects.get_or_none(application_id=api_token.application_id)
    if unclaimed_app is not None:
        # A sentry app token that no installation claims. Without the installation
        # it can't be revoked safely, so it's left for manual handling.
        return _AppToken(
            ExposedTokenKind.INTERNAL_INTEGRATION
            if unclaimed_app.is_internal
            else ExposedTokenKind.PUBLIC_INTEGRATION,
            unclaimed_app,
        )
    application = api_token.application
    assert application is not None
    if application.is_public:
        return _AppToken(ExposedTokenKind.OAUTH_PUBLIC)
    return _AppToken(ExposedTokenKind.OAUTH_CONFIDENTIAL)


def _revoke_app_access_token(
    api_token: ApiToken,
    app_token: _AppToken,
    *,
    reference: str,
    source: str | None,
    dry_run: bool,
    recorded: set[str],
    deleted: set[int],
) -> TokenResult:
    kind = app_token.kind
    organization_id = _organization_id(app_token)

    def result(outcome: Outcome) -> TokenResult:
        return TokenResult(
            _KIND_TOKEN_TYPES[kind], outcome, organization_id=organization_id, token_kind=kind
        )

    if api_token.is_expired():
        return result(Outcome.ALREADY_INACTIVE)
    if kind in _INTEGRATION_KINDS and (
        app_token.installation is None
        or (
            kind != ExposedTokenKind.PUBLIC_INTEGRATION
            and app_token.sentry_app is not None
            and app_token.sentry_app.metadata.get("partnership_restricted", False)
        )
    ):
        return result(Outcome.SKIPPED_UNSUPPORTED)
    if dry_run:
        return result(Outcome.REVOKED)

    now = timezone.now()
    token_hash = api_token.hashed_token or hash_token(api_token.token)
    action = (
        ExposedTokenAction.EXPIRED
        if kind in (ExposedTokenKind.PUBLIC_INTEGRATION, ExposedTokenKind.OAUTH_CONFIDENTIAL)
        else ExposedTokenAction.DELETED
    )
    if token_hash not in recorded:
        recorded.add(token_hash)
        _record_app_token(
            api_token,
            app_token,
            token_hash,
            reference,
            source,
            action=action,
            credential=ExposedTokenCredential.ACCESS,
        )

    if kind in (ExposedTokenKind.INTERNAL_INTEGRATION, ExposedTokenKind.SCIM):
        _delete_integration_token(api_token, app_token, reference)
        deleted.add(api_token.id)
    elif kind == ExposedTokenKind.OAUTH_PUBLIC:
        # A public client refreshes without a secret, and its refresh token is
        # stored next to the access token, so the whole authorization goes.
        deleted.update(_delete_authorization(api_token))
    else:
        # Deleting a public integration's token would leave its installation
        # without one, and the integration couldn't refresh. An OAuth client with
        # a secret gets a new token with its refresh token.
        api_token.update(expires_at=now)
    return result(Outcome.REVOKED)


def _revoke_app_refresh_token(
    api_token: ApiToken,
    app_token: _AppToken,
    *,
    reference: str,
    source: str | None,
    dry_run: bool,
    recorded: set[str],
    deleted: set[int],
) -> TokenResult:
    # A refresh token works after its access token expires, so expiry doesn't matter.
    kind = app_token.kind
    organization_id = _organization_id(app_token)
    integration = kind in _INTEGRATION_KINDS
    # An integration's refresh token is useless without its client secret, and it's
    # replaced on the next refresh. It's recorded, so a later report of it isn't
    # rechecked as not found.
    outcome = Outcome.ALREADY_INACTIVE if integration else Outcome.REVOKED
    result = TokenResult(
        _KIND_TOKEN_TYPES[kind], outcome, organization_id=organization_id, token_kind=kind
    )
    if dry_run:
        return result

    if api_token.refresh_token is not None:
        token_hash = hash_token(api_token.refresh_token)
    else:
        assert api_token.hashed_refresh_token is not None
        token_hash = api_token.hashed_refresh_token
    # An integration refresh token survives its revocation, so a rerun with the
    # same reference finds it again after it's recorded.
    already_recorded = (
        integration
        and ExposedTokenRevocation.objects.filter(
            reference=reference, token_hash=token_hash
        ).exists()
    )
    if token_hash not in recorded and not already_recorded:
        recorded.add(token_hash)
        _record_app_token(
            api_token,
            app_token,
            token_hash,
            reference,
            source,
            action=ExposedTokenAction.NONE if integration else ExposedTokenAction.DELETED,
            credential=ExposedTokenCredential.REFRESH,
        )
    if not integration:
        deleted.update(_delete_authorization(api_token))
    return result


def _organization_id(app_token: _AppToken) -> int | None:
    if app_token.kind == ExposedTokenKind.PUBLIC_INTEGRATION:
        # The vendor that owns the integration can fix what exposed the token.
        return app_token.sentry_app.owner_id if app_token.sentry_app else None
    if app_token.installation is not None:
        return app_token.installation.organization_id
    return None


def _delete_integration_token(api_token: ApiToken, app_token: _AppToken, reference: str) -> None:
    installation, sentry_app = app_token.installation, app_token.sentry_app
    assert installation is not None and sentry_app is not None
    # Deleted the way the internal integration token endpoint deletes them.
    if app_token.install_token is not None:
        deletions.exec_sync(app_token.install_token)
    else:
        api_token.delete()
    create_system_audit_entry(
        organization_id=installation.organization_id,
        target_object=api_token.id,
        event=audit_log.get_event_id("INTERNAL_INTEGRATION_REMOVE_TOKEN"),
        data={
            "sentry_app": sentry_app.name,
            "sentry_app_installation_uuid": installation.uuid,
            "revoked_by": REVOKED_BY_LABEL,
            "reference": reference,
        },
    )


def _delete_authorization(api_token: ApiToken) -> set[int]:
    """
    Delete the user's OAuth authorization of the token's application, the way a
    user revoking it does. Returns the ids of the tokens deleted.
    """
    tokens = ApiToken.objects.filter(
        user_id=api_token.user_id,
        application_id=api_token.application_id,
        scoping_organization_id=api_token.scoping_organization_id,
    )
    deleted = set()
    for other in tokens:
        deleted.add(other.id)
        other.delete()
    for grant in ApiGrant.objects.filter(
        user_id=api_token.user_id,
        application_id=api_token.application_id,
        organization_id=api_token.scoping_organization_id,
    ):
        grant.delete()
    for authorization in ApiAuthorization.objects.filter(
        user_id=api_token.user_id,
        application_id=api_token.application_id,
        organization_id=api_token.scoping_organization_id,
    ):
        authorization.delete()
    return deleted


def _delete_user_token(
    api_token: ApiToken,
    *,
    reference: str,
    source: str | None,
    dry_run: bool,
    recorded: set[str],
) -> TokenResult:
    if api_token.is_expired():
        return TokenResult(AuthTokenType.USER, Outcome.ALREADY_INACTIVE)
    if dry_run:
        return TokenResult(AuthTokenType.USER, Outcome.REVOKED)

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
    return TokenResult(AuthTokenType.USER, Outcome.REVOKED)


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


def _record_app_token(
    api_token: ApiToken,
    app_token: _AppToken,
    token_hash: str,
    reference: str,
    source: str | None,
    *,
    action: ExposedTokenAction,
    credential: ExposedTokenCredential,
) -> None:
    kind = app_token.kind
    integration = kind in _INTEGRATION_KINDS
    if credential == ExposedTokenCredential.REFRESH:
        last_characters = api_token.refresh_token[-4:] if api_token.refresh_token else None
    else:
        last_characters = api_token.token_last_characters
    ExposedTokenRevocation.objects.create(
        token_hash=token_hash,
        token_type=_KIND_TOKEN_TYPES[kind],
        token_kind=kind,
        action=action,
        credential=credential,
        token_id=api_token.id,
        token_last_characters=last_characters,
        token_name=api_token.name,
        scopes=sorted(api_token.scope_list),
        token_date_added=api_token.date_added,
        # An integration token's user is the integration's proxy user.
        created_by_id=None if integration else api_token.user_id,
        organization_id=_organization_id(app_token),
        user_id=None if integration else api_token.user_id,
        application_id=api_token.application_id,
        sentry_app_id=app_token.sentry_app.id if app_token.sentry_app else None,
        sentry_app_installation_id=app_token.installation.id if app_token.installation else None,
        scoping_organization_id=api_token.scoping_organization_id,
        reference=reference,
        source=source,
        notification_status=(
            ExposedTokenNotificationStatus.NOT_NEEDED
            if action == ExposedTokenAction.NONE
            else ExposedTokenNotificationStatus.PENDING
        ),
    )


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
