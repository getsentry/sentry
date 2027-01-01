from django.db import router, transaction
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.authentication import SessionNoAuthTokenAuthentication
from sentry.api.base import Endpoint, control_silo_endpoint
from sentry.api.helpers.oauth_consent import revoke_authorization
from sentry.api.helpers.oauth_organizations import notify_organizations_added
from sentry.api.helpers.token_organization_selection import (
    TokenOrganizationIdsField,
    check_organization_selection,
    lock_added_memberships,
    save_authorization_organizations,
)
from sentry.api.paginator import OffsetPaginator
from sentry.api.permissions import DisallowImpersonatedTokenCreation, SentryIsAuthenticated
from sentry.api.serializers import serialize
from sentry.auth.principal import is_owned_by_acting_user
from sentry.hybridcloud.models.outbox import outbox_context
from sentry.models.apiapplication import ApiApplicationStatus
from sentry.models.apiauthorization import ApiAuthorization
from sentry.models.apitoken import ApiToken


class ApiAuthorizationUpdateSerializer(serializers.Serializer):
    authorization = serializers.IntegerField()
    organizationIds = TokenOrganizationIdsField()


@control_silo_endpoint
class ApiAuthorizationsEndpoint(Endpoint):
    publish_status = {
        "DELETE": ApiPublishStatus.PRIVATE,
        "GET": ApiPublishStatus.PRIVATE,
        "PUT": ApiPublishStatus.PRIVATE,
    }
    owner = ApiOwner.FOUNDATIONS
    authentication_classes = (SessionNoAuthTokenAuthentication,)
    permission_classes = (SentryIsAuthenticated, DisallowImpersonatedTokenCreation)

    def get(self, request: Request) -> Response:
        if not request.user.is_authenticated:
            return Response(status=400)

        queryset = ApiAuthorization.objects.filter(
            is_owned_by_acting_user(request.user), application__status=ApiApplicationStatus.active
        ).select_related("application")

        return self.paginate(
            request=request,
            queryset=queryset,
            order_by="application__name",
            paginator_cls=OffsetPaginator,
            on_results=lambda x: serialize(x, request.user),
        )

    @extend_schema(request=ApiAuthorizationUpdateSerializer)
    def put(self, request: Request) -> Response:
        """Change the organizations that the tokens of an application can access."""
        serializer = ApiAuthorizationUpdateSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=400)
        result = serializer.validated_data

        try:
            api_authorization = ApiAuthorization.objects.select_related("application").get(
                is_owned_by_acting_user(request.user),
                id=result["authorization"],
                application__isnull=False,
            )
        except ApiAuthorization.DoesNotExist:
            return Response(status=404)

        application = api_authorization.application
        assert application is not None
        if api_authorization.organization_id is not None:
            raise serializers.ValidationError(
                {"organizationIds": ["This application is limited to one organization."]}
            )

        selection = check_organization_selection(
            request,
            result["organizationIds"],
            api_authorization.organization_ids or (),
        )
        with outbox_context(
            transaction.atomic(using=router.db_for_write(ApiAuthorization)),
            flush=False,
            drain_soon=True,
        ):
            lock_added_memberships(api_authorization.user_id, selection)
            try:
                api_authorization = ApiAuthorization.objects.select_for_update().get(
                    id=api_authorization.id
                )
            except ApiAuthorization.DoesNotExist:
                return Response(status=404)
            save_authorization_organizations(api_authorization, selection)
        notify_organizations_added(request, application, selection)

        return Response(serialize(api_authorization, request.user))

    def delete(self, request: Request) -> Response:
        if not request.user.is_authenticated:
            return Response(status=400)

        authorization = request.data.get("authorization")
        if not authorization:
            return Response({"authorization": ""}, status=400)

        try:
            api_authorization = ApiAuthorization.objects.get(
                is_owned_by_acting_user(request.user), id=authorization
            )
        except ApiAuthorization.DoesNotExist:
            return Response(status=404)

        assert api_authorization.application_id is not None
        with outbox_context(transaction.atomic(using=router.db_for_write(ApiToken)), flush=False):
            revoke_authorization(
                api_authorization.user_id,
                api_authorization.application_id,
                scoping_organization_id=api_authorization.organization_id,
            )

        return Response(status=204)
