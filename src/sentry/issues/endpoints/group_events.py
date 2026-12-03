from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework.exceptions import ParseError
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.exceptions import ResourceDoesNotExist
from sentry.api.helpers.deprecation import deprecated
from sentry.api.helpers.environments import get_environments
from sentry.api.helpers.events import get_direct_hit_response, run_group_events_query
from sentry.api.paginator import GenericOffsetPaginator
from sentry.api.permissions import with_read_only_bundle
from sentry.api.serializers import EventSerializer, SimpleEventSerializer, serialize
from sentry.api.serializers.models.event import (
    FULL_PAYLOAD_MAX_PER_PAGE,
    SimpleEventSerializerResponse,
)
from sentry.api.utils import get_date_range_from_params, handle_query_errors
from sentry.apidocs.constants import (
    RESPONSE_BAD_REQUEST,
    RESPONSE_FORBIDDEN,
    RESPONSE_NOT_FOUND,
    RESPONSE_UNAUTHORIZED,
)
from sentry.apidocs.examples.event_examples import EventExamples
from sentry.apidocs.parameters import (
    CursorQueryParam,
    EventParams,
    GlobalParams,
    IssueParams,
    VisibilityParams,
)
from sentry.apidocs.response_types import DetailResponse
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.constants import CELL_API_DEPRECATION_DATE
from sentry.exceptions import InvalidSearchQuery
from sentry.issues.endpoints.bases.group import GroupEndpoint, GroupPermission
from sentry.search.events.types import SnubaParams
from sentry.search.utils import InvalidQuery, parse_query
from sentry.services import eventstore
from sentry.services.eventstore.models import Event

if TYPE_CHECKING:
    from sentry.models.environment import Environment
    from sentry.models.group import Group


class NoResults(Exception):
    pass


class GroupEventsError(Exception):
    pass


@extend_schema(tags=["Events"])
@cell_silo_endpoint
class GroupEventsEndpoint(GroupEndpoint):
    publish_status = {
        "GET": ApiPublishStatus.PUBLIC,
    }
    owner = ApiOwner.ISSUES
    permission_classes = (with_read_only_bundle(GroupPermission),)
    max_acceptable_duration = 10.0

    def get_per_page(
        self, request: Request, default_per_page: int | None = None, max_per_page: int | None = None
    ) -> int:
        per_page = super().get_per_page(request, default_per_page, max_per_page)
        if request.GET.get("full") in ("1", "true"):
            return min(per_page, FULL_PAYLOAD_MAX_PER_PAGE)
        return per_page

    @extend_schema(
        operation_id="listOrganizationIssueEvents",
        summary="List an Issue's Events",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            IssueParams.ISSUES_OR_GROUPS,
            IssueParams.ISSUE_ID,
            GlobalParams.START,
            GlobalParams.END,
            GlobalParams.STATS_PERIOD,
            GlobalParams.STATS_PERIOD_START,
            GlobalParams.STATS_PERIOD_END,
            GlobalParams.ENVIRONMENT,
            EventParams.FULL_PAYLOAD,
            EventParams.SAMPLE,
            EventParams.QUERY,
            VisibilityParams.PER_PAGE,
            CursorQueryParam,
        ],
        responses={
            200: inline_sentry_response_serializer(
                "GroupEventsResponseDict", list[SimpleEventSerializerResponse]
            ),
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=EventExamples.GROUP_EVENTS_SIMPLE,
    )
    @deprecated(
        CELL_API_DEPRECATION_DATE,
        suggested_api="sentry-api-0-organization-group-group-events",
        url_names=["sentry-api-0-group-events"],
    )
    def get(
        self, request: Request, group: Group
    ) -> Response[list[SimpleEventSerializerResponse]] | Response[DetailResponse]:
        """
        Return a list of events bound to an issue.
        """

        try:
            environments = get_environments(request, group.project.organization)
            query = self._get_search_query(request, group, environments)
        except InvalidQuery as exc:
            return Response({"detail": str(exc)}, status=400)
        except (NoResults, ResourceDoesNotExist):
            return Response([])

        start, end = get_date_range_from_params(request.GET, optional=True)

        try:
            with handle_query_errors():
                return self._get_events_snuba(request, group, environments, query, start, end)
        except GroupEventsError as exc:
            raise ParseError(detail=str(exc))

    def _get_events_snuba(
        self,
        request: Request,
        group: Group,
        environments: Sequence[Environment],
        query: str | None,
        start: datetime | None,
        end: datetime | None,
    ) -> Response:
        default_end = timezone.now()
        default_start = default_end - timedelta(days=90)
        referrer = f"api.group-events.{group.issue_category.name.lower()}"

        direct_hit_snuba_params = SnubaParams(
            start=start if start else default_start,
            end=end if end else default_end,
            projects=[group.project],
            organization=group.project.organization,
        )
        direct_hit_resp = get_direct_hit_response(
            request, query, direct_hit_snuba_params, f"{referrer}.direct-hit", group
        )
        if direct_hit_resp:
            return direct_hit_resp

        snuba_params = SnubaParams(
            start=start if start else default_start,
            end=end if end else default_end,
            environments=environments,
            projects=[group.project],
            organization=group.project.organization,
        )

        full = request.GET.get("full") in ("1", "true")
        sample = request.GET.get("sample") in ("1", "true")

        if sample:
            orderby = "sample"
        else:
            orderby = None

        def data_fn(offset: int, limit: int) -> Any:
            try:
                data = run_group_events_query(
                    query=request.GET.get("query", ""),
                    snuba_params=snuba_params,
                    group=group,
                    limit=limit,
                    offset=offset,
                    orderby=orderby,
                    referrer=referrer,
                )
            except InvalidSearchQuery as e:
                raise ParseError(detail=str(e))
            results = [
                Event(
                    event_id=evt["id"],
                    project_id=evt["project.id"],
                    snuba_data={
                        "event_id": evt["id"],
                        "group_id": evt["issue.id"],
                        "project_id": evt["project.id"],
                        "timestamp": evt["timestamp"],
                    },
                )
                for evt in data
            ]
            if full:
                eventstore.backend.bind_nodes(results)

            return results

        serializer = EventSerializer() if full else SimpleEventSerializer()
        return self.paginate(
            request=request,
            on_results=lambda results: serialize(results, request.user, serializer),
            paginator=GenericOffsetPaginator(data_fn=data_fn),
        )

    def _get_search_query(
        self, request: Request, group: Group, environments: Sequence[Environment]
    ) -> str | None:
        raw_query = request.GET.get("query")

        if raw_query:
            query_kwargs = parse_query([group.project], raw_query, request.user, environments)
            query = query_kwargs.pop("query", None)
        else:
            query = None

        return query
