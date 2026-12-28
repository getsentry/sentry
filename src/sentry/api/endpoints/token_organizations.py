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
    are_token_organizations_enabled,
    get_token_organization_options,
)
from sentry.api.permissions import DisallowAgentToken, SentryIsAuthenticated
from sentry.api.serializers import serialize
from sentry.api.serializers.models.token_organization import OrganizationOptionSerializer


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
