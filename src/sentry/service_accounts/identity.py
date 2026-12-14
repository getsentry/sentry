"""
Service accounts in the user shape, at the API edge only. Inside Sentry an account is never
a user; clients written for users still see one, with `kind` saying which it is.
"""

from __future__ import annotations

from collections.abc import Iterable

from sentry.apidocs.formats import NumericIdStr, numeric_id
from sentry.service_accounts.models import ServiceAccount, ServiceAccountReplica
from sentry.users.api.serializers.user import (
    DetailedSelfUserSerializerResponse,
    UserSerializerResponse,
    UserSerializerResponseSelf,
    serialize_user_options,
)
from sentry.viewer_context import ActorType, get_viewer_context

# Account and user ids come from separate sequences. The offset puts every account above any
# user id and below 2**53, so clients that parse ids as JS numbers keep them exact.
SERVICE_ACCOUNT_USER_ID_OFFSET = 10**15

# `.invalid` never resolves (RFC 2606), so nothing can be mailed to these.
SERVICE_ACCOUNT_EMAIL_DOMAIN = "service-accounts.sentry.invalid"


def public_user_id(service_account_id: int) -> NumericIdStr:
    return numeric_id(SERVICE_ACCOUNT_USER_ID_OFFSET + service_account_id)


def service_account_id_from_user_id(user_id: int | str | None) -> int | None:
    """The service account a user id names, or None for a person's id or a non-id like `me`."""
    if user_id is None or not str(user_id).isdigit():
        return None
    number = int(user_id)
    if number < SERVICE_ACCOUNT_USER_ID_OFFSET:
        return None
    return number - SERVICE_ACCOUNT_USER_ID_OFFSET


def creator_user_id(
    created_by_id: int | None, created_by_service_account_id: int | None
) -> str | None:
    """A row's creator as a user id string, for `createdBy` fields that hold an id."""
    if created_by_id is not None:
        return str(created_by_id)
    if created_by_service_account_id is not None:
        return public_user_id(created_by_service_account_id)
    return None


def service_account_email(service_account_id: int) -> str:
    return f"service-account-{service_account_id}@{SERVICE_ACCOUNT_EMAIL_DOMAIN}"


def viewer_service_account_id() -> int | None:
    """
    The service account making this request, from the viewer context. Accurate once DRF has
    authenticated the request, as it has in permission checks and handlers.
    """
    ctx = get_viewer_context()
    if ctx is None or ctx.actor.type != ActorType.SERVICE_ACCOUNT:
        return None
    return ctx.actor.actor_id


def viewer_service_account() -> ServiceAccount | None:
    account_id = viewer_service_account_id()
    return ServiceAccount.objects.get(id=account_id) if account_id is not None else None


def serialize_service_account_as_user(
    account: ServiceAccount | ServiceAccountReplica,
) -> UserSerializerResponse:
    account_id = (
        account.service_account_id if isinstance(account, ServiceAccountReplica) else account.id
    )
    email = service_account_email(account_id)
    return {
        "id": public_user_id(account_id),
        "kind": "service_account",
        "name": account.name,
        "username": email,
        "email": email,
        "avatarUrl": "",
        "isActive": account.is_active,
        "isSuspended": False,
        "hasPasswordAuth": False,
        "isManaged": True,
        "dateJoined": account.date_added,
        "lastLogin": None,
        "has2fa": False,
        "lastActive": None,
        "isSuperuser": False,
        "isStaff": False,
        "emails": [],
        "experiments": {},
        "avatar": {"avatarType": "letter_avatar", "avatarUuid": None, "avatarUrl": None},
        "identities": [],
    }


def serialize_service_account_creators(
    service_account_ids: Iterable[int | None],
) -> dict[int | None, UserSerializerResponse]:
    """
    Service accounts that created rows, in the user shape, by account id, for a serializer's
    `createdBy`. Reads the cell replica, so call it from the cell.
    """
    ids = {account_id for account_id in service_account_ids if account_id is not None}
    if not ids:
        return {}
    return {
        replica.service_account_id: serialize_service_account_as_user(replica)
        for replica in ServiceAccountReplica.objects.filter(service_account_id__in=ids)
    }


def serialize_service_account_as_self(account: ServiceAccount) -> UserSerializerResponseSelf:
    """The account describing itself, as a user is described to themself."""
    return {
        **serialize_service_account_as_user(account),
        "options": serialize_user_options({}),
        "flags": {"newsletter_consent_prompt": False},
    }


def serialize_service_account_as_detailed_self(
    account: ServiceAccount,
) -> DetailedSelfUserSerializerResponse:
    """The account answering "who am I", as `/auth/` and `/users/me/` answer for a user."""
    return {
        **serialize_service_account_as_self(account),
        "permissions": [],
        "authenticators": [],
        "canReset2fa": False,
    }
