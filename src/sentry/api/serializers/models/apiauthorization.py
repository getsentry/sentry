from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import TypedDict, cast

from django.contrib.auth.models import AnonymousUser

from sentry.api.helpers.token_sso import (
    OrganizationSso,
    TokenSsoResponse,
    TokenSsoStatus,
    get_token_sso_status,
    serialize_token_sso,
)
from sentry.api.serializers import Serializer, register, serialize
from sentry.api.serializers.models.apiapplication import ApiApplicationSerializerResponse
from sentry.auth.principal import is_owned_by_acting_user
from sentry.models.apiauthorization import ApiAuthorization
from sentry.models.apitoken import ApiToken
from sentry.organizations.services.organization import organization_service
from sentry.users.models.user import User
from sentry.users.services.user.model import RpcUser


class ApiAuthorizationSerializerResponse(TypedDict):
    id: str
    scopes: list[str]
    application: ApiApplicationSerializerResponse | None
    dateCreated: datetime
    organization: object


class ApiAuthorizationWithSsoSerializerResponse(ApiAuthorizationSerializerResponse):
    ssoOrganizations: list[TokenSsoResponse]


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

        attrs: dict[ApiAuthorization, dict[str, object]] = {}
        for item in item_list:
            attrs[item] = {
                "application": (apps.get(item.application.client_id) if item.application else None)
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
        }
        return data


class ApiAuthorizationWithSsoSerializer(ApiAuthorizationSerializer):
    """
    Adds whether the application can access each organization its user belongs to that
    requires SSO, through any of the tokens it holds for the user.
    """

    def __init__(self, organizations: Sequence[OrganizationSso]) -> None:
        self.organizations = organizations

    def get_attrs(
        self,
        item_list: Sequence[ApiAuthorization],
        user: User | RpcUser | AnonymousUser,
        **kwargs: object,
    ) -> dict[ApiAuthorization, dict[str, object]]:
        attrs = super().get_attrs(item_list, user, **kwargs)
        tokens = defaultdict(list)
        if self.organizations:
            for token in ApiToken.objects.filter(
                is_owned_by_acting_user(user),
                application__in=[item.application_id for item in item_list],
            ):
                tokens[token.application_id, token.scoping_organization_id].append(token)

        for item in item_list:
            attrs[item]["sso_organizations"] = self._get_sso_organizations(
                item, tokens[item.application_id, item.organization_id]
            )
        return attrs

    def _get_sso_organizations(
        self, item: ApiAuthorization, tokens: Sequence[ApiToken]
    ) -> list[TokenSsoResponse]:
        if not tokens:
            return []

        most_access_first = list(TokenSsoStatus)
        organizations = []
        for sso in self.organizations:
            if item.organization_id in (None, sso.organization.id):
                statuses = [get_token_sso_status(token, sso) for token in tokens]
                organizations.append(
                    serialize_token_sso(sso, min(statuses, key=most_access_first.index))
                )
        return organizations

    def serialize(
        self,
        obj: ApiAuthorization,
        attrs: Mapping[str, object],
        user: User | RpcUser | AnonymousUser,
        **kwargs: object,
    ) -> ApiAuthorizationWithSsoSerializerResponse:
        return {
            **super().serialize(obj, attrs, user, **kwargs),
            "ssoOrganizations": cast(list[TokenSsoResponse], attrs["sso_organizations"]),
        }
