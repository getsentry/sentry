from collections.abc import Iterator
from contextlib import contextmanager

from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.exceptions import ParseError
from rest_framework.request import Request
from rest_framework.response import Response
from sentry_sdk import traces

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases import NoProjects
from sentry.api.bases.organization import OrganizationAndStaffPermission, OrganizationEndpoint
from sentry.api.helpers.projects import ParsedProjectIdOrSlugParams
from sentry.api.utils import handle_query_errors
from sentry.apidocs.constants import RESPONSE_NOT_FOUND, RESPONSE_UNAUTHORIZED
from sentry.apidocs.examples.organization_examples import OrganizationExamples
from sentry.apidocs.parameters import GlobalParams
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.constants import ALL_ACCESS_PROJECTS, ALL_ACCESS_PROJECTS_SLUG
from sentry.exceptions import InvalidParams
from sentry.models.organization import Organization
from sentry.ratelimits.config import RateLimitConfig
from sentry.search.utils import InvalidQuery
from sentry.snuba.outcomes import (
    COLUMN_MAP,
    GROUPBY_MAP,
    QueryDefinition,
    StatsApiResponse,
    massage_outcomes_result,
    run_outcomes_query_timeseries,
    run_outcomes_query_totals,
    validate_categories_for_organization,
)
from sentry.snuba.sessions_v2 import InvalidField
from sentry.types.ratelimit import RateLimit, RateLimitCategory
from sentry.utils.outcomes import Outcome


class OrgStatsQueryParamsSerializer(serializers.Serializer):
    # TODO: refactor endpoint and use this to validate query parameters.
    # TODO: define fields for date parameters for use elsewhere
    # time params
    statsPeriod = serializers.CharField(
        help_text=(
            "This defines the range of the time series, relative to now. "
            "The range is given in a `<number><unit>` format. "
            "For example `1d` for a one day range. Possible units are `m` for minutes, `h` for hours, `d` for days and `w` for weeks. "
            "You must either provide a `statsPeriod`, or a `start` and `end`."
        ),
        required=False,
    )
    interval = serializers.CharField(
        help_text=(
            "This is the resolution of the time series, given in the same format as `statsPeriod`. "
            "The default resolution is `1h` and the minimum resolution is currently restricted to `1h` as well. "
            "Intervals larger than `1d` are not supported, and the interval has to cleanly divide one day."
        ),
        required=False,
    )
    start = serializers.DateTimeField(
        help_text="This defines the start of the time series range as an explicit datetime, either in UTC ISO8601 or epoch seconds. "
        "Use along with `end` instead of `statsPeriod`.",
        required=False,
    )
    end = serializers.DateTimeField(
        help_text=(
            "This defines the inclusive end of the time series range as an explicit datetime, either in UTC ISO8601 or epoch seconds. "
            "Use along with `start` instead of `statsPeriod`."
        ),
        required=False,
    )

    groupBy = serializers.MultipleChoiceField(
        choices=list(GROUPBY_MAP.keys()),
        required=True,
        help_text=(
            "can pass multiple groupBy parameters to group by multiple, e.g. `groupBy=project&groupBy=outcome` to group by multiple dimensions. "
            "Note that grouping by project can cause missing rows if the number of projects / interval is large. "
            "If you have a large number of projects, we recommend filtering and querying by them individually."
            "Also note that grouping by projects does not currently support timeseries interval responses and will instead be a sum of the project"
            "over the entire period specified."
        ),
    )

    field = serializers.ChoiceField(
        list(COLUMN_MAP.keys()),
        help_text=(
            "the `sum(quantity)` field is bytes for attachments, and all others the 'event' count for those types of events.\n\n"
            "`sum(times_seen)` sums the number of times an event has been seen. "
            "For 'normal' event types, this will be equal to `sum(quantity)` for now. "
            "For sessions, quantity will sum the total number of events seen in a session, while `times_seen` will be the unique number of sessions. "
            "and for attachments, `times_seen` will be the total number of attachments, while quantity will be the total sum of attachment bytes."
        ),
    )

    # filter parameters

    project = serializers.ListField(
        required=False,
        help_text="The ID of the projects to filter by.\n\nUse `-1` to include all accessible projects.",
    )

    category = serializers.ChoiceField(
        (
            "error",
            "transaction",
            "attachment",
            "replay",
            "profile",
            "profile_duration",
            "profile_duration_ui",
            "profile_chunk",
            "profile_chunk_ui",
            "monitor",
        ),
        required=False,
        help_text=(
            "Filter by data category. Each category represents a different type of data:\n\n"
            "- `error`: Error events (includes `default` and `security` categories)\n"
            "- `transaction`: Transaction events\n"
            "- `attachment`: File attachments (note: cannot be combined with other categories since quantity represents bytes)\n"
            "- `replay`: Session replay events\n"
            "- `profile`: Performance profiles\n"
            "- `profile_duration`: Profile duration data (note: cannot be combined with other categories since quantity represents milliseconds)\n"
            "- `profile_duration_ui`: Profile duration (UI) data (note: cannot be combined with other categories since quantity represents milliseconds)\n"
            "- `profile_chunk`: Profile chunk data\n"
            "- `profile_chunk_ui`: Profile chunk (UI) data\n"
            "- `monitor`: Cron monitor events"
        ),
    )
    outcome = serializers.ChoiceField(
        [o.name.lower() for o in Outcome],
        required=False,
        help_text="See https://docs.sentry.io/product/stats/ for more information on outcome statuses.",
    )

    reason = serializers.CharField(
        required=False, help_text="The reason field will contain why an event was filtered/dropped."
    )


@extend_schema(tags=["Organizations"])
@cell_silo_endpoint
class OrganizationStatsEndpointV2(OrganizationEndpoint):
    publish_status = {
        "GET": ApiPublishStatus.PUBLIC,
    }
    owner = ApiOwner.DASHBOARDS
    enforce_rate_limit = True
    rate_limits = RateLimitConfig(
        limit_overrides={
            "GET": {
                RateLimitCategory.IP: RateLimit(limit=20, window=1),
                RateLimitCategory.USER: RateLimit(limit=20, window=1),
                RateLimitCategory.ORGANIZATION: RateLimit(limit=20, window=1),
            }
        }
    )
    permission_classes = (OrganizationAndStaffPermission,)

    @extend_schema(
        operation_id="listOrganizationStatsV2",
        summary="Retrieve Event Counts for an Organization (v2)",
        parameters=[GlobalParams.ORG_ID_OR_SLUG, OrgStatsQueryParamsSerializer],
        request=None,
        responses={
            200: inline_sentry_response_serializer("OutcomesResponse", StatsApiResponse),
            401: RESPONSE_UNAUTHORIZED,
            404: RESPONSE_NOT_FOUND,
        },
        examples=OrganizationExamples.RETRIEVE_EVENT_COUNTS_V2,
    )
    def get(self, request: Request, organization: Organization) -> Response[StatsApiResponse]:
        """
        Query event counts for your Organization.
        Select a field, define a date range, and group or filter by columns.
        """
        with self.handle_query_errors():
            tenant_ids = {"organization_id": organization.id}
            with traces.start_span(
                name="build_outcomes_query", attributes={"sentry.op": "outcomes.endpoint"}
            ):
                query = self.build_outcomes_query(
                    request,
                    organization,
                )
            with traces.start_span(
                name="run_outcomes_query", attributes={"sentry.op": "outcomes.endpoint"}
            ):
                result_totals = run_outcomes_query_totals(query, tenant_ids=tenant_ids)
                result_timeseries = (
                    None
                    if "project_id" in query.query_groupby
                    else run_outcomes_query_timeseries(query, tenant_ids=tenant_ids)
                )
            with traces.start_span(
                name="massage_outcomes_result", attributes={"sentry.op": "outcomes.endpoint"}
            ):
                result = massage_outcomes_result(query, result_totals, result_timeseries)
            return Response(result, status=200)

    def build_outcomes_query(self, request: Request, organization: Organization) -> QueryDefinition:
        params: dict[str, object] = {"organization_id": organization.id}
        project_ids = self._get_projects_for_orgstats_query(request, organization)

        if project_ids:
            params["project_id"] = project_ids

        validate_categories_for_organization(request.GET.getlist("category"), organization)
        return QueryDefinition.from_query_dict(request.GET, params)

    def _get_projects_for_orgstats_query(
        self, request: Request, organization: Organization
    ) -> list[int] | None:
        # Only an explicit all-projects selection can request an organization total.
        # An omitted project filter means the user's projects.
        requested_projects = self.get_requested_project_params_unchecked(request)
        if self._is_org_total_query(request, requested_projects):
            return None
        else:
            projects = self.get_projects(request, organization)
            if not projects:
                raise NoProjects("No projects available")
            return [p.id for p in projects]

    def _is_org_total_query(
        self, request: Request, requested_projects: ParsedProjectIdOrSlugParams
    ) -> bool:
        all_access_filter = (
            requested_projects.ids == ALL_ACCESS_PROJECTS and not requested_projects.slugs
        ) or (requested_projects.slugs == {ALL_ACCESS_PROJECTS_SLUG} and not requested_projects.ids)
        return all_access_filter and "project" not in request.GET.getlist("groupBy")

    @contextmanager
    def handle_query_errors(self) -> Iterator[None]:
        try:
            with handle_query_errors():
                yield
        except (InvalidField, NoProjects, InvalidParams, InvalidQuery) as error:
            raise ParseError(detail=str(error))
