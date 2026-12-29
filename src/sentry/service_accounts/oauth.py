"""
OAuth tokens issued to a service account. They're `ServiceAccountToken`s tied to the
application, so they authenticate, show up and get revoked like the account's other tokens.
An approval leaves an `ApiGrant` or `ApiDeviceCode` with `service_account_id`, and the token
endpoint exchanges it here.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field

from django.db import router, transaction
from django.utils import timezone

from sentry.api.utils import generate_locality_url
from sentry.hybridcloud.models.outbox import OutboxDatabaseError, OutboxFlushError, outbox_context
from sentry.models.apiapplication import ApiApplication
from sentry.models.apigrant import InvalidGrantError
from sentry.models.apitoken import DEFAULT_EXPIRATION, TokenRefreshError
from sentry.models.organizationmapping import OrganizationMapping
from sentry.service_accounts.models import MAX_NAME_LENGTH, ServiceAccount, ServiceAccountToken
from sentry.service_accounts.tokens import generate_token, stored_token_fields
from sentry.types.cell import get_locality_name_for_cell
from sentry.utils.security.orgauthtoken_token import hash_token

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class IssuedOAuthToken:
    token: ServiceAccountToken
    # Only ever returned to the client. The row keeps their hashes.
    access_token: str = field(repr=False)
    refresh_token: str = field(repr=False)


def _generate_token_pair(organization_id: int) -> tuple[str, str]:
    # Both use the org token layout, so secret scanning reports a leaked refresh token too.
    mapping = OrganizationMapping.objects.get(organization_id=organization_id)
    region_url = generate_locality_url(get_locality_name_for_cell(mapping.cell_name))
    return generate_token(mapping.slug, region_url), generate_token(mapping.slug, region_url)


def issue_oauth_token(
    *,
    service_account_id: int,
    organization_id: int,
    application: ApiApplication,
    scope_list: Sequence[str],
    approved_by_id: int | None,
) -> IssuedOAuthToken:
    """
    Issue a token for an approval. Call it in the transaction that consumes the approval,
    with outboxes enabled. Raises InvalidGrantError when the account was deleted since.
    """
    # Locks out a concurrent delete, which deactivates the account's tokens under the same
    # lock, so it can't miss this one.
    service_account = ServiceAccount.objects.select_for_update().get_or_none(
        id=service_account_id, organization_id=organization_id, is_active=True
    )
    if service_account is None:
        raise InvalidGrantError("service account not active")

    access_token, refresh_token = _generate_token_pair(organization_id)
    stored = stored_token_fields(access_token)
    token = ServiceAccountToken.objects.create(
        service_account=service_account,
        organization_id=organization_id,
        name=application.name[:MAX_NAME_LENGTH],
        scope_list=sorted(set(scope_list)),
        token_hashed=stored.token_hashed,
        token_last_characters=stored.token_last_characters,
        created_by_id=approved_by_id,
        date_expires=timezone.now() + DEFAULT_EXPIRATION,
        application=application,
        refresh_token_hashed=hash_token(refresh_token),
    )
    return IssuedOAuthToken(token=token, access_token=access_token, refresh_token=refresh_token)


def refresh_oauth_token(application: ApiApplication, refresh_token: str) -> IssuedOAuthToken:
    """
    Replace the token's access and refresh token, as `ApiToken.refresh` does. The old
    refresh token stops working, so a second request with it fails.
    """
    issued: IssuedOAuthToken | None = None
    try:
        with outbox_context(transaction.atomic(using=router.db_for_write(ServiceAccountToken))):
            # Lock only the token: deactivate() locks the account and then its tokens, so
            # locking the account here too would take the same rows in the other order.
            token = (
                ServiceAccountToken.objects.select_for_update(of=("self",))
                .select_related("service_account")
                .get_or_none(
                    application=application,
                    refresh_token_hashed=hash_token(refresh_token),
                    date_deactivated__isnull=True,
                )
            )
            if token is None or not token.service_account.is_active:
                raise TokenRefreshError("invalid refresh token")

            access_token, new_refresh_token = _generate_token_pair(token.organization_id)
            stored = stored_token_fields(access_token)
            token.token_hashed = stored.token_hashed
            token.token_last_characters = stored.token_last_characters
            token.refresh_token_hashed = hash_token(new_refresh_token)
            token.date_expires = timezone.now() + DEFAULT_EXPIRATION
            token.save()
            issued = IssuedOAuthToken(
                token=token, access_token=access_token, refresh_token=new_refresh_token
            )
    except (OutboxDatabaseError, OutboxFlushError):
        if issued is None:
            raise
        # The rotation and its outbox are committed, so the cell catches up when the outbox
        # drains. Failing here would lose the only copy of the new tokens.
        logger.warning(
            "service_accounts.oauth.refresh.outbox-flush-failure",
            extra={"token_id": issued.token.id, "application_id": application.id},
            exc_info=True,
        )
    assert issued is not None
    return issued
