from typing import cast

from django.db.models import F
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework.exceptions import ParseError
from rest_framework.request import Request
from rest_framework.response import Response

from sentry import features
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import READ_ONLY_METHODS, cell_silo_endpoint
from sentry.api.bases import NoProjects, OrganizationEndpoint
from sentry.api.exceptions import ResourceDoesNotExist
from sentry.api.serializers import serialize
from sentry.api.serializers.models.exploresavedquery import (
    ExploreSavedQueryModelSerializer,
    ExploreSavedQueryResponse,
)
from sentry.api.utils import to_valid_int_id
from sentry.apidocs.constants import (
    RESPONSE_BAD_REQUEST,
    RESPONSE_FORBIDDEN,
    RESPONSE_NO_CONTENT,
    RESPONSE_NOT_FOUND,
)
from sentry.apidocs.examples.explore_saved_query_examples import ExploreExamples
from sentry.apidocs.parameters import ExploreSavedQueryParams, GlobalParams
from sentry.apidocs.response_types import ValidationErrorResponse, as_validation_errors
from sentry.auth.principal import acting_user_id
from sentry.explore.endpoints.bases import ExploreSavedQueryPermission
from sentry.explore.endpoints.serializers import ExploreSavedQuerySerializer
from sentry.explore.models import ExploreSavedQuery, ExploreSavedQueryLastVisited
from sentry.models.organization import Organization


class ExploreSavedQueryBase(OrganizationEndpoint):
    owner = ApiOwner.EXPLORE
    permission_classes = (ExploreSavedQueryPermission,)

    def convert_args(
        self,
        request: Request,
        organization_id_or_slug: str,
        id: str,
        *args: object,
        **kwargs: object,
    ) -> tuple[tuple[object, ...], dict[str, object]]:
        args, kwargs = super().convert_args(request, organization_id_or_slug, *args, **kwargs)

        try:
            kwargs["query"] = ExploreSavedQuery.objects.get(
                id=to_valid_int_id("id", id, raise_404=True),
                organization=cast(Organization, kwargs["organization"]),
            )
        except ExploreSavedQuery.DoesNotExist:
            raise ResourceDoesNotExist

        return (args, kwargs)


@extend_schema(tags=["Discover"])
@cell_silo_endpoint
class ExploreSavedQueryDetailEndpoint(ExploreSavedQueryBase):
    publish_status = {
        "DELETE": ApiPublishStatus.EXPERIMENTAL,
        "GET": ApiPublishStatus.EXPERIMENTAL,
        "PUT": ApiPublishStatus.EXPERIMENTAL,
    }

    def has_feature(self, organization: Organization, request: Request) -> bool:
        return features.has(
            "organizations:visibility-explore-view", organization, actor=request.user
        )

    @extend_schema(
        operation_id="Retrieve an Organization's Explore Saved Query",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            ExploreSavedQueryParams.EXPLORE_SAVED_QUERY_ID,
        ],
        request=None,
        responses={
            200: ExploreSavedQueryModelSerializer,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=ExploreExamples.EXPLORE_SAVED_QUERY_GET_RESPONSE,
    )
    def get(
        self, request: Request, organization: Organization, query: ExploreSavedQuery
    ) -> Response[ExploreSavedQueryResponse]:
        """
        Retrieve a saved query.
        """
        if not self.has_feature(organization, request):
            return self.respond(status=404)

        self.check_object_permissions(request, query)

        return Response(
            serialize(query, request.user, serializer=ExploreSavedQueryModelSerializer()),
            status=200,
        )

    @extend_schema(
        operation_id="Edit an Organization's Explore Saved Query",
        parameters=[GlobalParams.ORG_ID_OR_SLUG, ExploreSavedQueryParams.EXPLORE_SAVED_QUERY_ID],
        request=ExploreSavedQuerySerializer,
        responses={
            200: ExploreSavedQueryModelSerializer,
            400: RESPONSE_BAD_REQUEST,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=ExploreExamples.EXPLORE_SAVED_QUERY_GET_RESPONSE,
    )
    def put(
        self, request: Request, organization: Organization, query: ExploreSavedQuery
    ) -> Response[ExploreSavedQueryResponse] | Response[ValidationErrorResponse]:
        """
        Modify a saved query.
        """
        if not self.has_feature(organization, request):
            return self.respond(status=404)

        self.check_object_permissions(request, query)

        if query.prebuilt_id is not None:
            raise ParseError(detail="Cannot modify prebuilt queries")

        try:
            params = self.get_filter_params(
                request, organization, project_ids=request.data.get("projects")
            )
        except NoProjects:
            raise ParseError(detail="No Projects found, join a Team")

        serializer = ExploreSavedQuerySerializer(
            data=request.data,
            context={"params": params, "organization": organization, "user": request.user},
        )
        if not serializer.is_valid():
            return Response(as_validation_errors(serializer), status=400)

        data = serializer.validated_data

        query.update(
            organization=organization,
            name=data["name"],
            query=data["query"],
            dataset=data["dataset"],
            changed_reason=None,
            query_priority=(
                data["query_priority"] if "query_priority" in data else query.query_priority
            ),
        )

        query.set_projects(data["project_ids"])

        return Response(serialize(query, serializer=ExploreSavedQueryModelSerializer()), status=200)

    @extend_schema(
        operation_id="Delete an Organization's Explore Saved Query",
        parameters=[GlobalParams.ORG_ID_OR_SLUG, ExploreSavedQueryParams.EXPLORE_SAVED_QUERY_ID],
        responses={
            204: RESPONSE_NO_CONTENT,
            400: RESPONSE_BAD_REQUEST,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
    )
    def delete(
        self, request: Request, organization: Organization, query: ExploreSavedQuery
    ) -> Response[None]:
        """
        Delete a saved query.
        """
        if not self.has_feature(organization, request):
            return self.respond(status=404)

        self.check_object_permissions(request, query)

        if query.prebuilt_id is not None:
            raise ParseError(detail="Cannot delete prebuilt queries")

        query.delete()

        return Response(status=204)


class ExploreSavedQueryVisitPermission(ExploreSavedQueryPermission):
    # Anyone who can read a saved query can record a visit to it. A visit only updates
    # metadata (visit count and last visited times), not the query itself. Only the UI
    # records visits, so the endpoint accepts saved_query:read alone; every role grants it.
    scope_map = {"POST": ["saved_query:read"]}


@extend_schema(tags=["Explore"])
@cell_silo_endpoint
class ExploreSavedQueryVisitEndpoint(ExploreSavedQueryBase):
    publish_status = {
        "POST": ApiPublishStatus.PRIVATE,
    }
    permission_classes = (ExploreSavedQueryVisitPermission,)
    read_only_methods = READ_ONLY_METHODS | {"POST"}

    def has_feature(self, organization: Organization, request: Request) -> bool:
        return features.has(
            "organizations:visibility-explore-view", organization, actor=request.user
        )

    @extend_schema(
        operation_id="Record a Visit to an Organization's Explore Saved Query",
        parameters=[GlobalParams.ORG_ID_OR_SLUG, ExploreSavedQueryParams.EXPLORE_SAVED_QUERY_ID],
        request=None,
        responses={
            204: RESPONSE_NO_CONTENT,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
    )
    def post(
        self, request: Request, organization: Organization, query: ExploreSavedQuery
    ) -> Response[None]:
        """
        Record that the requesting user visited a saved query. Increments the query's
        visit count and updates its last visited time.
        """
        if not self.has_feature(organization, request):
            return self.respond(status=404)

        self.check_object_permissions(request, query)

        query.visits = F("visits") + 1
        query.last_visited = timezone.now()
        query.save(update_fields=["visits", "last_visited"])

        user_id = acting_user_id(request.user)
        if user_id is not None:
            ExploreSavedQueryLastVisited.objects.update_or_create(
                organization=organization,
                user_id=user_id,
                explore_saved_query=query,
                defaults={"last_visited": timezone.now()},
            )

        return Response(status=204)
