from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import TypedDict, cast

from django.contrib.auth.models import AnonymousUser

from sentry.api.serializers import Serializer, register, serialize
from sentry.api.serializers.models.apiapplication import ApiApplicationSerializerResponse
from sentry.models.apiauthorization import ApiAuthorization
from sentry.models.apiauthorizationorganization import ApiAuthorizationOrganization
from sentry.organizations.services.organization import organization_service
from sentry.users.models.user import User
from sentry.users.services.user.model import RpcUser


class ApiAuthorizationSerializerResponse(TypedDict):
    id: str
    scopes: list[str]
    application: ApiApplicationSerializerResponse | None
    dateCreated: datetime
    organization: object
    # Null means every organization the user belongs to, or the only one in `organization`.
    organizationIds: list[str] | None


@register(ApiAuthorization)
class ApiAuthorizationSerializer(Serializer[ApiAuthorizationSerializerResponse]):
    def get_attrs(
        self,
        item_list: Sequence[ApiAuthorization],
        user: User | RpcUser | AnonymousUser,
        **kwargs: object,
    ) -> dict[ApiAuthorization, dict[str, object]]:
        apps = {
            d["id"]: d
            for d in serialize({i.application for i in item_list if i.application_id}, user)
        }

        organization_ids = defaultdict[int | None, list[str]](list)
        limited = [item.id for item in item_list if not item.all_organizations]
        # These are only in the control silo, so don't query them without a reason.
        if limited:
            for row in ApiAuthorizationOrganization.objects.filter(
                api_authorization__in=limited
            ).order_by("organization_id"):
                organization_ids[row.api_authorization_id].append(str(row.organization_id))

        attrs: dict[ApiAuthorization, dict[str, object]] = {}
        for item in item_list:
            attrs[item] = {
                "application": (apps.get(item.application.client_id) if item.application else None),
                "organization_ids": (
                    None
                    if item.all_organizations or item.organization_id is not None
                    else organization_ids[item.id]
                ),
            }
        return attrs

    def serialize(
        self,
        obj: ApiAuthorization,
        attrs: Mapping[str, object],
        user: User | RpcUser | AnonymousUser,
        **kwargs: object,
    ) -> ApiAuthorizationSerializerResponse:
        data: ApiAuthorizationSerializerResponse = {
            "id": str(obj.id),
            "scopes": obj.get_scopes(),
            "application": cast(ApiApplicationSerializerResponse | None, attrs["application"]),
            "dateCreated": obj.date_added,
            "organization": (
                organization_service.serialize_organization(id=obj.organization_id)
                if obj.organization_id
                else None
            ),
            "organizationIds": cast(list[str] | None, attrs["organization_ids"]),
        }
        return data
