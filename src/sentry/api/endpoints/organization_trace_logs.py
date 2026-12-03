from typing import Annotated, NotRequired, TypedDict

from django.http import HttpResponse
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.exceptions import ParseError
from rest_framework.request import Request
from rest_framework.response import Response
from sentry_sdk import traces

from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases import NoProjects, OrganizationEventsEndpointBase
from sentry.api.bases.organization import OrganizationPermission
from sentry.api.paginator import GenericOffsetPaginator
from sentry.api.permissions import with_read_only_bundle
from sentry.api.utils import handle_query_errors, update_snuba_params_with_timestamp
from sentry.apidocs.constants import (
    RESPONSE_BAD_REQUEST,
    RESPONSE_FORBIDDEN,
    RESPONSE_NOT_FOUND,
    RESPONSE_UNAUTHORIZED,
)
from sentry.apidocs.descriptions import ApiDescription
from sentry.apidocs.examples.trace_item_attribute_examples import TraceItemAttributeExamples
from sentry.apidocs.formats import IsoDateTime
from sentry.apidocs.parameters import CursorQueryParam, GlobalParams
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.organizations.services.organization import RpcOrganization
from sentry.search.eap import constants
from sentry.search.eap.types import Confidence, SearchResolverConfig
from sentry.search.events.types import EventsResponse, SnubaParams
from sentry.snuba.ourlogs import OurLogs
from sentry.snuba.referrer import Referrer
from sentry.utils.validators import INVALID_ID_DETAILS, is_event_id


class TraceLogsMeta(TypedDict):
    fields: Annotated[
        dict[str, str], ApiDescription("Type of each returned field, keyed by field name")
    ]
    full_scan: NotRequired[
        Annotated[
            bool,
            ApiDescription(
                "Whether the query scanned the full data set rather than a downsampled sample"
            ),
        ]
    ]
    bytes_scanned: NotRequired[
        Annotated[
            int | None,
            ApiDescription("Number of bytes the query scanned, or null if it wasn't reported"),
        ]
    ]
    routingHint: NotRequired[
        Annotated[
            str,
            ApiDescription(
                "Opaque routing hint of the query. Pass it unchanged as routing_hint when "
                "fetching the details of a log"
            ),
        ]
    ]


# Functional syntax because `project.id` isn't a valid identifier.
TraceLog = TypedDict(
    "TraceLog",
    {
        "id": Annotated[str, ApiDescription("The ID of the log")],
        "project.id": Annotated[int, ApiDescription("The ID of the project the log belongs to")],
        "trace": Annotated[str, ApiDescription("The ID of the trace the log belongs to")],
        "severity_number": Annotated[
            int,
            ApiDescription(
                "The OpenTelemetry severity number of the log, from 1 to 24, or 0 if unset"
            ),
        ],
        "severity": Annotated[
            str, ApiDescription("The severity text of the log, such as `info` or `error`")
        ],
        "timestamp": Annotated[IsoDateTime, ApiDescription("When the log was recorded")],
        "timestamp_precise": Annotated[
            int, ApiDescription("When the log was recorded, in nanoseconds since the Unix epoch")
        ],
        "message": Annotated[str, ApiDescription("The body of the log")],
    },
)


# Only used for api docs
class TraceLogsResponse(TypedDict):
    data: Annotated[list[TraceLog], ApiDescription("The logs, sorted by the `sort` parameter")]
    meta: Annotated[TraceLogsMeta, ApiDescription("Metadata about the query and its fields")]
    confidence: Annotated[
        list[dict[str, Confidence]],
        ApiDescription(
            "Sampling confidence of each row in `data`, keyed by field. Logs are not "
            "aggregated, so each entry is an empty object"
        ),
    ]


# The only columns trace logs can be sorted by; each may be prefixed with `-`.
SORTABLE_COLUMNS = [
    "id",
    "project.id",
    constants.TRACE_ALIAS,
    "severity_number",
    "severity",
    constants.TIMESTAMP_ALIAS,
    constants.TIMESTAMP_PRECISE_ALIAS,
    "message",
]


@extend_schema(tags=["Explore"])
@cell_silo_endpoint
class OrganizationTraceLogsEndpoint(OrganizationEventsEndpointBase):
    """Replaces a call to events that isn't possible for team plans because of projects restrictions"""

    publish_status = {
        "GET": ApiPublishStatus.PUBLIC,
    }
    permission_classes = (with_read_only_bundle(OrganizationPermission),)

    def get_projects(
        self,
        request: Request,
        organization: Organization | RpcOrganization,
        force_global_perms: bool = False,
        include_all_accessible: bool = False,
        project_ids: set[int] | None = None,
        project_slugs: set[str] | None = None,
    ) -> list[Project]:
        """The trace endpoint always wants to get all projects regardless of what's passed into the API

        This is because a trace can span any number of projects in an organization. But we still want to
        use the get_projects function to check for any permissions. So we'll just pass project_ids=-1 everytime
        which is what would be sent if we wanted all projects"""
        return super().get_projects(
            request,
            organization,
            project_ids={-1},
            project_slugs=None,
            include_all_accessible=True,
        )

    @traces.trace
    def query_logs_data(
        self,
        snuba_params: SnubaParams,
        trace_ids: list[str],
        replay_id: str | None,
        orderby: list[str],
        additional_query: str | None,
        offset: int,
        limit: int,
    ) -> EventsResponse:
        """Queries log data for a given trace"""

        required_keys = list(SORTABLE_COLUMNS)
        # Validate that orderby values are also in required_keys
        for column in orderby:
            stripped_orderby = column.lstrip("-")
            if stripped_orderby not in required_keys:
                raise ParseError(
                    f"{stripped_orderby} must be one of {','.join(sorted(required_keys))}"
                )

        base_query_parts = []

        # Create the query based on trace id and/or replay id
        if trace_ids:
            trace_query = (
                f"{constants.TRACE_ALIAS}:{trace_ids[0]}"
                if len(trace_ids) == 1
                else f"{constants.TRACE_ALIAS}:[{','.join(trace_ids)}]"
            )
            base_query_parts.append(trace_query)

        if replay_id:
            replay_query = f"replay_id:{replay_id}"
            base_query_parts.append(replay_query)

        if len(base_query_parts) > 1:
            base_query = f"({' OR '.join(base_query_parts)})"
        else:
            base_query = base_query_parts[0]

        if additional_query is not None:
            query = f"{base_query} and {additional_query}"
        else:
            query = base_query

        results = OurLogs.run_table_query(
            params=snuba_params,
            query_string=query,
            selected_columns=required_keys,
            orderby=orderby,
            offset=offset,
            limit=limit,
            referrer=Referrer.API_TRACE_VIEW_LOGS.value,
            config=SearchResolverConfig(use_aggregate_conditions=False),
            # Since we're getting all logs for a given trace we always want highest accuracy
            sampling_mode=constants.SAMPLING_MODE_HIGHEST_ACCURACY,
        )
        return results

    @extend_schema(
        operation_id="listOrganizationTraceLogs",
        summary="List Logs for Traces or a Replay",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.STATS_PERIOD,
            GlobalParams.START,
            GlobalParams.END,
            OpenApiParameter(
                name="traceId",
                location="query",
                required=False,
                type=str,
                many=True,
                description=(
                    "The 32-character ID of a trace to list logs for. Can be repeated. "
                    "At least one `traceId` or a `replayId` is required."
                ),
            ),
            OpenApiParameter(
                name="replayId",
                location="query",
                required=False,
                type=str,
                description=(
                    "The 32-character ID of a replay to list logs for. Logs matching either "
                    "a `traceId` or the `replayId` are returned."
                ),
            ),
            OpenApiParameter(
                name="query",
                location="query",
                required=False,
                type=str,
                description=(
                    "Additional [search query](https://docs.sentry.io/concepts/search/) "
                    "to filter the logs."
                ),
            ),
            OpenApiParameter(
                name="sort",
                location="query",
                required=False,
                type=str,
                many=True,
                description=(
                    "Columns to sort by, prefixed with `-` for descending. Must be one of "
                    f"{', '.join(f'`{column}`' for column in SORTABLE_COLUMNS)}. "
                    "Defaults to `-timestamp` then `-timestamp_precise`."
                ),
            ),
            OpenApiParameter(
                name="timestamp",
                location="query",
                required=False,
                type=str,
                description=(
                    "An ISO 8601 timestamp of an event in the trace. When passed, the query "
                    "is narrowed to a window around this time, which is faster than "
                    "searching the full time range."
                ),
            ),
            OpenApiParameter(
                name="per_page",
                location="query",
                required=False,
                type=int,
                description="The number of logs to return per page, up to 9999.",
            ),
            CursorQueryParam,
        ],
        responses={
            200: inline_sentry_response_serializer("TraceLogsResponse", TraceLogsResponse),
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=TraceItemAttributeExamples.LIST_TRACE_LOGS,
    )
    def get(self, request: Request, organization: Organization) -> HttpResponse:
        """
        List the logs belonging to one or more traces, or to a replay, across all projects
        in the organization the caller can access. A trace can span many projects, so the
        `project` filter is ignored.
        """
        try:
            snuba_params = self.get_snuba_params(request, organization)
        except NoProjects:
            return Response(status=404)

        trace_ids = request.GET.getlist("traceId", [])
        replay_id = request.GET.get("replayId")

        for trace_id in trace_ids:
            if not is_event_id(trace_id):
                raise ParseError(INVALID_ID_DETAILS.format(trace_id))

        if replay_id and not is_event_id(replay_id):
            raise ParseError(INVALID_ID_DETAILS.format(replay_id))

        if len(trace_ids) == 0 and not replay_id:
            raise ParseError("Need to pass at least one traceId or replayId")

        orderby = request.GET.getlist("sort", ["-timestamp", "-timestamp_precise"])
        additional_query = request.GET.get("query")

        with handle_query_errors():
            update_snuba_params_with_timestamp(request, snuba_params)

        def data_fn(offset: int, limit: int) -> EventsResponse:
            with handle_query_errors():
                return self.query_logs_data(
                    snuba_params, trace_ids, replay_id, orderby, additional_query, offset, limit
                )

        response = self.paginate(
            request=request,
            paginator=GenericOffsetPaginator(data_fn=data_fn),
            max_per_page=9999,
        )
        meta = response.data["meta"]
        routing_hint = meta.pop("routing_hint", None)
        if routing_hint:
            meta["routingHint"] = routing_hint
        return response
