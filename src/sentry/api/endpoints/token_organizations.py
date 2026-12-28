from collections.abc import Mapping

from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.authentication import SessionNoAuthTokenAuthentication
from sentry.api.base import Endpoint, control_silo_endpoint
from sentry.api.exceptions import ResourceDoesNotExist
from sentry.api.helpers.token_organization_selection import (
    OrganizationOption,
    are_token_organizations_enabled,
    get_token_organization_options,
)
from sentry.api.permissions import DisallowAgentToken, SentryIsAuthenticated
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


@control_silo_endpoint
class TokenOrganizationsEndpoint(Endpoint):
    owner = ApiOwner.SECURITY
    publish_status = {"GET": ApiPublishStatus.PRIVATE}
    authentication_classes = (SessionNoAuthTokenAuthentication,)
    permission_classes = (SentryIsAuthenticated, DisallowAgentToken)

    @method_decorator(never_cache)
    def get(self, request: Request) -> Response:
        """List the organizations the user can give a token access to."""
        if not are_token_organizations_enabled():
            raise ResourceDoesNotExist
        return Response(
            {
                "organizations": serialize(
                    get_token_organization_options(request),
                    request.user,
                    OrganizationOptionSerializer(),
                )
            }
        )
