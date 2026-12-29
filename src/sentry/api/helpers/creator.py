from __future__ import annotations

from collections.abc import Sequence
from typing import Any, TypedDict, TypeVar

from django.contrib.auth.models import AnonymousUser
from django.db.models import Model
from rest_framework.request import Request

from sentry.auth.principal import acting_user_id
from sentry.models.orgauthtoken import get_org_auth_token_id_from_auth, is_org_auth_token_auth
from sentry.service_accounts.auth import is_service_account_auth
from sentry.users.models.user import User
from sentry.users.services.user.model import RpcUser
from sentry.users.services.user.service import user_service

T = TypeVar("T", bound=Model)


class CreatorReference(TypedDict):
    created_by_id: int | None
    created_by_service_account_id: int | None
    created_by_org_auth_token_id: int | None


def get_creator_reference(request: Request) -> CreatorReference:
    """
    Creator columns for a resource created by this request. At most one is set.

    The credential in `request.auth` is checked before `request.user`, because
    service account and org auth token requests can also carry a user.
    """
    reference: CreatorReference = {
        "created_by_id": None,
        "created_by_service_account_id": None,
        "created_by_org_auth_token_id": None,
    }
    # Some callers (e.g. validators built in tests) pass a plain Django request without `.auth`.
    auth = getattr(request, "auth", None)
    if is_service_account_auth(auth):
        reference["created_by_service_account_id"] = auth.entity_id
    elif is_org_auth_token_auth(auth):
        reference["created_by_org_auth_token_id"] = get_org_auth_token_id_from_auth(auth)
    else:
        reference["created_by_id"] = acting_user_id(request.user)
    return reference


def serialize_creators(
    items: Sequence[T],
    as_user: User | RpcUser | AnonymousUser | None = None,
    user_field: str = "created_by_id",
) -> dict[T, Any]:
    """
    Each item's creator for a serializer's `createdBy`: the user, or the service account in
    the user shape, or None. Reads the creator columns `get_creator_reference` fills;
    `user_field` names the user column of a model that calls it something else. Call it from
    the cell.
    """
    # Model modules import this file, and identity pulls in the API serializers.
    from sentry.service_accounts.identity import serialize_service_account_creators

    user_ids = [getattr(item, user_field) for item in items if getattr(item, user_field)]
    users = {
        user["id"]: user
        for user in (
            user_service.serialize_many(filter={"user_ids": user_ids}, as_user=as_user)
            if user_ids
            else []
        )
        if user is not None
    }
    accounts = serialize_service_account_creators(
        getattr(item, "created_by_service_account_id") for item in items
    )
    return {
        item: users.get(str(getattr(item, user_field)))
        or accounts.get(getattr(item, "created_by_service_account_id"))
        for item in items
    }
