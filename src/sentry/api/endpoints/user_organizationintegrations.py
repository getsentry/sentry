from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import control_silo_endpoint
from sentry.api.helpers.token_organizations import get_request_organization_ids
from sentry.api.paginator import OffsetPaginator
from sentry.api.serializers import serialize
from sentry.auth.principal import require_user
from sentry.constants import ObjectStatus
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.organizations.services.organization import organization_service
from sentry.users.api.bases.user import UserEndpoint
from sentry.users.models.user import User
from sentry.users.services.user.service import user_service


@control_silo_endpoint
class UserOrganizationIntegrationsEndpoint(UserEndpoint):
    owner = ApiOwner.INTEGRATION_PLATFORM
    publish_status = {
        "GET": ApiPublishStatus.PRIVATE,
    }

    def get(self, request: Request, user: User) -> Response:
        """
        Retrieve all of a users' organization integrations
        --------------------------------------------------

        :pparam string user ID: user ID, or 'me'
        :qparam string provider: optional provider(s) to filter by (may be specified multiple times)
        :auth: required
        """
        user_id = require_user(request).id
        organizations = user_service.get_organizations(user_id=user_id, only_visible=True)
        request_organization_ids = get_request_organization_ids(request)
        organization_ids = []
        for o in organizations:
            if request_organization_ids is not None and o.id not in request_organization_ids:
                continue
            org_context = organization_service.get_access_context(
                organization_id=o.id, user_id=user_id
            )
            if org_context and org_context.member and "org:read" in org_context.member.scopes:
                organization_ids.append(o.id)
        queryset = OrganizationIntegration.objects.filter(
            organization_id__in=organization_ids,
            status=ObjectStatus.ACTIVE,
            integration__status=ObjectStatus.ACTIVE,
        )
        providers = request.GET.getlist("provider")
        if providers:
            queryset = queryset.filter(integration__provider__in=[p.lower() for p in providers])

        return self.paginate(
            request=request,
            queryset=queryset,
            on_results=lambda x: [item for item in serialize(x, request.user) if item is not None],
            paginator_cls=OffsetPaginator,
        )
