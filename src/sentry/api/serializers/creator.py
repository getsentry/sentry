from __future__ import annotations

from collections.abc import Sequence

from sentry.auth.principal import RequestPrincipal, acting_user
from sentry.db.models.creator_reference import CreatorReferenceModel
from sentry.service_accounts.identity import serialize_service_account_creators
from sentry.users.api.serializers.user import UserSerializerResponse
from sentry.users.services.user.service import user_service


def serialize_creators[T: CreatorReferenceModel](
    items: Sequence[T], *, as_user: RequestPrincipal | None = None
) -> dict[T, UserSerializerResponse | None]:
    """Resolve createdBy in the cell, keeping user and service account IDs separate.

    Fetch people in one control RPC and service accounts from local replicas. Rows
    without a creator or created by an organization token have no user identity.
    """
    user_ids = {item.created_by_id for item in items if item.created_by_id is not None}
    users: dict[str, UserSerializerResponse] = {}
    if user_ids:
        users = {
            user["id"]: user
            for user in user_service.serialize_many(
                filter={"user_ids": sorted(user_ids)},
                as_user=acting_user(as_user) if as_user is not None else None,
            )
        }
    accounts = serialize_service_account_creators(
        item.created_by_service_account_id for item in items
    )
    return {
        item: users.get(str(item.created_by_id))
        if item.created_by_id is not None
        else accounts.get(item.created_by_service_account_id)
        for item in items
    }
