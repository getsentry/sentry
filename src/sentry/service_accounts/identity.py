"""
Service accounts in the user shape, at the API edge only. Inside Sentry an account is never
a user; clients written for users still see one, with `kind` saying which it is.
"""

from __future__ import annotations

from collections.abc import Iterable

from rest_framework.exceptions import AuthenticationFailed

from sentry.apidocs.formats import NumericIdStr, numeric_id
from sentry.db.models import BoundedBigIntegerField
from sentry.service_accounts.models import ServiceAccount, ServiceAccountReplica
from sentry.service_accounts.services.service_account.model import RpcServiceAccount
from sentry.users.api.serializers.user import (
    DetailedSelfUserSerializerResponse,
    UserSerializerResponse,
    UserSerializerResponseSelf,
    serialize_user_options,
)
from sentry.viewer_context import ActorType, get_viewer_context

# `.invalid` never resolves (RFC 2606), so nothing can be mailed to these.
SERVICE_ACCOUNT_EMAIL_DOMAIN = "service-accounts.sentry.invalid"


def public_user_id(
    account: ServiceAccount | ServiceAccountReplica | RpcServiceAccount,
) -> NumericIdStr:
    """The account's id in the user shape, taken from the user id sequence so no user has it."""
    if account.public_user_id is None:
        raise ValueError(f"Service account {account.name!r} has no public_user_id")
    return numeric_id(account.public_user_id)


def _parse_public_user_id(value: int | str | None) -> int | None:
    """The number an id from a path or a body names, or None if no account could have it."""
    if value is None or not str(value).isdigit():
        return None
    number = int(value)
    if number > BoundedBigIntegerField.MAX_VALUE:
        return None
    return number


def get_service_account(organization_id: int, account_id: int | str) -> ServiceAccount | None:
    """The org's active account with this public user id, the id the API shows."""
    number = _parse_public_user_id(account_id)
    if number is None:
        return None
    return ServiceAccount.objects.get_or_none(
        public_user_id=number, organization_id=organization_id, is_active=True
    )


def service_account_id_from_user_id(user_id: int | str | None) -> int | None:
    """
    The service account whose public user id this is, or None for a person's id or a non-id
    like `me`. Reads control.
    """
    number = _parse_public_user_id(user_id)
    if number is None:
        return None
    account = ServiceAccount.objects.get_or_none(public_user_id=number)
    if account is None:
        return None
    return account.id


def is_service_account_user_id(user_id: int, organization_id: int) -> bool:
    """Whether this user id is the public id of one of the org's accounts. Reads the cell."""
    if not 0 < user_id <= BoundedBigIntegerField.MAX_VALUE:
        return False
    return ServiceAccountReplica.objects.filter(
        organization_id=organization_id, public_user_id=user_id
    ).exists()


def service_account_email(account: ServiceAccount | ServiceAccountReplica) -> str:
    return f"service-account-{public_user_id(account)}@{SERVICE_ACCOUNT_EMAIL_DOMAIN}"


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
    if account_id is None:
        return None
    try:
        return ServiceAccount.objects.get(id=account_id)
    except ServiceAccount.DoesNotExist:
        # Deleted since authentication, as when its organization is deleted.
        raise AuthenticationFailed


def serialize_service_account_as_user(
    account: ServiceAccount | ServiceAccountReplica,
) -> UserSerializerResponse:
    if isinstance(account, ServiceAccountReplica):
        date_added = account.account_date_added
    else:
        date_added = account.date_added
    email = service_account_email(account)
    return {
        "id": public_user_id(account),
        "kind": "service_account",
        "name": account.name,
        "username": email,
        "email": email,
        "avatarUrl": "",
        "isActive": account.is_active,
        "isSuspended": False,
        "hasPasswordAuth": False,
        "isManaged": True,
        "dateJoined": date_added,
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
