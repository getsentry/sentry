from __future__ import annotations

import datetime
import uuid
from collections.abc import Mapping, Sequence
from typing import Annotated, Any, TypedDict

from drf_spectacular.utils import extend_schema
from rest_framework.exceptions import ParseError
from rest_framework.response import Response
from snuba_sdk import (
    Column,
    Condition,
    Entity,
    Function,
    Granularity,
    Limit,
    Offset,
    Op,
    Or,
    OrderBy,
    Query,
    Request,
)
from snuba_sdk.orderby import Direction

from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.project import ProjectPermission
from sentry.api.event_search import ParenExpression, QueryToken, SearchFilter, parse_search_query
from sentry.api.paginator import GenericOffsetPaginator
from sentry.api.permissions import with_read_only_bundle
from sentry.api.utils import handle_query_errors
from sentry.apidocs.constants import RESPONSE_BAD_REQUEST, RESPONSE_FORBIDDEN, RESPONSE_NOT_FOUND
from sentry.apidocs.descriptions import ApiDescription
from sentry.apidocs.examples.replay_examples import ReplayExamples
from sentry.apidocs.parameters import CursorQueryParam, GlobalParams, ReplayParams, VisibilityParams
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.exceptions import InvalidSearchQuery
from sentry.models.project import Project
from sentry.replays.endpoints.project_replay_endpoint import ProjectReplayEndpoint
from sentry.replays.lib.new_query.errors import CouldNotParseValue, OperatorNotSupported
from sentry.replays.lib.new_query.fields import FieldProtocol
from sentry.replays.lib.query import attempt_compressed_condition
from sentry.replays.usecases.query import search_filter_to_condition, validate_boolean_operators
from sentry.replays.usecases.query.configs.scalar import click_search_config
from sentry.utils.snuba import raw_snql_query

REFERRER = "replays.query.query_replay_clicks_dataset"


class ReplayClickResponseData(TypedDict):
    node_id: Annotated[int, ApiDescription("RRWeb DOM node ID of the clicked element")]
    timestamp: Annotated[datetime.datetime, ApiDescription("When the element was clicked")]


class ReplayClickResponse(TypedDict):
    data: Annotated[
        list[ReplayClickResponseData], ApiDescription("Clicks that match the query, in time order")
    ]


@cell_silo_endpoint
@extend_schema(tags=["Replays"])
class ProjectReplayClicksIndexEndpoint(ProjectReplayEndpoint):
    publish_status = {
        "GET": ApiPublishStatus.PUBLIC,
    }
    permission_classes = (with_read_only_bundle(ProjectPermission),)

    @extend_schema(
        operation_id="listProjectReplayClicks",
        summary="List Clicked Nodes",
        parameters=[
            CursorQueryParam,
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.PROJECT_ID_OR_SLUG,
            GlobalParams.ENVIRONMENT,
            ReplayParams.REPLAY_ID,
            VisibilityParams.PER_PAGE,
            VisibilityParams.QUERY,
        ],
        responses={
            200: inline_sentry_response_serializer("ListReplayClicks", ReplayClickResponse),
            400: RESPONSE_BAD_REQUEST,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=ReplayExamples.GET_REPLAY_CLICKS,
    )
    def get(
        self, request: Request, project: Project, replay_id: str
    ) -> Response[ReplayClickResponse]:
        """Retrieve a collection of RRWeb DOM node-ids and the timestamp they were clicked."""
        self.check_replay_access(request, project)

        filter_params = self.get_filter_params(request, project)

        replay_id = str(uuid.UUID(replay_id))

        def data_fn(offset: int, limit: int) -> Mapping[str, Any]:
            try:
                search_filters = parse_search_query(request.query_params.get("query", ""))
            except InvalidSearchQuery as e:
                raise ParseError(str(e))

            return query_replay_clicks(
                project_id=filter_params["project_id"][0],
                replay_id=replay_id,
                start=filter_params["start"],
                end=filter_params["end"],
                limit=limit,
                offset=offset,
                search_filters=search_filters,
                organization_id=project.organization.id,
            )

        with handle_query_errors():
            return self.paginate(
                request=request,
                paginator=GenericOffsetPaginator(data_fn=data_fn),
                on_results=lambda results: {"data": results["data"]},
            )


def query_replay_clicks(
    project_id: int,
    replay_id: str,
    start: datetime.datetime,
    end: datetime.datetime,
    limit: int,
    offset: int,
    search_filters: Sequence[QueryToken],
    organization_id: int,
) -> Mapping[str, Any]:
    """Query replay clicks.

    This query is atypical in that it does not aggregate by replay_id and it is not exposed as a
    user facing endpoint.  This query enables the replays client to fetch click information for
    queries that were written for the replays index endpoint.  In other words, we need to translate
    a list of conditions meant for an aggregated query into a list of conditions against a
    non-aggregated query.  This means most of our ANDs become logical ORs and negation queries do
    not logically filter any results.

    Why do most ANDs become logical ORs?  Our query has been pre-validated to contain the result.
    We know this replay matches the query now we just need to find the component parts that
    created the match.  Because the filter (tag = "div" AND id = "button") works in an aggregated
    context every row in the aggregation contributes to the result.  So in our query of a
    pre-fetched result we know a single row could match both conditions or multiple rows could
    match either condition independently.  Either case constitutes a successful response.  In the
    case of selector matches those "AND" conditions will apply because they require a single row
    matches all the conditions to produce the aggregated result set.

    Why do negation queries have no impact?  Because if the aggregated result does not contain a
    condition (e.g. tag = "button") then no row in the subset of the aggregation can logically
    contain it.  We could remove these conditions but it is irrelevant to the output.  They are
    logically disabled by the nature of the context they operate in.

    If these conditions only apply to aggregated results why do we not aggregate here and simplify
    our implementation?  Because aggregation precludes the ability to paginate.  There is no other
    reason.
    """
    conditions = handle_search_filters(click_search_config, search_filters)
    if len(conditions) > 1:
        conditions = [Or(conditions)]

    snuba_request = Request(
        dataset="replays",
        app_id="replay-backend-web",
        query=Query(
            match=Entity("replays"),
            select=[
                Function("identity", parameters=[Column("click_node_id")], alias="node_id"),
                Column("timestamp"),
            ],
            where=[
                Condition(Column("project_id"), Op.EQ, project_id),
                Condition(Column("timestamp"), Op.GTE, start),
                Condition(Column("timestamp"), Op.LT, end),
                Condition(Column("replay_id"), Op.EQ, replay_id),
                Condition(Column("click_tag"), Op.NEQ, ""),
                *conditions,
            ],
            orderby=[OrderBy(Column("timestamp"), Direction.ASC)],
            limit=Limit(limit),
            offset=Offset(offset),
            granularity=Granularity(3600),
        ),
        tenant_ids={"organization_id": organization_id, "referrer": "replay-backend-web"},
    )
    return raw_snql_query(snuba_request, REFERRER)


# TODO: Can this be abstracted in someway so the override does not need to redefine the whole
# function?
#
# Identitical to the original handle_search_filters function except `And` operations are
# transformed into `Or` operations.
def handle_search_filters(
    search_config: dict[str, FieldProtocol],
    search_filters: Sequence[QueryToken],
) -> list[Condition]:
    """Convert search filters to snuba conditions."""
    validate_boolean_operators(search_filters)

    result: list[Condition] = []
    look_back = None
    for search_filter in search_filters:
        # SearchFilters are transformed into Conditions and appended to the result set.  If they
        # are top level filters they are implicitly AND'ed in the WHERE/HAVING clause.  Otherwise
        # explicit operators are used.
        if isinstance(search_filter, SearchFilter):
            try:
                condition = search_filter_to_condition(search_config, search_filter)
                if condition is None:
                    raise ParseError(f"Unsupported search field: {search_filter.key.name}")
            except OperatorNotSupported:
                raise ParseError(f"Invalid operator specified for `{search_filter.key.name}`")
            except CouldNotParseValue:
                raise ParseError(f"Could not parse value for `{search_filter.key.name}`")

            if look_back == "AND":
                look_back = None
                attempt_compressed_condition(result, condition, Or)
            elif look_back == "OR":
                look_back = None
                attempt_compressed_condition(result, condition, Or)
            else:
                result.append(condition)
        # ParenExpressions are recursively computed.  If more than one condition is returned then
        # those conditions are AND'ed.
        elif isinstance(search_filter, ParenExpression):
            conditions = handle_search_filters(search_config, search_filter.children)
            if len(conditions) < 2:
                result.extend(conditions)
            else:
                result.append(Or(conditions))
        # String types are limited to AND and OR... I think?  In the case where its not a valid
        # look-back it is implicitly ignored.
        elif isinstance(search_filter, str):
            look_back = search_filter

    return result
