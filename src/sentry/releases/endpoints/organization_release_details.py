from collections.abc import Mapping
from typing import Any, TypedDict

import sentry_sdk
from django.db.models import Q, QuerySet
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.exceptions import ParseError, ValidationError
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.serializers import ListField

from sentry import release_health
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import ReleaseAnalyticsMixin, cell_silo_endpoint
from sentry.api.bases.organization import (
    FilterParamsDateNotNull,
    OrganizationReleaseDetailsPermission,
    OrganizationReleasesBaseEndpoint,
)
from sentry.api.endpoints.organization_releases import (
    _release_suffix,
    add_environment_to_queryset,
    get_stats_period_detail,
)
from sentry.api.exceptions import ConflictError, InvalidRepository, ResourceDoesNotExist
from sentry.api.helpers.projects import (
    PROJECT_ID_OR_SLUG_SCHEMA,
    ProjectIdOrSlugField,
)
from sentry.api.serializers import serialize
from sentry.api.serializers.rest_framework import (
    ReleaseHeadCommitSerializer,
    ReleaseHeadCommitSerializerDeprecated,
    ReleaseSerializer,
)
from sentry.api.serializers.types import ReleaseSerializerResponse
from sentry.apidocs.constants import (
    RESPONSE_BAD_REQUEST,
    RESPONSE_FORBIDDEN,
    RESPONSE_NO_CONTENT,
    RESPONSE_NOT_FOUND,
    RESPONSE_UNAUTHORIZED,
)
from sentry.apidocs.examples.organization_examples import OrganizationExamples
from sentry.apidocs.parameters import GlobalParams, ReleaseParams, VisibilityParams
from sentry.apidocs.response_types import (
    DetailResponse,
    ValidationErrorResponse,
    as_validation_errors,
)
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.auth.principal import acting_user_id
from sentry.constants import ALL_ACCESS_PROJECT_ID, ALL_ACCESS_PROJECTS_SLUG
from sentry.issues.action_log import (
    action_context_scope,
)
from sentry.issues.action_log.request import resolve_action_actor, resolve_action_source
from sentry.models.activity import Activity
from sentry.models.organization import Organization
from sentry.models.release import Release, ReleaseStatus
from sentry.models.releases.exceptions import ReleaseCommitError, UnsafeReleaseDeletion
from sentry.snuba.sessions import STATS_PERIODS
from sentry.types.activity import ActivityType
from sentry.utils.sdk import bind_organization_context


class InvalidSortException(Exception):
    pass


class OrganizationReleaseSerializer(ReleaseSerializer):
    headCommits = ListField(
        child=ReleaseHeadCommitSerializerDeprecated(),
        required=False,
        allow_null=False,
        help_text="Deprecated, use `commits`. Head commits to associate with the release.",
    )
    refs = ListField(
        child=ReleaseHeadCommitSerializer(),
        required=False,
        allow_null=False,
        help_text="""An optional way to indicate the start and end commits for each repository included in a release. Head commits must include parameters ``repository`` and ``commit`` (the HEAD SHA). For GitLab repositories, please use the Group name instead of the slug. They can optionally include ``previousCommit`` (the SHA of the HEAD of the previous release), which should be specified if this is the first time you've sent commit data.""",
    )


class _ReleaseDateQueryAndOrder(TypedDict):
    date_query_q: Q
    order_by: list[str]


class _RefsErrorResponse(TypedDict):
    refs: list[str]


def add_status_filter_to_queryset(
    queryset: QuerySet[Release], status_filter: str
) -> QuerySet[Release]:
    """
    Function that adds status filter on a queryset
    """
    try:
        status_int = ReleaseStatus.from_string(status_filter)
    except ValueError:
        raise ParseError(detail="invalid value for status")

    if status_int == ReleaseStatus.OPEN:
        queryset = queryset.filter(Q(status=status_int) | Q(status=None))
    else:
        queryset = queryset.filter(status=status_int)
    return queryset


def add_query_filter_to_queryset(
    queryset: QuerySet[Release], query: str | None
) -> QuerySet[Release]:
    """
    Function that adds a query filtering to a queryset
    """
    if query:
        query_q = Q(version__icontains=query)

        suffix_match = _release_suffix.match(query)
        if suffix_match is not None:
            query_q |= Q(version__icontains="%s+%s" % suffix_match.groups())

        queryset = queryset.filter(query_q)
    return queryset


class OrganizationReleaseDetailsPaginationMixin:
    @staticmethod
    def __get_prev_release_date_query_q_and_order_by(
        release: Release,
    ) -> _ReleaseDateQueryAndOrder:
        """
        Method that takes a release and returns a dictionary containing a date query Q expression
        and order by columns required to fetch previous release to that passed in release on date
        sorting
        """
        return {
            "date_query_q": Q(date_added__gt=release.date_added)
            | Q(date_added=release.date_added, id__gt=release.id),
            "order_by": ["date_added", "id"],
        }

    @staticmethod
    def __get_next_release_date_query_q_and_order_by(
        release: Release,
    ) -> _ReleaseDateQueryAndOrder:
        """
        Method that takes a release and returns a dictionary containing a date query Q expression
        and order by columns required to fetch next release to that passed in release on date
        sorting
        """
        return {
            "date_query_q": Q(date_added__lt=release.date_added)
            | Q(date_added=release.date_added, id__lt=release.id),
            "order_by": ["-date_added", "-id"],
        }

    @staticmethod
    def __get_release_according_to_filters_and_order_by_for_date_sort(
        org: Organization,
        filter_params: FilterParamsDateNotNull,
        date_query_q: Q,
        order_by: list[str],
        status_filter: str,
        query: str | None,
    ) -> QuerySet[Release]:
        """
        Helper function that executes a query on Release table based on different filters
        provided as inputs and orders that query based on `order_by` input provided
        Inputs:-
            * org: Organization object
            * filter_params:
            * date_query_q: List that contains the Q expressions needed to sort based on date
            * order_by: Contains columns that are used for ordering to sort based on date
            * status_filter: represents ReleaseStatus i.e. open, archived
            * query
        Returns:-
            Queryset that contains one element that represents either next or previous release
            based on the inputs
        """
        queryset: QuerySet[Release] = Release.objects.filter(
            date_query_q,
            organization=org,
            projects__id__in=filter_params["project_id"],
        )

        # Add status filter
        queryset = add_status_filter_to_queryset(queryset, status_filter)

        # Add query filter
        queryset = add_query_filter_to_queryset(queryset, query)

        # Add env filter
        queryset = add_environment_to_queryset(queryset, filter_params)

        # Orderby passed cols and limit to 1
        queryset = queryset.order_by(*order_by)[:1]

        return queryset

    def get_adjacent_releases_to_current_release(
        self,
        release: Release,
        org: Organization,
        filter_params: FilterParamsDateNotNull,
        stats_period: str | None,
        sort: str,
        status_filter: str,
        query: str | None,
    ) -> dict[str, str | None]:
        """
        Method that returns the prev and next release to a current release based on different
        sort options
        Inputs:-
            * release: current release object
            * org: organization object
            * filter_params
            * stats_period
            * sort: sort option i.e. date, sessions, users, crash_free_users and crash_free_sessions
            * status_filter
            * query
        Returns:-
            A dictionary of two keys `prev_release_version` and `next_release_version` representing
            previous release and next release respectively
        """
        if sort == "date":
            # Get previous queryset of current release
            prev_date_query = self.__get_prev_release_date_query_q_and_order_by(release)
            prev_release_list = self.__get_release_according_to_filters_and_order_by_for_date_sort(
                org=org,
                filter_params=filter_params,
                date_query_q=prev_date_query["date_query_q"],
                order_by=prev_date_query["order_by"],
                status_filter=status_filter,
                query=query,
            )
            # Get next queryset of current release
            next_date_query = self.__get_next_release_date_query_q_and_order_by(release)
            next_release_list = self.__get_release_according_to_filters_and_order_by_for_date_sort(
                org=org,
                filter_params=filter_params,
                date_query_q=next_date_query["date_query_q"],
                order_by=next_date_query["order_by"],
                status_filter=status_filter,
                query=query,
            )
        else:
            raise InvalidSortException

        prev_release_version = None
        if len(prev_release_list) > 0:
            prev_release_version = prev_release_list[0].version

        next_release_version = None
        if len(next_release_list) > 0:
            next_release_version = next_release_list[0].version

        # This is reversed on purpose and the reason for that is that the prev and next releases
        # are computed in the same order as the releases list page and so for example if you have a
        # releases list ordered by date_created, that looks like this
        # * Release 3.0.0 -> Created last
        # * Release 2.0.0 -> Created before last
        # * Release 1.0.0 -> Created first
        # Then the prev and next for Release 2.0.0 would be Release 3.0.0 (more recent) and Release
        # 1.0.0 (less recent) respectively. This would however result in non-intuitive behaviour
        # in the UI because when you click on "<" (prev) you expect to go back to an "older"
        # release, but prev here will give you a more recent release as this list is ordered
        # in DESC order, and the same case can be made for when you click on ">" or next.
        return {
            "next_release_version": prev_release_version,
            "prev_release_version": next_release_version,
        }

    @staticmethod
    def __get_top_of_queryset_release_version_based_on_order_by(
        org: Organization, proj_and_env_dict: Mapping[str, Any], order_by: list[str]
    ) -> str | None:
        """
        Helper function that executes a query on Release table orders that query based on `order_by`
        input provided
        Inputs:-
            * org: Organization object
            * proj_and_env_dict: contains only two keys project_id and environment
            * order_by: Contains columns that are used for ordering to sort based on date
        Returns:-
            Release version of the top element of the queryset returned through ordering the Release
            table by the order_by input
        """
        queryset = Release.objects.filter(
            organization=org, projects__id__in=proj_and_env_dict["project_id"]
        )

        queryset = add_environment_to_queryset(queryset, proj_and_env_dict)

        release = queryset.order_by(*order_by).first()

        if not release:
            return None
        version = release.version
        return version

    def get_first_and_last_releases(
        self,
        org: Organization,
        environment: list[str] | None,
        project_id: list[int],
        sort: str,
    ) -> dict[str, str | None]:
        """
        Method that returns the first and last release based on `date_added`
        Inputs:-
            * org: organization object
            * environment
            * project_id
            * sort: sort option i.e. date, sessions, users, crash_free_users and crash_free_sessions
        Returns:-
            A dictionary of two keys `first_release_version` and `last_release_version` representing
            the first ever created release and the last ever created releases respectively
        """
        first_release_version = None
        last_release_version = None

        if sort == "date":
            proj_and_env_dict: dict[str, list[int] | list[str]] = {"project_id": project_id}
            if environment is not None:
                proj_and_env_dict["environment"] = environment

            first_release_version = self.__get_top_of_queryset_release_version_based_on_order_by(
                org=org, proj_and_env_dict=proj_and_env_dict, order_by=["date_added", "id"]
            )
            last_release_version = self.__get_top_of_queryset_release_version_based_on_order_by(
                org=org, proj_and_env_dict=proj_and_env_dict, order_by=["-date_added", "-id"]
            )

        return {
            "first_release_version": first_release_version,
            "last_release_version": last_release_version,
        }


@extend_schema(tags=["Releases"])
@cell_silo_endpoint
class OrganizationReleaseDetailsEndpoint(
    OrganizationReleasesBaseEndpoint,
    ReleaseAnalyticsMixin,
    OrganizationReleaseDetailsPaginationMixin,
):
    owner = ApiOwner.COMMUNITY
    permission_classes = (OrganizationReleaseDetailsPermission,)
    publish_status = {
        "DELETE": ApiPublishStatus.PUBLIC,
        "GET": ApiPublishStatus.PUBLIC,
        "PUT": ApiPublishStatus.PUBLIC,
    }
    project_scope = {"GET": "response:/projects/*/id"}
    idempotent_methods = frozenset()

    @extend_schema(
        operation_id="getOrganizationRelease",
        summary="Retrieve an Organization's Release",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            ReleaseParams.VERSION,
            OpenApiParameter(
                name="project_id",
                location="query",
                required=False,
                type=str,
                deprecated=True,
                description="Deprecated. Use project instead.",
            ),
            OpenApiParameter(
                name="project",
                location="query",
                required=False,
                type=PROJECT_ID_OR_SLUG_SCHEMA,
                description="The project ID or slug to filter by. Overrides project_id when both are sent.",
            ),
            ReleaseParams.HEALTH,
            ReleaseParams.ADOPTION_STAGES,
            ReleaseParams.SUMMARY_STATS_PERIOD,
            ReleaseParams.HEALTH_STATS_PERIOD,
            ReleaseParams.SORT,
            ReleaseParams.STATUS_FILTER,
            VisibilityParams.QUERY,
        ],
        responses={
            200: inline_sentry_response_serializer("OrgReleaseResponse", ReleaseSerializerResponse),
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=OrganizationExamples.RELEASE_DETAILS,
    )
    def get(
        self, request: Request, organization: Organization, version: str
    ) -> Response[ReleaseSerializerResponse] | Response[DetailResponse]:
        """

        Return details on an individual release.
        """
        # Dictionary responsible for storing selected project meta data
        current_project_meta = {}
        project_id = request.GET.get("project") or request.GET.get("project_id")
        with_health = request.GET.get("health") == "1"
        with_adoption_stages = request.GET.get("adoptionStages") == "1"
        summary_stats_period = request.GET.get("summaryStatsPeriod") or "14d"
        health_stats_period = request.GET.get("healthStatsPeriod") or ("24h" if with_health else "")
        sort = request.GET.get("sort") or "date"
        status_filter = request.GET.get("status", "open")
        query = request.GET.get("query")

        if summary_stats_period not in STATS_PERIODS:
            raise ParseError(detail=get_stats_period_detail("summaryStatsPeriod", STATS_PERIODS))
        if health_stats_period and health_stats_period not in STATS_PERIODS:
            raise ParseError(detail=get_stats_period_detail("healthStatsPeriod", STATS_PERIODS))

        try:
            release = Release.objects.get(organization_id=organization.id, version=version)
        except Release.DoesNotExist:
            raise ResourceDoesNotExist

        if not self.has_release_permission(request, organization, release):
            raise ResourceDoesNotExist

        # Validate project access when a project identifier is provided.
        project = None
        project_ids: set[int] | None = None
        project_slugs: set[str] | None = None
        if project_id:
            try:
                project_id_or_slug = ProjectIdOrSlugField().run_validation(project_id)
            except ValidationError:
                raise ParseError(detail="Invalid project")

            if isinstance(project_id_or_slug, int):
                if project_id_or_slug == ALL_ACCESS_PROJECT_ID:
                    raise ParseError(detail="Invalid project")
                project_ids = {project_id_or_slug}
            else:
                if project_id_or_slug == ALL_ACCESS_PROJECTS_SLUG:
                    raise ParseError(detail="Invalid project")
                project_slugs = {project_id_or_slug}

            validated_projects = self.get_projects(
                request,
                organization,
                project_ids=project_ids,
                project_slugs=project_slugs,
            )
            if not validated_projects:
                raise ResourceDoesNotExist
            project = validated_projects[0]

        if with_health and project:
            release._for_project_id = project.id

        if project:
            # Add sessions time bound to current project meta data
            environments = set(request.GET.getlist("environment")) or None
            current_project_meta.update(
                {
                    **release_health.backend.get_release_sessions_time_bounds(
                        project_id=project.id,
                        release=release.version,
                        org_id=organization.id,
                        environments=environments,
                    )
                }
            )

            # Get prev and next release to current release
            try:
                filter_params = self.get_filter_params(
                    request,
                    organization,
                    project_ids=project_ids,
                    project_slugs=project_slugs,
                )
                current_project_meta.update(
                    {
                        **self.get_adjacent_releases_to_current_release(
                            org=organization,
                            release=release,
                            filter_params=filter_params,
                            stats_period=summary_stats_period,
                            sort=sort,
                            status_filter=status_filter,
                            query=query,
                        ),
                        **self.get_first_and_last_releases(
                            org=organization,
                            environment=filter_params.get("environment"),
                            project_id=[project.id],
                            sort=sort,
                        ),
                    }
                )
            except InvalidSortException:
                return Response({"detail": "invalid sort"}, status=400)

        data: ReleaseSerializerResponse = serialize(
            release,
            request.user,
            with_health_data=with_health,
            with_adoption_stages=with_adoption_stages,
            summary_stats_period=summary_stats_period,
            health_stats_period=health_stats_period,
            current_project_meta=current_project_meta,
        )
        return Response(data)

    @extend_schema(
        operation_id="updateOrganizationRelease",
        summary="Update an Organization's Release",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            ReleaseParams.VERSION,
        ],
        request=OrganizationReleaseSerializer,
        responses={
            200: inline_sentry_response_serializer("OrgReleaseResponse", ReleaseSerializerResponse),
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=OrganizationExamples.RELEASE_DETAILS,
    )
    def put(
        self, request: Request, organization: Organization, version: str
    ) -> (
        Response[ReleaseSerializerResponse]
        | Response[_RefsErrorResponse]
        | Response[ValidationErrorResponse]
    ):
        """

        Update a release. This can change some metadata associated with
        the release (the ref, url, and dates).
        """
        bind_organization_context(organization)

        scope = sentry_sdk.get_isolation_scope()
        scope.set_tag("version", version)
        scope.set_attribute("version", version)
        try:
            release = Release.objects.get(organization_id=organization.id, version=version)
            projects = release.projects.all()
        except Release.DoesNotExist:
            scope.set_tag("failure_reason", "Release.DoesNotExist")
            scope.set_attribute("failure_reason", "Release.DoesNotExist")
            raise ResourceDoesNotExist

        if not self.has_release_permission(
            request, organization, release, require_all_projects=True
        ):
            scope.set_tag("failure_reason", "no_release_permission")
            scope.set_attribute("failure_reason", "no_release_permission")
            raise ResourceDoesNotExist

        serializer = OrganizationReleaseSerializer(data=request.data)

        if not serializer.is_valid():
            scope.set_tag("failure_reason", "serializer_error")
            scope.set_attribute("failure_reason", "serializer_error")
            return Response(as_validation_errors(serializer), status=400)

        result = serializer.validated_data

        was_released = bool(release.date_released)

        kwargs = {}
        if result.get("dateReleased"):
            kwargs["date_released"] = result["dateReleased"]
        if result.get("ref"):
            kwargs["ref"] = result["ref"]
        if result.get("url"):
            kwargs["url"] = result["url"]
        if result.get("status"):
            kwargs["status"] = result["status"]

        if kwargs:
            release.update(**kwargs)

        commit_list = result.get("commits")
        if commit_list:
            # TODO(dcramer): handle errors with release payloads
            try:
                with action_context_scope(
                    resolve_action_source(request), resolve_action_actor(request)
                ):
                    release.set_commits(commit_list)
                self.track_set_commits_local(
                    request,
                    organization_id=organization.id,
                    project_ids=[project.id for project in projects],
                )
            except ReleaseCommitError:
                raise ConflictError("Release commits are currently being processed")

        refs = result.get("refs")
        if not refs:
            # Handle legacy
            if result.get("headCommits", []):
                refs = [
                    {
                        "repository": r["repository"],
                        "previousCommit": r.get("previousId"),
                        "commit": r["currentId"],
                    }
                    for r in result.get("headCommits", [])
                ]
            # Clear commits in release
            else:
                if result.get("refs") == []:
                    release.clear_commits()

        scope.set_tag("has_refs", bool(refs))
        scope.set_attribute("has_refs", bool(refs))
        if refs:
            if not request.user.is_authenticated and not request.auth:
                scope.set_tag("failure_reason", "user_not_authenticated")
                scope.set_attribute("failure_reason", "user_not_authenticated")
                return Response(
                    {"refs": ["You must use an authenticated API token to fetch refs"]},
                    status=400,
                )
            fetch_commits = not commit_list
            try:
                release.set_refs(refs, acting_user_id(request.user), fetch=fetch_commits)
            except InvalidRepository as e:
                scope.set_tag("failure_reason", "InvalidRepository")
                scope.set_attribute("failure_reason", "InvalidRepository")
                return Response({"refs": [str(e)]}, status=400)

        if not was_released and release.date_released:
            for project in projects:
                Activity.objects.create(
                    type=ActivityType.RELEASE.value,
                    project=project,
                    ident=Activity.get_version_ident(release.version),
                    data={"version": release.version},
                    datetime=release.date_released,
                )

        data: ReleaseSerializerResponse = serialize(release, request.user, skip_snuba=True)
        return Response(data)

    @extend_schema(
        operation_id="deleteOrganizationRelease",
        summary="Delete an Organization's Release",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            ReleaseParams.VERSION,
        ],
        responses={
            204: RESPONSE_NO_CONTENT,
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
    )
    def delete(
        self, request: Request, organization: Organization, version: str
    ) -> Response[None] | Response[DetailResponse]:
        """

        Permanently remove a release and all of its files.
        """
        try:
            release = Release.objects.get(organization_id=organization.id, version=version)
        except Release.DoesNotExist:
            raise ResourceDoesNotExist

        if not self.has_release_permission(
            request, organization, release, require_all_projects=True
        ):
            raise ResourceDoesNotExist

        try:
            release.safe_delete()
        except UnsafeReleaseDeletion as e:
            return Response({"detail": str(e)}, status=400)

        return Response(status=204)
