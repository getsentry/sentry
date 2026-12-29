from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.authentication import SessionNoAuthTokenAuthentication
from sentry.api.base import control_silo_endpoint
from sentry.api.endpoints.api_application_details import ApiApplicationEndpoint
from sentry.api.permissions import SentryIsAuthenticated
from sentry.api.serializers import serialize
from sentry.models.apiapplication import ApiApplication, generate_token


@control_silo_endpoint
class ApiApplicationRotateSecretEndpoint(ApiApplicationEndpoint):
    publish_status = {
        "POST": ApiPublishStatus.PRIVATE,
    }
    owner = ApiOwner.FOUNDATIONS
    authentication_classes = (SessionNoAuthTokenAuthentication,)
    permission_classes = (SentryIsAuthenticated,)

    def post(self, request: Request, application: ApiApplication) -> Response:
        if application.is_public:
            return Response(
                {"detail": "Cannot rotate secret for public clients"},
                status=400,
            )
        new_token = generate_token()
        application.update(client_secret=new_token)
        return Response(serialize({"clientSecret": new_token}))
