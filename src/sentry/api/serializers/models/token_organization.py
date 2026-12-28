from collections.abc import Mapping
from typing import TypedDict

from sentry.api.helpers.oauth_organizations import ApplicationOrganizationOptions
from sentry.api.helpers.token_organization_selection import OrganizationOption
from sentry.api.serializers import Serializer, serialize
from sentry.api.serializers.models.organization import (
    ControlSiloOrganizationSerializer,
    ControlSiloOrganizationSerializerResponse,
)
from sentry.auth.principal import RequestPrincipal


class OrganizationOptionResponse(ControlSiloOrganizationSerializerResponse):
    # Where to complete SSO before choosing the organization, or null when nothing is left to do.
    ssoLoginUrl: str | None


class OrganizationOptionSerializer(Serializer[OrganizationOptionResponse]):
    def serialize(
        self,
        obj: OrganizationOption,
        attrs: Mapping[str, object],
        user: RequestPrincipal,
        **kwargs: object,
    ) -> OrganizationOptionResponse:
        organization: ControlSiloOrganizationSerializerResponse = serialize(
            obj.organization, user, ControlSiloOrganizationSerializer()
        )
        return {**organization, "ssoLoginUrl": obj.sso_login_url}


class ApplicationOrganizationsResponse(TypedDict):
    options: list[OrganizationOptionResponse]
    # What the user chose before, or null when they haven't chosen yet.
    selectedIds: list[str] | None


class ApplicationOrganizationsSerializer(Serializer[ApplicationOrganizationsResponse]):
    def serialize(
        self,
        obj: ApplicationOrganizationOptions,
        attrs: Mapping[str, object],
        user: RequestPrincipal,
        **kwargs: object,
    ) -> ApplicationOrganizationsResponse:
        return {
            "options": serialize(obj.options, user, OrganizationOptionSerializer()),
            "selectedIds": (
                None
                if obj.selected_ids is None
                else [str(organization_id) for organization_id in obj.selected_ids]
            ),
        }
