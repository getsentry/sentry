import functools
import logging
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

import sentry_sdk
from drf_spectacular.utils import extend_schema
from rest_framework.exceptions import PermissionDenied
from rest_framework.request import Request
from rest_framework.response import Response
from sentry_sdk import traces

from sentry import analytics, features, search
from sentry.analytics.events.issue_search_endpoint_queried import IssueSearchEndpointQueriedEvent
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import DEFAULT_DURATION_BUDGET, cell_silo_endpoint
from sentry.api.bases import OrganizationEventPermission
from sentry.api.bases.organization import OrganizationEndpoint
from sentry.api.exceptions import ConflictError
from sentry.api.helpers.group_index import (
    build_query_params_from_request,
    calculate_stats_period,
    get_by_short_ids,
    is_api_request,
    schedule_tasks_to_delete_groups,
    track_slo_response,
    update_groups_with_search_fn,
)
from sentry.api.helpers.group_index.types import MutateIssueResponse
from sentry.api.helpers.group_index.validators import ValidationError
from sentry.api.helpers.group_index.validators.group import GroupValidator
from sentry.api.serializers import serialize
from sentry.api.serializers.models.group_stream import (
    StreamGroupSerializerSnuba,
    StreamGroupSerializerSnubaResponse,
)
from sentry.api.utils import (
    get_date_range_from_stats_period,
    handle_query_errors,
    to_valid_int_id_list,
)
from sentry.apidocs.constants import (
    RESPONSE_BAD_REQUEST,
    RESPONSE_CONFLICT,
    RESPONSE_FORBIDDEN,
    RESPONSE_NO_CONTENT,
    RESPONSE_NOT_FOUND,
    RESPONSE_UNAUTHORIZED,
)
from sentry.apidocs.examples.issue_examples import IssueExamples
from sentry.apidocs.parameters import (
    CursorQueryParam,
    GlobalParams,
    IssueParams,
    OrganizationParams,
)
from sentry.apidocs.response_types import DetailResponse, ValidationErrorResponse
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.auth.principal import acting_user_id
from sentry.exceptions import InvalidParams
from sentry.models.environment import Environment
from sentry.models.group import Group
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.ratelimits.config import RateLimitConfig
from sentry.types.ratelimit import RateLimit, RateLimitCategory
from sentry.utils.cursors import CursorResult
from sentry.utils.validators import normalize_event_id

ERR_INVALID_STATS_PERIOD = "Invalid stats_period. Valid choices are '', '24h', '14d' and 'auto'"

logger = logging.getLogger(__name__)


def search_issues(
    request: Request,
    organization: Organization,
    projects: Sequence[Project],
    environments: Sequence[Environment],
    extra_query_kwargs: None | Mapping[str, Any] = None,
) -> tuple[CursorResult[Group], Mapping[str, Any]]:
    with traces.start_span(name="_search", attributes={"sentry.op": "_search"}):
        query_kwargs = build_query_params_from_request(
            request, organization, projects, environments
        )
        if extra_query_kwargs is not None:
            assert "environment" not in extra_query_kwargs
            query_kwargs.update(extra_query_kwargs)

        query_kwargs["environments"] = environments if environments else None

        query_kwargs["actor"] = request.user
        # Serve the v2 scorer behind the single "Recommended" sort; clients never
        # see the recommended_v2 sort key, so the flag can flip scoring per-org
        # without any client state changing. sort=recommended_v1 and
        # sort=recommended_v2 remain explicit escape hatches for comparing the
        # two scorers regardless of the flag.
        if query_kwargs["sort_by"] == "recommended" and features.has(
            "organizations:issue-stream-recommended-sort-experimental",
            organization,
            actor=request.user,
        ):
            query_kwargs["sort_by"] = "recommended_v2"
        elif query_kwargs["sort_by"] == "recommended_v1":
            query_kwargs["sort_by"] = "recommended"
        result = search.backend.query(**query_kwargs)
        return result, query_kwargs


def search_and_serialize_issues(
    request: Request,
    organization: Organization,
    projects: Sequence[Project],
    environments: Sequence[Environment],
    *,
    stats_period: str | None,
    stats_period_start: datetime | None,
    stats_period_end: datetime | None,
    start: datetime | None,
    end: datetime | None,
    expand: Sequence[str],
    collapse: Sequence[str],
    limit: int | None = None,
) -> tuple[list[StreamGroupSerializerSnubaResponse], CursorResult[Group], Mapping[str, Any]]:
    serializer = functools.partial(
        StreamGroupSerializerSnuba,
        environment_ids=[env.id for env in environments],
        stats_period=stats_period,
        stats_period_start=stats_period_start,
        stats_period_end=stats_period_end,
        expand=expand,
        collapse=collapse,
        project_ids=[p.id for p in projects],
        organization_id=organization.id,
    )

    extra_kwargs: dict[str, Any] = {"count_hits": True, "date_to": end, "date_from": start}
    if limit is not None:
        extra_kwargs["limit"] = limit

    cursor_result, query_kwargs = search_issues(
        request, organization, projects, environments, extra_kwargs
    )

    rows = serialize(
        list(cursor_result),
        request.user,
        serializer(
            start=start,
            end=end,
            search_filters=query_kwargs.get("search_filters"),
            organization_id=organization.id,
        ),
        request=request,
    )

    return rows, cursor_result, query_kwargs


@extend_schema(tags=["Events"])
@cell_silo_endpoint
class OrganizationGroupIndexEndpoint(OrganizationEndpoint):
    publish_status = {
        "DELETE": ApiPublishStatus.PUBLIC,
        "GET": ApiPublishStatus.PUBLIC,
        "PUT": ApiPublishStatus.PUBLIC,
    }
    idempotent_methods = frozenset()
    owner = ApiOwner.ISSUES
    max_acceptable_duration = {"GET": DEFAULT_DURATION_BUDGET, "PUT": 10.0, "DELETE": 10.0}
    permission_classes = (OrganizationEventPermission,)
    enforce_rate_limit = True

    rate_limits = RateLimitConfig(
        limit_overrides={
            "GET": {
                RateLimitCategory.IP: RateLimit(limit=10, window=1),
                RateLimitCategory.USER: RateLimit(limit=10, window=1),
                RateLimitCategory.ORGANIZATION: RateLimit(limit=20, window=1),
            }
        }
    )

    def _search(
        self,
        request: Request,
        organization: Organization,
        projects: Sequence[Project],
        environments: Sequence[Environment],
        extra_query_kwargs: None | Mapping[str, Any] = None,
    ) -> tuple[CursorResult[Group], Mapping[str, Any]]:
        try:
            start, end = get_date_range_from_stats_period(request.GET, optional=True)
        except InvalidParams as exc:
            raise ValidationError(str(exc)) from exc

        return search_issues(
            request,
            organization,
            projects,
            environments,
            {"date_from": start, "date_to": end, **(extra_query_kwargs or {})},
        )

    @extend_schema(
        operation_id="listOrganizationIssues",
        summary="List an Organization's Issues",
        description=(
            "Return a list of issues for an organization. "
            "All parameters are supplied as query string parameters. "
            "A default query of `is:unresolved` is applied. "
            "To return all results, use an empty query value (i.e. ``?query=`). "
        ),
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.ENVIRONMENT,
            OrganizationParams.PROJECT,
            GlobalParams.STATS_PERIOD,
            GlobalParams.STATS_PERIOD_START,
            GlobalParams.STATS_PERIOD_END,
            GlobalParams.START,
            GlobalParams.END,
            IssueParams.GROUP_STATS_PERIOD,
            IssueParams.SHORT_ID_LOOKUP,
            IssueParams.DEFAULT_QUERY,
            IssueParams.ORGANIZATION_VIEW_SORT,
            IssueParams.LIMIT,
            IssueParams.GROUP_INDEX_EXPAND,
            IssueParams.GROUP_INDEX_COLLAPSE,
            CursorQueryParam,
        ],
        responses={
            200: inline_sentry_response_serializer(
                "OrganizationGroupIndexGetResponse", list[StreamGroupSerializerSnubaResponse]
            ),
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=IssueExamples.ORGANIZATION_GROUP_INDEX_GET,
    )
    @track_slo_response("workflow")
    def get(
        self, request: Request, organization: Organization
    ) -> Response[list[StreamGroupSerializerSnubaResponse]] | Response[DetailResponse]:
        stats_period = request.GET.get("groupStatsPeriod")
        start, end = get_date_range_from_stats_period(request.GET)

        expand = request.GET.getlist("expand", [])
        collapse = request.GET.getlist("collapse", [])
        if stats_period not in (None, "", "24h", "14d", "auto"):
            return Response({"detail": ERR_INVALID_STATS_PERIOD}, status=400)
        stats_period, stats_period_start, stats_period_end = calculate_stats_period(
            stats_period, start, end
        )

        environments = self.get_environments(request, organization)

        projects = self.get_projects(request, organization)
        project_ids = [p.id for p in projects]

        if not projects:
            return Response([])

        serializer = functools.partial(
            StreamGroupSerializerSnuba,
            environment_ids=[env.id for env in environments],
            stats_period=stats_period,
            stats_period_start=stats_period_start,
            stats_period_end=stats_period_end,
            expand=expand,
            collapse=collapse,
            project_ids=project_ids,
            organization_id=organization.id,
        )

        # we ignore date range for both short id and event ids
        query = request.GET.get("query", "").strip()

        # record analytics for search query
        try:
            analytics.record(
                IssueSearchEndpointQueriedEvent(
                    user_id=acting_user_id(request.user),
                    organization_id=organization.id,
                    project_ids=",".join(map(str, project_ids)),
                    full_query_params=",".join(
                        f"{key}={value}" for key, value in request.GET.items()
                    ),
                    query=query,
                    is_api_token=is_api_request(request),
                )
            )
        except Exception as e:
            sentry_sdk.capture_exception(e)

        if query:
            # check to see if we've got an event ID
            event_id = normalize_event_id(query)
            if event_id:
                # For a direct hit lookup we want to use any passed project ids
                # (we've already checked permissions on these) plus any other
                # projects that the user is a member of. This gives us a better
                # chance of returning the correct result, even if the wrong
                # project is selected.
                direct_hit_projects = (
                    set(project_ids) | request.access.project_ids_with_team_membership
                )
                groups = list(
                    Group.objects.filter_by_event_id(
                        direct_hit_projects,
                        event_id,
                        tenant_ids={"organization_id": organization.id},
                    )
                )
                if len(groups) == 1:
                    serialized_groups: list[StreamGroupSerializerSnubaResponse] = serialize(
                        groups, request.user, serializer(), request=request
                    )
                    serialized_groups[0]["matchingEventId"] = event_id
                    response = Response(serialized_groups)
                    response["X-Sentry-Direct-Hit"] = "1"
                    return response

                if groups:
                    by_event: list[StreamGroupSerializerSnubaResponse] = serialize(
                        groups, request.user, serializer(), request=request
                    )
                    return Response(by_event)

            short_id_groups = get_by_short_ids(
                organization.id,
                request.GET.get("shortIdLookup") or "0",
                query,
                project_ids=None,
            )
            accessible = [
                g for g in short_id_groups if request.access.has_project_access(g.project)
            ]
            if accessible:
                by_short_id: list[StreamGroupSerializerSnubaResponse] = serialize(
                    accessible, request.user, serializer(), request=request
                )
                response = Response(by_short_id)
                if len(accessible) == 1:
                    response["X-Sentry-Direct-Hit"] = "1"
                return response

        # If group ids specified, just ignore any query components
        group_ids = set(to_valid_int_id_list("group", request.GET.getlist("group")))

        if group_ids:
            groups = list(Group.objects.filter(id__in=group_ids, project_id__in=project_ids))
            if any(g for g in groups if not request.access.has_project_access(g.project)):
                raise PermissionDenied
            by_group_id: list[StreamGroupSerializerSnubaResponse] = serialize(
                groups, request.user, serializer(), request=request
            )
            return Response(by_group_id)

        try:
            with handle_query_errors():
                context, cursor_result, _ = search_and_serialize_issues(
                    request,
                    organization,
                    projects,
                    environments,
                    stats_period=stats_period,
                    stats_period_start=stats_period_start,
                    stats_period_end=stats_period_end,
                    start=start,
                    end=end,
                    expand=expand,
                    collapse=collapse,
                )
        except ValidationError as exc:
            return Response({"detail": str(exc)}, status=400)

        # Sanity check: if we're on the first and last page with no more results,
        # the estimated hits from sampling may be too high due to Snuba/Postgres
        # data inconsistency. Cap hits to match the actual number of results.
        if (
            cursor_result.hits is not None
            and cursor_result.next.has_results is False
            and not request.GET.get("cursor")
        ):
            actual_count = len(context)
            if cursor_result.hits > actual_count:
                cursor_result.hits = actual_count

        response = Response(context)

        self.add_cursor_headers(request, response, cursor_result)

        # TODO(jess): add metrics that are similar to project endpoint here
        return response

    @extend_schema(
        operation_id="updateOrganizationIssues",
        summary="Bulk Mutate an Organization's Issues",
        description=(
            "Bulk mutate various attributes on a maxmimum of 1000 issues. \n"
            "- For non-status updates, the `id` query parameter is required. \n"
            "- For status updates, the `id` query parameter may be omitted to update issues that match the filtering. \n"
            "If any IDs are out of scope, the data won't be mutated but the endpoint will still produce a successful response. "
            "For example, if no issues were found matching the criteria, a HTTP 204 is returned."
        ),
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.ENVIRONMENT,
            OrganizationParams.PROJECT,
            IssueParams.MUTATE_ISSUE_ID_LIST,
            GlobalParams.STATS_PERIOD,
            GlobalParams.START,
            GlobalParams.END,
            IssueParams.DEFAULT_QUERY,
            IssueParams.ORGANIZATION_VIEW_SORT,
        ],
        request=GroupValidator,
        responses={
            200: inline_sentry_response_serializer(
                "OrganizationGroupIndexPutResponse", MutateIssueResponse
            ),
            204: RESPONSE_NO_CONTENT,
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
            409: RESPONSE_CONFLICT,
        },
        examples=IssueExamples.ORGANIZATION_GROUP_INDEX_PUT,
    )
    @track_slo_response("workflow")
    def put(
        self, request: Request, organization: Organization
    ) -> Response[MutateIssueResponse] | Response[None]:
        projects = self.get_projects(request, organization)
        if not projects:
            return Response(status=204)

        search_fn = functools.partial(
            self._search,
            request,
            organization,
            projects,
            self.get_environments(request, organization),
        )

        ids = to_valid_int_id_list("id", request.GET.getlist("id"))
        return update_groups_with_search_fn(request, ids, projects, organization.id, search_fn)

    @extend_schema(
        operation_id="deleteOrganizationIssues",
        summary="Bulk Remove an Organization's Issues",
        description=(
            "Permanently remove the given issues. "
            "If IDs are provided, queries and filtering will be ignored. "
            "If any IDs are out of scope, the data won't be mutated but the endpoint will still produce a successful response. "
            "For example, if no issues were found matching the criteria, a HTTP 204 is returned."
        ),
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.ENVIRONMENT,
            OrganizationParams.PROJECT,
            IssueParams.DELETE_ISSUE_ID_LIST,
            GlobalParams.STATS_PERIOD,
            GlobalParams.START,
            GlobalParams.END,
            IssueParams.DEFAULT_QUERY,
            IssueParams.ORGANIZATION_VIEW_SORT,
        ],
        responses={
            204: RESPONSE_NO_CONTENT,
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
            409: RESPONSE_CONFLICT,
        },
    )
    @track_slo_response("workflow")
    def delete(
        self, request: Request, organization: Organization
    ) -> Response[None] | Response[DetailResponse] | Response[ValidationErrorResponse]:
        projects = self.get_projects(request, organization)
        if not projects:
            return Response(status=204)

        search_fn = functools.partial(
            self._search,
            request,
            organization,
            projects,
            self.get_environments(request, organization),
        )

        try:
            return schedule_tasks_to_delete_groups(request, projects, organization.id, search_fn)
        except ConflictError:
            raise
        except Exception:
            logger.exception("Error scheduling tasks to delete groups")
            return Response({"detail": "Error deleting groups"}, status=500)
