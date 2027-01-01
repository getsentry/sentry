from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.authentication import SessionNoAuthTokenAuthentication
from sentry.api.base import Endpoint, control_silo_endpoint
from sentry.api.paginator import OffsetPaginator
from sentry.api.permissions import SentryIsAuthenticated
from sentry.api.serializers import serialize
from sentry.auth.principal import is_owned_by_acting_user, require_user
from sentry.models.apiapplication import ApiApplication, ApiApplicationStatus
from sentry.security.utils import capture_security_activity


@control_silo_endpoint
class ApiApplicationsEndpoint(Endpoint):
    publish_status = {
        "GET": ApiPublishStatus.PRIVATE,
        "POST": ApiPublishStatus.PRIVATE,
    }
    authentication_classes = (SessionNoAuthTokenAuthentication,)
    permission_classes = (SentryIsAuthenticated,)

    def get(self, request: Request) -> Response:
        queryset = ApiApplication.objects.filter(
            is_owned_by_acting_user(request.user, "owner_id"), status=ApiApplicationStatus.active
        )

        return self.paginate(
            request=request,
            queryset=queryset,
            order_by="name",
            paginator_cls=OffsetPaginator,
            on_results=lambda x: serialize(x, request.user),
        )

    def post(self, request: Request) -> Response:
        is_public = request.data.get("isPublic", False)
        user = require_user(request)

        if is_public:
            app = ApiApplication.objects.create(owner_id=user.id, client_secret=None)
        else:
            app = ApiApplication.objects.create(owner_id=user.id)

        capture_security_activity(
            account=user,
            type="oauth-application-created",
            actor=user,
            ip_address=request.META["REMOTE_ADDR"],
            context={"application": app},
        )

        return Response(serialize(app, request.user), status=201)
