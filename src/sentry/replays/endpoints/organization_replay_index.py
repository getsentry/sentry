from collections.abc import Callable
from typing import Annotated, TypedDict, cast

from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework.exceptions import ParseError
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import NoProjects, OrganizationPermission
from sentry.api.event_search import parse_search_query
from sentry.api.permissions import with_read_only_bundle
from sentry.api.utils import handle_query_errors
from sentry.apidocs.constants import RESPONSE_BAD_REQUEST, RESPONSE_FORBIDDEN
from sentry.apidocs.descriptions import ApiDescription
from sentry.apidocs.examples.replay_examples import ReplayExamples
from sentry.apidocs.parameters import GlobalParams
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.auth.principal import has_user
from sentry.exceptions import InvalidSearchQuery
from sentry.models.organization import Organization
from sentry.replays.endpoints.organization_replay_endpoint import OrganizationReplayEndpoint
from sentry.replays.post_process import ReplayDetailsResponse, process_raw_response
from sentry.replays.query import query_replays_collection_paginated, replay_url_parser_config
from sentry.replays.usecases.query import PREFERRED_SOURCE, QueryResponse
from sentry.replays.validators import ReplayValidator
from sentry.types.actor import Actor
from sentry.utils.cursors import Cursor, CursorResult


class _ListReplaysResponse(TypedDict):
    data: Annotated[list[ReplayDetailsResponse], ApiDescription("Replays that match the query")]


@cell_silo_endpoint
@extend_schema(tags=["Replays"])
class OrganizationReplayIndexEndpoint(OrganizationReplayEndpoint):
    publish_status = {
        "GET": ApiPublishStatus.PUBLIC,
    }
    permission_classes = (with_read_only_bundle(OrganizationPermission),)

    @extend_schema(
        operation_id="listOrganizationReplays",
        summary="List an Organization's Replays",
        parameters=[GlobalParams.ORG_ID_OR_SLUG, ReplayValidator],
        responses={
            200: inline_sentry_response_serializer("ListReplays", _ListReplaysResponse),
            400: RESPONSE_BAD_REQUEST,
            403: RESPONSE_FORBIDDEN,
        },
        examples=ReplayExamples.GET_REPLAYS,
    )
    def get(self, request: Request, organization: Organization) -> Response[_ListReplaysResponse]:
        """
        Return a list of replays belonging to an organization.
        """
        self.check_replay_access(request, organization)

        try:
            filter_params = self.get_filter_params(request, organization)
        except NoProjects:
            return Response({"data": []}, status=200)

        # Replays can't occur in the future, and far-future ends overflow when the query pads them.
        filter_params["end"] = min(filter_params["end"], timezone.now())

        query_params = self.get_query_params_with_project_slug_precedence(request)

        result = ReplayValidator(data=query_params)
        if not result.is_valid():
            raise ParseError(result.errors)

        for key, value in result.validated_data.items():
            if key not in filter_params:
                filter_params[key] = value  # type: ignore[literal-required]

        # We allow the requester to make their own decision about where to source the data.
        # Because this is a stateless, isolated interaction its okay for the user to decide where
        # to source the data. At worst they receive an exception and stop manually specifying the
        # header. This allows us to quickly test and compare multiple data sources without
        # interacting with a feature flagging system.
        preferred_source = request.headers.get("X-Preferred-Data-Source")
        preferred_source = cast(PREFERRED_SOURCE, preferred_source)

        headers = {}

        def data_fn(offset: int, limit: int) -> QueryResponse:
            try:
                search_filters = parse_search_query(
                    request.query_params.get("query", ""), config=replay_url_parser_config
                )
            except InvalidSearchQuery as e:
                raise ParseError(str(e))

            # Sort is optionally specified.
            sort = (
                filter_params.get("orderBy")
                or filter_params.get("sortBy")
                or filter_params.get("sort")
            )
            if not isinstance(sort, str):
                sort = None

            actor = Actor.from_object(request.user) if has_user(request.user) else None
            response = query_replays_collection_paginated(
                project_ids=filter_params["project_id"],
                start=filter_params["start"],
                end=filter_params["end"],
                environment=filter_params.get("environment") or [],
                sort=sort,
                fields=request.query_params.getlist("field"),
                limit=limit,
                offset=offset,
                search_filters=search_filters,
                preferred_source=preferred_source,
                organization=organization,
                actor=actor,
            )

            # We set the data-source header so we can figure out which query is giving
            # incorrect or slow results.
            headers["X-Data-Source"] = response.source

            return response

        with handle_query_errors():
            response = self.paginate(
                request=request,
                paginator=ReplayPaginator(data_fn=data_fn),
                on_results=lambda results: {
                    "data": process_raw_response(
                        results,
                        fields=request.query_params.getlist("field"),
                    )
                },
            )

        for header, value in headers.items():
            response[header] = value

        return response


class ReplayPaginator:
    """Defers all pagination decision making to the implementation."""

    def __init__(self, data_fn: Callable[[int, int], QueryResponse]) -> None:
        self.data_fn = data_fn

    def get_result(self, limit: int, cursor: Cursor | None = None) -> CursorResult[object]:
        assert limit > 0
        offset = int(cursor.offset) if cursor is not None else 0
        response = self.data_fn(offset, limit + 1)

        return CursorResult(
            response.response,
            prev=Cursor(0, max(0, offset - limit), True, offset > 0),
            next=Cursor(0, max(0, offset + limit), False, response.has_more),
        )
