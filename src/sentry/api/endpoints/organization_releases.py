from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any, TypedDict, cast

import sentry_sdk
from django.db import IntegrityError
from django.db.models import F, Model, Q, QuerySet
from drf_spectacular.utils import extend_schema
from rest_framework.exceptions import ParseError
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.serializers import CharField, ListField
from sentry_sdk import traces

from sentry import analytics, release_health
from sentry.analytics.events.release_created import ReleaseCreatedEvent
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import ReleaseAnalyticsMixin, cell_silo_endpoint
from sentry.api.bases import NoProjects
from sentry.api.bases.organization import FilterParams, OrganizationReleasesBaseEndpoint
from sentry.api.event_search import AggregateFilter, SearchFilter
from sentry.api.exceptions import BadRequest, ConflictError, InvalidRepository
from sentry.api.paginator import (
    MAX_LIMIT,
    BadPaginationError,
    MergingOffsetPaginator,
    OffsetPaginator,
)
from sentry.api.release_search import (
    ENVIRONMENT_KEY,
    FINALIZED_KEY,
    RELEASE_CREATED_KEY,
    RELEASE_FREE_TEXT_KEY,
    parse_search_query,
)
from sentry.api.serializers import serialize
from sentry.api.serializers.rest_framework import (
    ReleaseHeadCommitSerializer,
    ReleaseHeadCommitSerializerDeprecated,
    ReleaseWithVersionSerializer,
)
from sentry.api.serializers.types import ReleaseSerializerResponse
from sentry.api.utils import get_auth_api_token_type
from sentry.apidocs.constants import (
    RESPONSE_ALREADY_REPORTED,
    RESPONSE_BAD_REQUEST,
    RESPONSE_FORBIDDEN,
    RESPONSE_NOT_FOUND,
    RESPONSE_UNAUTHORIZED,
)
from sentry.apidocs.examples.release_examples import ReleaseExamples
from sentry.apidocs.parameters import (
    CursorQueryParam,
    GlobalParams,
    OrganizationParams,
    ReleaseParams,
    VisibilityParams,
)
from sentry.apidocs.response_types import ValidationErrorResponse, as_validation_errors
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.auth.principal import acting_user_id
from sentry.constants import MAX_RELEASES_SESSION_SORT_OFFSET
from sentry.exceptions import InvalidSearchQuery
from sentry.models.activity import Activity
from sentry.models.environment import Environment
from sentry.models.organization import Organization
from sentry.models.orgauthtoken import is_org_auth_token_auth, update_org_auth_token_last_used
from sentry.models.project import Project
from sentry.models.release import (
    Release,
    ReleaseStatus,
    filter_releases_by_environments,
    filter_releases_by_projects,
)
from sentry.models.releases.exceptions import ReleaseCommitError
from sentry.models.releases.release_project import ReleaseProject
from sentry.models.releases.util import ReleaseQuerySet, SemverFilter
from sentry.organizations.services.organization.model import RpcOrganization
from sentry.ratelimits.config import RateLimitConfig
from sentry.releases.auto_creation import should_auto_create_releases
from sentry.releases.use_cases.release import serialize as release_serializer
from sentry.search.events.constants import (
    OPERATOR_TO_DJANGO,
    RELEASE_ALIAS,
    RELEASE_STAGE_ALIAS,
    SEMVER_ALIAS,
    SEMVER_BUILD_ALIAS,
    SEMVER_PACKAGE_ALIAS,
)
from sentry.search.events.filter import handle_operator_negation, parse_semver, to_list
from sentry.search.utils import get_latest_release
from sentry.signals import release_created
from sentry.snuba.sessions import STATS_PERIODS
from sentry.types.activity import ActivityType
from sentry.types.ratelimit import RateLimit, RateLimitCategory
from sentry.utils import metrics
from sentry.utils.cache import cache
from sentry.utils.cursors import Cursor, CursorResult
from sentry.utils.dates import deprecated_utcnow
from sentry.utils.sdk import bind_organization_context

ERR_INVALID_STATS_PERIOD = "Invalid %s. Valid choices are %s"


def get_stats_period_detail(key: str, choices: Iterable[str]) -> str:
    return ERR_INVALID_STATS_PERIOD % (key, ", ".join("'%s'" % x for x in choices))


_release_suffix = re.compile(r"^(.*)\s+\(([^)]+)\)\s*$")


def add_environment_to_queryset(queryset: Any, filter_params: Mapping[str, Any]) -> Any:
    if "environment" in filter_params:
        return queryset.filter(
            releaseprojectenvironment__environment__name__in=filter_params["environment"],
            releaseprojectenvironment__project_id__in=filter_params["project_id"],
        )
    return queryset


def add_date_filter_to_queryset(queryset: Any, filter_params: Mapping[str, Any]) -> Any:
    """Filter releases by their `date` annotation, which both list paths set to `date_added`."""
    if filter_params["start"] and filter_params["end"]:
        return queryset.filter(date__gte=filter_params["start"], date__lte=filter_params["end"])
    return queryset


def _is_negated(search_filter: SearchFilter | AggregateFilter) -> bool:
    return search_filter.operator in ("!=", "NOT IN")


def _get_environment_lookup(search_filter: SearchFilter | AggregateFilter) -> tuple[str, object]:
    """Return the Django lookup, and its value, that matches an `environment:` term to names."""
    kind, value = search_filter.value.classify_and_format_wildcard()
    if kind == "other":
        return "in", to_list(value)
    return {"infix": "icontains", "prefix": "istartswith", "suffix": "iendswith"}[kind], value


def _select_searched_environments(
    filter_params: FilterParams, search_filters: Sequence[SearchFilter | AggregateFilter]
) -> FilterParams:
    """
    Select the environments that `environment:` terms name, as the `environment` param does, so
    that everything computed for the releases covers the environments they were searched in.

    A release has to match every term, so with several terms each named environment counts. If the
    param is set too, the terms narrow it, or leave it as is when they have no environment in
    common. Negated terms need no handling, because the releases they match were never seen in
    those environments.
    """
    named = Q()
    for search_filter in search_filters:
        if search_filter.key.name == ENVIRONMENT_KEY and not _is_negated(search_filter):
            lookup, value = _get_environment_lookup(search_filter)
            named |= Q(**{f"name__{lookup}": value})
    if not named:
        return filter_params

    queryset = Environment.objects.filter(named, organization_id=filter_params["organization_id"])
    if "environment_objects" in filter_params:
        queryset = queryset.filter(id__in=[e.id for e in filter_params["environment_objects"]])
    environments = list(queryset)
    if not environments:
        return filter_params

    return {
        **filter_params,
        "environment": [e.name for e in environments],
        "environment_objects": environments,
    }


def _filter_releases_by_query(
    queryset: Any,
    organization: Organization,
    query: str,
    search_filters: Sequence[SearchFilter | AggregateFilter],
    filter_params: Mapping[str, Any],
) -> Any:
    for search_filter in search_filters:
        if search_filter.key.name == FINALIZED_KEY:
            if search_filter.value.value == "true":
                queryset = queryset.filter(date_released__isnull=False)
            elif search_filter.value.value == "false":
                queryset = queryset.filter(date_released__isnull=True)

        if search_filter.key.name == RELEASE_FREE_TEXT_KEY:
            text = str(search_filter.value.raw_value)
            query_q = Q(version__icontains=text)
            suffix_match = _release_suffix.match(text)
            if suffix_match is not None:
                query_q |= Q(version__icontains="%s+%s" % suffix_match.groups())

            queryset = queryset.filter(query_q)

        if search_filter.key.name == RELEASE_ALIAS:
            query_q = Q()
            kind, value_o = search_filter.value.classify_and_format_wildcard()
            if kind == "infix":
                query_q = Q(version__contains=value_o)
            elif kind == "suffix":
                query_q = Q(version__endswith=value_o)
            elif kind == "prefix":
                query_q = Q(version__startswith=value_o)
            elif search_filter.operator == "!=":
                query_q = ~Q(version=value_o)
            elif search_filter.operator == "NOT IN":
                query_q = ~Q(version__in=value_o)
            elif search_filter.operator == "IN":
                query_q = Q(version__in=value_o)
            elif value_o == "latest":
                try:
                    latest_releases = get_latest_release(
                        projects=filter_params["project_id"],
                        environments=filter_params.get("environment_objects"),
                        organization_id=organization.id,
                    )
                except Release.DoesNotExist:
                    latest_releases = []
                query_q = Q(version__in=latest_releases)
            else:
                query_q = Q(version=search_filter.value.value)

            queryset = queryset.filter(query_q)

        if search_filter.key.name == SEMVER_ALIAS:
            queryset = queryset.filter_by_semver(
                organization.id,
                parse_semver(str(search_filter.value.raw_value), search_filter.operator),
            )

        if search_filter.key.name == SEMVER_PACKAGE_ALIAS:
            negated = search_filter.operator == "!="
            queryset = queryset.filter_by_semver(
                organization.id,
                SemverFilter("exact", [], str(search_filter.value.raw_value), negated),
            )

        if search_filter.key.name == RELEASE_STAGE_ALIAS:
            queryset = queryset.filter_by_stage(
                organization.id,
                search_filter.operator,
                search_filter.value.value,
                project_ids=filter_params["project_id"],
                environments=filter_params.get("environment"),
            )

        if search_filter.key.name == SEMVER_BUILD_ALIAS:
            (operator, negated) = handle_operator_negation(search_filter.operator)
            django_op = OPERATOR_TO_DJANGO.get(operator)
            if django_op is None:
                raise InvalidSearchQuery(f"Invalid operator for search key '{SEMVER_BUILD_ALIAS}'")
            queryset = queryset.filter_by_semver_build(
                organization.id,
                django_op,
                search_filter.value.raw_value,
                negated=negated,
            )

        if search_filter.key.name == RELEASE_CREATED_KEY:
            queryset = queryset.filter(
                **{
                    f"date_added__{OPERATOR_TO_DJANGO[search_filter.operator]}": search_filter.value.raw_value
                }
            )

        if search_filter.key.name == ENVIRONMENT_KEY:
            lookup, value = _get_environment_lookup(search_filter)
            queryset = queryset.filter_by_environment(
                value,
                filter_params["project_id"],
                lookup=lookup,
                negated=_is_negated(search_filter),
            )

    return queryset


class _ProjectsErrorResponse(TypedDict):
    projects: list[str]


class _RefsErrorResponse(TypedDict):
    refs: list[str]


class ReleaseSerializerWithProjects(ReleaseWithVersionSerializer):
    projects = ListField(
        child=CharField(),
        help_text="A list of project slugs that are involved in this release.",
    )
    headCommits = ListField(
        child=ReleaseHeadCommitSerializerDeprecated(),
        required=False,
        allow_null=False,
        help_text="(Deprecated) Use `refs` instead. An optional list of head commits to associate with the release, one per repository.",
    )
    refs = ListField(
        child=ReleaseHeadCommitSerializer(),
        required=False,
        allow_null=False,
        help_text="An optional list of commit references, one per repository, used to associate commits with the release.",
    )


@traces.trace
def debounce_update_release_health_data(organization: Organization, project_ids: list[int]) -> None:
    """This causes a flush of snuba health data to the postgres tables once
    per minute for the given projects.
    """
    # Figure out which projects need to get updates from the snuba.
    should_update = {}
    cache_keys = ["debounce-health:%d" % id for id in project_ids]
    cache_data = cache.get_many(cache_keys)
    for project_id, cache_key in zip(project_ids, cache_keys):
        if cache_data.get(cache_key) is None:
            should_update[project_id] = cache_key

    if not should_update:
        return

    projects = {p.id: p for p in Project.objects.get_many_from_cache(should_update.keys())}

    # This gives us updates for all release-projects which have seen new
    # health data over the last days. It will miss releases where the last
    # date is longer than what `get_changed_project_release_model_adoptions`
    # considers recent.
    project_releases = release_health.backend.get_changed_project_release_model_adoptions(
        should_update.keys()
    )

    # Pre-flight query which was broken out of the release-project query below. By running this
    # in a separate query we can utilize the index on (organization, version) and remove a join.
    # The total cost of the two queries is significantly less than a single query.
    release_ids_and_versions = dict(
        Release.objects.filter(
            organization_id=organization.id,
            version__in=[x[1] for x in project_releases],
        ).values_list("id", "version")
    )

    release_ids_and_project_ids = list(
        ReleaseProject.objects.filter(
            project_id__in=[x[0] for x in project_releases],
            release_id__in=release_ids_and_versions.keys(),
        ).values_list("release_id", "project_id")
    )

    # I'm zipping the results of the two queries above to emulate the results of the old query
    # which was removed. I'm not changing the existing semantics of the code. I'm only performance
    # optimizing database access. Feel free to change.
    existing = {
        (project_id, release_ids_and_versions[release_id])
        for release_id, project_id in release_ids_and_project_ids
    }

    to_upsert = []
    for key in project_releases:
        if key not in existing:
            to_upsert.append(key)

    if to_upsert:
        dates = release_health.backend.get_oldest_health_data_for_releases(to_upsert)

        for project_id, version in to_upsert:
            project = projects.get(project_id)
            if project is None:
                # should not happen
                continue

            # Ignore versions that were saved with an empty string before validation was added
            if not Release.is_valid_version(version):
                continue

            # We might have never observed the release.  This for instance can
            # happen if the release only had health data so far.  For these cases
            # we want to create the release the first time we observed it on the
            # health side.
            project.set_cached_field_value("organization", organization)
            release = Release.get_or_create(
                project=project,
                version=version,
                date_added=dates.get((project_id, version)),
                create=should_auto_create_releases(project),
            )
            if release is None:
                metrics.incr("organization_releases.release_autocreation_skipped")
                continue

            # Make sure that the release knows about this project.  Like we had before
            # the project might not have been associated with this release yet.
            release.add_project(project)

    # Debounce updates for a minute
    cache.set_many(dict(zip(should_update.values(), [True] * len(should_update))), 60)


@extend_schema(tags=["Releases"])
@cell_silo_endpoint
class OrganizationReleasesEndpoint(OrganizationReleasesBaseEndpoint, ReleaseAnalyticsMixin):
    owner = ApiOwner.COMMUNITY
    publish_status = {
        "GET": ApiPublishStatus.PUBLIC,
        "POST": ApiPublishStatus.PUBLIC,
    }
    idempotent_methods = frozenset()

    rate_limits = RateLimitConfig(
        limit_overrides={
            "GET": {
                RateLimitCategory.IP: RateLimit(limit=40, window=1),
                RateLimitCategory.USER: RateLimit(limit=40, window=1),
                RateLimitCategory.ORGANIZATION: RateLimit(limit=40, window=1),
            },
            "POST": {
                RateLimitCategory.IP: RateLimit(limit=40, window=1),
                RateLimitCategory.USER: RateLimit(limit=40, window=1),
                RateLimitCategory.ORGANIZATION: RateLimit(limit=40, window=1),
            },
        }
    )

    SESSION_SORTS = frozenset(
        [
            "crash_free_sessions",
            "crash_free_users",
            "sessions",
            "users",
            "sessions_24h",
            "users_24h",
        ]
    )

    def get_projects(
        self,
        request: Request,
        organization: Organization | RpcOrganization,
        *,
        force_global_perms: bool = False,
        include_all_accessible: bool = False,
        project_ids: set[int] | None = None,
        project_slugs: set[str] | None = None,
    ) -> list[Project]:
        return super().get_projects(
            request,
            organization,
            project_ids=project_ids,
            project_slugs=project_slugs,
            include_all_accessible=False,
        )

    @extend_schema(
        operation_id="listOrganizationReleases",
        summary="List an Organization's Releases",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            OrganizationParams.PROJECT,
            GlobalParams.ENVIRONMENT,
            ReleaseParams.START,
            ReleaseParams.END,
            GlobalParams.STATS_PERIOD,
            ReleaseParams.LIST_QUERY,
            ReleaseParams.LIST_SORT,
            ReleaseParams.FLATTEN,
            ReleaseParams.STATUS_FILTER,
            ReleaseParams.HEALTH,
            ReleaseParams.ADOPTION_STAGES,
            ReleaseParams.SUMMARY_STATS_PERIOD,
            ReleaseParams.HEALTH_STATS_PERIOD,
            ReleaseParams.HEALTH_STAT,
            VisibilityParams.PER_PAGE,
            CursorQueryParam,
        ],
        responses={
            200: inline_sentry_response_serializer(
                "ListOrganizationReleasesResponse", list[ReleaseSerializerResponse]
            ),
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=ReleaseExamples.LIST_ORGANIZATION_RELEASES,
    )
    def get(
        self, request: Request, organization: Organization
    ) -> Response[list[ReleaseSerializerResponse]]:
        """
        Return a list of releases for a given organization, most recently created first unless `sort` says otherwise.

        Use `start` and `end`, or `statsPeriod`, to only return releases created in that time window.
        """
        if request.headers.get("X-Performance-Optimizations") == "enabled":
            return self.__get_new(request, organization)
        else:
            return self.__get_old(request, organization)

    def __get_new(self, request: Request, organization: Organization) -> Response:
        """
        List an Organization's Releases
        ```````````````````````````````
        Return a list of releases for a given organization.

        :pparam string organization_id_or_slug: the id or slug of the organization
        :qparam string query: this parameter can be used to create a
                              "starts with" filter for the version.
        """
        query = request.GET.get("query")
        status_filter = request.GET.get("status", "open")
        flatten = request.GET.get("flatten") == "1"
        sort = request.GET.get("sort") or "date"
        summary_stats_period = request.GET.get("summaryStatsPeriod") or "14d"

        if summary_stats_period not in STATS_PERIODS:
            raise ParseError(detail=get_stats_period_detail("summaryStatsPeriod", STATS_PERIODS))

        paginator_cls: type[OffsetPaginator] | type[ReleasesMergingOffsetPaginator] = (
            OffsetPaginator
        )
        paginator_kwargs: dict[str, Any] = {}

        try:
            filter_params = self.get_filter_params(request, organization, date_filter_optional=True)
        except NoProjects:
            return Response([])

        # This should get us all the projects into postgres that have received
        # health data in the last 24 hours.
        debounce_update_release_health_data(organization, filter_params["project_id"])

        queryset: QuerySet[Release] = Release.objects.filter(organization_id=organization.id)
        queryset = filter_releases_by_environments(
            queryset,
            filter_params["project_id"],
            [e.id for e in filter_params.get("environment_objects", [])],
        )
        queryset = queryset.annotate(date=F("date_added"))

        if status_filter:
            try:
                status_int = ReleaseStatus.from_string(status_filter)
            except ValueError:
                raise ParseError(detail="invalid value for status")

            if status_int == ReleaseStatus.OPEN:
                queryset = queryset.filter(Q(status=status_int) | Q(status=None))
            else:
                queryset = queryset.filter(status=status_int)

        if query:
            try:
                search_filters = parse_search_query(query)
                filter_params = _select_searched_environments(filter_params, search_filters)
                queryset = _filter_releases_by_query(
                    queryset, organization, query, search_filters, filter_params
                )
            except InvalidSearchQuery as e:
                return Response(
                    {"detail": str(e)},
                    status=400,
                )

        queryset = filter_releases_by_projects(queryset, filter_params["project_id"])

        if sort == "date":
            queryset = queryset.order_by("-date")
            paginator_kwargs["order_by"] = "-date"
        elif sort == "build":
            queryset = queryset.filter(build_number__isnull=False).order_by("-build_number")
            paginator_kwargs["order_by"] = "-build_number"
        elif sort == "semver":
            queryset = (
                cast(ReleaseQuerySet, queryset)
                .annotate_prerelease_column()
                .annotate_build_code_column()
            )

            semver_cols = Release.SEMVER_COLS_WITH_BUILD_CODE
            order_by = [F(col).desc(nulls_last=True) for col in semver_cols]
            # TODO: Adding this extra sort order breaks index usage. Index usage is already broken
            # when we filter by status, so when we fix that we should also consider the best way to
            # make this work as expected.
            order_by.append(F("date_added").desc())
            paginator_kwargs["order_by"] = order_by
        elif sort == "adoption":
            # sort by adoption date (most recently adopted first)
            adoption_order_by = F("releaseprojectenvironment__adopted").desc(nulls_last=True)
            queryset = queryset.order_by(adoption_order_by)
            paginator_kwargs["order_by"] = adoption_order_by
        elif sort in self.SESSION_SORTS:
            if not flatten:
                return Response(
                    {"detail": "sorting by crash statistics requires flattening (flatten=1)"},
                    status=400,
                )

            def qs_load_func(
                queryset: ReleaseQuerySet, total_offset: int, qs_offset: int, limit: int
            ) -> list[Release]:
                # We want to fetch at least total_offset + limit releases to check, to make sure
                # we're not fetching only releases that were on previous pages.
                release_versions = list(
                    queryset.order_by_recent().values_list("version", flat=True)[
                        : total_offset + limit
                    ]
                )
                releases_with_session_data = release_health.backend.check_releases_have_health_data(
                    organization.id,
                    filter_params["project_id"],
                    release_versions,
                    (
                        filter_params["start"]
                        if filter_params["start"]
                        else deprecated_utcnow() - timedelta(days=90)
                    ),
                    filter_params["end"] if filter_params["end"] else deprecated_utcnow(),
                )
                valid_versions = [
                    rv for rv in release_versions if rv not in releases_with_session_data
                ]

                results = list(
                    cast(
                        ReleaseQuerySet,
                        Release.objects.filter(
                            organization_id=organization.id,
                            version__in=valid_versions,
                        ),
                    ).order_by_recent()[qs_offset : qs_offset + limit]
                )
                return results

            paginator_cls = ReleasesMergingOffsetPaginator
            paginator_kwargs.update(
                data_load_func=lambda offset, limit: (
                    release_health.backend.get_project_releases_by_stability(
                        project_ids=filter_params["project_id"],
                        environments=filter_params.get("environment"),
                        scope=sort,
                        offset=offset,
                        stats_period=summary_stats_period,
                        limit=limit,
                    )
                ),
                data_count_func=lambda: release_health.backend.get_project_releases_count(
                    organization_id=organization.id,
                    project_ids=filter_params["project_id"],
                    environments=filter_params.get("environment"),
                    scope=sort,
                    stats_period=summary_stats_period,
                ),
                apply_to_queryset=lambda queryset, rows: queryset.filter(
                    version__in=list(x[1] for x in rows)
                ),
                queryset_load_func=qs_load_func,
                project_ids=filter_params["project_id"],
            )
        else:
            return Response({"detail": "invalid sort"}, status=400)

        queryset = add_date_filter_to_queryset(queryset, filter_params)

        return self.paginate(
            request=request,
            queryset=queryset,
            paginator_cls=paginator_cls,
            on_results=lambda releases: release_serializer(
                releases,
                request.user,
                organization_id=organization.id,
                environment_ids=[e.id for e in filter_params.get("environment_objects", [])],
                projects=filter_params["project_objects"],
            ),
            **paginator_kwargs,
        )

    def __get_old(self, request: Request, organization: Organization) -> Response:
        """
        List an Organization's Releases
        ```````````````````````````````
        Return a list of releases for a given organization.

        :pparam string organization_id_or_slug: the id or slug of the organization
        :qparam string query: this parameter can be used to create a
                              "starts with" filter for the version.
        """
        query = request.GET.get("query")
        with_health = request.GET.get("health") == "1"
        with_adoption_stages = request.GET.get("adoptionStages") == "1"
        status_filter = request.GET.get("status", "open")
        flatten = request.GET.get("flatten") == "1"
        sort = request.GET.get("sort") or "date"
        health_stat = request.GET.get("healthStat") or "sessions"
        summary_stats_period = request.GET.get("summaryStatsPeriod") or "14d"
        health_stats_period = request.GET.get("healthStatsPeriod") or ("24h" if with_health else "")

        if summary_stats_period not in STATS_PERIODS:
            raise ParseError(detail=get_stats_period_detail("summaryStatsPeriod", STATS_PERIODS))
        if health_stats_period and health_stats_period not in STATS_PERIODS:
            raise ParseError(detail=get_stats_period_detail("healthStatsPeriod", STATS_PERIODS))
        if health_stat not in ("sessions", "users"):
            raise ParseError(detail="invalid healthStat")

        paginator_cls: type[OffsetPaginator] | type[MergingOffsetPaginator] = OffsetPaginator
        paginator_kwargs: dict[str, Any] = {}

        try:
            filter_params = self.get_filter_params(request, organization, date_filter_optional=True)
        except NoProjects:
            return Response([])

        # This should get us all the projects into postgres that have received
        # health data in the last 24 hours.
        debounce_update_release_health_data(organization, filter_params["project_id"])

        queryset = Release.objects.filter(organization=organization)

        if status_filter:
            try:
                status_int = ReleaseStatus.from_string(status_filter)
            except ValueError:
                raise ParseError(detail="invalid value for status")

            if status_int == ReleaseStatus.OPEN:
                queryset = queryset.filter(Q(status=status_int) | Q(status=None))
            else:
                queryset = queryset.filter(status=status_int)

        queryset = queryset.annotate(date=F("date_added"))

        queryset = add_environment_to_queryset(queryset, filter_params)
        has_environment_param = "environment" in filter_params
        if query:
            try:
                search_filters = parse_search_query(query)
                filter_params = _select_searched_environments(filter_params, search_filters)
                queryset = _filter_releases_by_query(
                    queryset, organization, query, search_filters, filter_params
                )
            except InvalidSearchQuery as e:
                return Response(
                    {"detail": str(e)},
                    status=400,
                )

        select_extra = {}

        queryset = queryset.distinct()
        if flatten:
            select_extra["_for_project_id"] = "sentry_release_project.project_id"

        queryset = queryset.filter(projects__id__in=filter_params["project_id"])

        if sort == "date":
            queryset = queryset.order_by("-date")
            paginator_kwargs["order_by"] = "-date"
        elif sort == "build":
            queryset = queryset.filter(build_number__isnull=False).order_by("-build_number")
            paginator_kwargs["order_by"] = "-build_number"
        elif sort == "semver":
            queryset = queryset.annotate_prerelease_column().annotate_build_code_column()

            semver_cols = Release.SEMVER_COLS_WITH_BUILD_CODE
            order_by = [F(col).desc(nulls_last=True) for col in semver_cols]
            # TODO: Adding this extra sort order breaks index usage. Index usage is already broken
            # when we filter by status, so when we fix that we should also consider the best way to
            # make this work as expected.
            order_by.append(F("date_added").desc())
            paginator_kwargs["order_by"] = order_by
        elif sort == "adoption":
            # sort by adoption date (most recently adopted first)
            if not has_environment_param:
                # The sort reads every environment of a release unless they are filtered like this.
                queryset = add_environment_to_queryset(queryset, filter_params)
            adoption_order_by = F("releaseprojectenvironment__adopted").desc(nulls_last=True)
            queryset = queryset.order_by(adoption_order_by)
            paginator_kwargs["order_by"] = adoption_order_by
        elif sort in self.SESSION_SORTS:
            if not flatten:
                return Response(
                    {"detail": "sorting by crash statistics requires flattening (flatten=1)"},
                    status=400,
                )

            def qs_load_func(
                queryset: ReleaseQuerySet, total_offset: int, qs_offset: int, limit: int
            ) -> list[Release]:
                # We want to fetch at least total_offset + limit releases to check, to make sure
                # we're not fetching only releases that were on previous pages.
                release_versions = list(
                    queryset.order_by_recent().values_list("version", flat=True)[
                        : total_offset + limit
                    ]
                )
                releases_with_session_data = release_health.backend.check_releases_have_health_data(
                    organization.id,
                    filter_params["project_id"],
                    release_versions,
                    (
                        filter_params["start"]
                        if filter_params["start"]
                        else deprecated_utcnow() - timedelta(days=90)
                    ),
                    filter_params["end"] if filter_params["end"] else deprecated_utcnow(),
                )
                valid_versions = [
                    rv for rv in release_versions if rv not in releases_with_session_data
                ]

                results = list(
                    cast(
                        ReleaseQuerySet,
                        Release.objects.filter(
                            organization_id=organization.id,
                            version__in=valid_versions,
                        ),
                    ).order_by_recent()[qs_offset : qs_offset + limit]
                )
                return results

            paginator_cls = MergingOffsetPaginator
            paginator_kwargs.update(
                data_load_func=lambda offset, limit: (
                    release_health.backend.get_project_releases_by_stability(
                        project_ids=filter_params["project_id"],
                        environments=filter_params.get("environment"),
                        scope=sort,
                        offset=offset,
                        stats_period=summary_stats_period,
                        limit=limit,
                    )
                ),
                data_count_func=lambda: release_health.backend.get_project_releases_count(
                    organization_id=organization.id,
                    project_ids=filter_params["project_id"],
                    environments=filter_params.get("environment"),
                    scope=sort,
                    stats_period=summary_stats_period,
                ),
                apply_to_queryset=lambda queryset, rows: queryset.filter(
                    version__in=list(x[1] for x in rows)
                ),
                queryset_load_func=qs_load_func,
                key_from_model=lambda x: (x._for_project_id, x.version),
                max_offset=MAX_RELEASES_SESSION_SORT_OFFSET,
            )
        else:
            return Response({"detail": "invalid sort"}, status=400)

        queryset = queryset.extra(select=select_extra)
        queryset = add_date_filter_to_queryset(queryset, filter_params)

        return self.paginate(
            request=request,
            queryset=queryset,
            paginator_cls=paginator_cls,
            on_results=lambda x: serialize(
                x,
                request.user,
                with_health_data=with_health,
                with_adoption_stages=with_adoption_stages,
                health_stat=health_stat,
                health_stats_period=health_stats_period,
                summary_stats_period=summary_stats_period,
                environments=filter_params.get("environment") or None,
            ),
            **paginator_kwargs,
        )

    @extend_schema(
        operation_id="createOrganizationRelease",
        summary="Create a New Release for an Organization",
        parameters=[GlobalParams.ORG_ID_OR_SLUG],
        request=ReleaseSerializerWithProjects,
        responses={
            201: inline_sentry_response_serializer(
                "CreateOrganizationReleaseResponse", ReleaseSerializerResponse
            ),
            208: RESPONSE_ALREADY_REPORTED,
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
        },
        examples=ReleaseExamples.CREATE_RELEASE,
    )
    def post(
        self, request: Request, organization: Organization
    ) -> (
        Response[ReleaseSerializerResponse]
        | Response[_ProjectsErrorResponse]
        | Response[_RefsErrorResponse]
        | Response[ValidationErrorResponse]
    ):
        """
        Create a new release for the given organization. Releases are used by Sentry to
        improve error reporting by correlating first-seen events with the release that may
        have introduced them, and are required for source maps and other debug features.

        Release versions that are the same across multiple projects within an organization
        are treated as the same release in Sentry.
        """
        bind_organization_context(organization)
        serializer = ReleaseSerializerWithProjects(
            data=request.data, context={"organization": organization}
        )

        scope = sentry_sdk.get_isolation_scope()
        if serializer.is_valid():
            result = serializer.validated_data
            scope.set_tag("version", result["version"])
            scope.set_attribute("version", result["version"])

            # Get all projects that are available to the user/token
            # Note: Does not use the "projects" data param from the request
            projects_from_request = self.get_projects(request, organization)
            allowed_projects: dict[object, Project] = {}
            for project in projects_from_request:
                allowed_projects[project.slug] = project
                allowed_projects[project.id] = project
                # Also accept project IDs as strings (Sentry CLI serializes project IDs as strings)
                allowed_projects[str(project.id)] = project

            projects: list[Project] = []
            for id_or_slug in result["projects"]:
                if id_or_slug not in allowed_projects:
                    return Response({"projects": ["Invalid project ids or slugs"]}, status=400)
                projects.append(allowed_projects[id_or_slug])

            new_status = result.get("status")
            owner_id: int | None = None
            if owner := result.get("owner"):
                owner_id = owner.id

            # release creation is idempotent to simplify user
            # experiences
            created = False
            try:
                release, created = Release.objects.get_or_create(
                    organization_id=organization.id,
                    version=result["version"],
                    defaults={
                        "ref": result.get("ref"),
                        "url": result.get("url"),
                        "owner_id": owner_id,
                        "date_released": result.get("dateReleased"),
                        "status": new_status or ReleaseStatus.OPEN,
                        "user_agent": request.META.get("HTTP_USER_AGENT", "")[:256],
                    },
                )
            except IntegrityError:
                raise ConflictError(
                    "Could not create the release it conflicts with existing data",
                )

            # In case of disabled Open Membership, we have to check for project-level
            # permissions on the existing release.
            release_projects = ReleaseProject.objects.filter(release=release).select_related(
                "project"
            )
            existing_projects = [rp.project for rp in release_projects]

            if not request.access.has_projects_access(existing_projects):
                projects_str = ", ".join([p.slug for p in existing_projects])
                return Response(
                    {
                        "projects": [
                            f"You do not have permission to one of the projects: {projects_str}"
                        ]
                    },
                    status=400,
                )

            if created:
                release_created.send_robust(release=release, sender=self.__class__)

            if not created and new_status is not None and new_status != release.status:
                release.status = new_status
                release.save()

            new_releaseprojects = []
            for project in projects:
                _, releaseproject_created = release.add_project(project)
                if releaseproject_created:
                    new_releaseprojects.append(project)

            if release.date_released:
                for project in new_releaseprojects:
                    Activity.objects.create(
                        type=ActivityType.RELEASE.value,
                        project=project,
                        ident=Activity.get_version_ident(result["version"]),
                        data={"version": result["version"]},
                        datetime=release.date_released,
                    )

            commit_list = result.get("commits")
            if commit_list:
                try:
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
                refs = [
                    {
                        "repository": r["repository"],
                        "previousCommit": r.get("previousId"),
                        "commit": r["currentId"],
                    }
                    for r in result.get("headCommits", [])
                ]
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

            if not created and not new_releaseprojects:
                # This is the closest status code that makes sense, and we want
                # a unique 2xx response code so people can understand when
                # behavior differs.
                #   208 Already Reported (WebDAV; RFC 5842)
                status = 208
            else:
                status = 201

            analytics.record(
                ReleaseCreatedEvent(
                    user_id=acting_user_id(request.user),
                    organization_id=organization.id,
                    project_ids=[project.id for project in projects],
                    user_agent=request.META.get("HTTP_USER_AGENT", ""),
                    created_status=status,
                    auth_type=get_auth_api_token_type(request.auth),
                )
            )

            if is_org_auth_token_auth(request.auth):
                update_org_auth_token_last_used(request.auth, [project.id for project in projects])

            scope.set_tag("success_status", status)
            scope.set_attribute("success_status", status)
            data: ReleaseSerializerResponse = serialize(release, request.user, skip_snuba=True)
            return Response(data, status=status)
        scope.set_tag("failure_reason", "serializer_error")
        scope.set_attribute("failure_reason", "serializer_error")
        return Response(as_validation_errors(serializer), status=400)


class OrganizationReleaseTimeseriesData(TypedDict):
    version: str
    date: datetime


@extend_schema(tags=["Releases"])
@cell_silo_endpoint
class OrganizationReleasesStatsEndpoint(OrganizationReleasesBaseEndpoint):
    owner = ApiOwner.COMMUNITY
    publish_status = {
        "GET": ApiPublishStatus.PRIVATE,
    }

    @extend_schema(
        operation_id="List an Organization's Release Timeseries Data",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.ENVIRONMENT,
            GlobalParams.STATS_PERIOD,
            GlobalParams.START,
            GlobalParams.END,
            ReleaseParams.QUERY,
            CursorQueryParam,
        ],
        responses={
            200: inline_sentry_response_serializer(
                "OrganizationReleaseTimeseriesResponse",
                list[OrganizationReleaseTimeseriesData],
            ),
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=ReleaseExamples.LIST_RELEASE_TIMESERIES,
    )
    def get(
        self, request: Request, organization: Organization
    ) -> Response[list[OrganizationReleaseTimeseriesData]]:
        """
        Return a minimal list of an organization's releases (version and date only),
        sorted by most recent. Intended for building release timeseries, such as
        plotting release markers on charts.
        """
        query = request.GET.get("query")

        try:
            filter_params = self.get_filter_params(request, organization, date_filter_optional=True)
        except NoProjects:
            return Response([])

        queryset = (
            Release.objects.filter(
                organization=organization, projects__id__in=filter_params["project_id"]
            )
            .annotate(
                date=F("date_added"),
            )
            .values("version", "date")
            .order_by("-date")
            .distinct()
        )

        queryset = add_date_filter_to_queryset(queryset, filter_params)
        queryset = add_environment_to_queryset(queryset, filter_params)
        if query:
            try:
                search_filters = parse_search_query(query)
                filter_params = _select_searched_environments(filter_params, search_filters)
                queryset = _filter_releases_by_query(
                    queryset, organization, query, search_filters, filter_params
                )
            except InvalidSearchQuery as e:
                raise BadRequest(detail=str(e))

        return self.paginate(
            request=request,
            queryset=queryset,
            paginator_cls=OffsetPaginator,
            on_results=lambda x: [
                {"version": release["version"], "date": serialize(release["date"])} for release in x
            ],
            default_per_page=1000,
            max_per_page=1000,
            max_limit=1000,
            order_by="-date",
        )


class ReleasesMergingOffsetPaginator(OffsetPaginator):
    """
    Copied from the default MergingOffsetPaginator. Modified with some release's specific flair.
    """

    def __init__(
        self,
        queryset: ReleaseQuerySet,
        data_load_func: Callable[..., list[object]],
        apply_to_queryset: Callable[[ReleaseQuerySet, list[object]], ReleaseQuerySet],
        project_ids: list[int],
        key_from_data: Callable[[object], object] | None = None,
        max_limit: int = MAX_LIMIT,
        on_results: Callable[[Sequence[Model]], Sequence[Model]] | None = None,
        data_count_func: Callable[[], int] | None = None,
        queryset_load_func: Callable[[ReleaseQuerySet, int, int, int], list[Release]] | None = None,
    ) -> None:
        super().__init__(queryset, max_limit=max_limit, on_results=on_results)
        self.release_queryset = queryset
        self.data_load_func = data_load_func
        self.apply_to_queryset = apply_to_queryset
        self.key_from_data = key_from_data or (lambda x: x)
        self.data_count_func = data_count_func
        self.queryset_load_func = queryset_load_func
        self.project_ids = project_ids

    def get_result(
        self,
        limit: int = 100,
        cursor: Any = None,
        count_hits: bool = False,
        known_hits: int | None = None,
        max_hits: int | None = None,
    ) -> CursorResult[Release]:
        if cursor is None:
            cursor = Cursor(0, 0, 0)

        limit = min(limit, self.max_limit)

        page = cursor.offset
        offset = cursor.offset * cursor.value
        limit = cursor.value or limit

        if self.max_offset is not None and offset >= self.max_offset:
            raise BadPaginationError("Pagination offset too large")
        if offset < 0:
            raise BadPaginationError("Pagination offset cannot be negative")

        primary_results = self.data_load_func(offset=offset, limit=self.max_limit + 1)

        # This is the reason we defined our own merging paginator. We need to look up the
        # project_id since it doesn't exist on the model. This was previously accomplished with a
        # join (and a distinct clause for other reasons) but it was horribly slow.
        queryset = self.apply_to_queryset(self.release_queryset, primary_results)
        releases = list(queryset)
        releases_projects = list(
            ReleaseProject.objects.filter(
                project_id__in=self.project_ids, release_id__in=[r.id for r in releases]
            ).values_list("release_id", "project_id")
        )

        rmap = {r.id: r for r in releases}
        mapping = {(pid, rmap[rid].version): rmap[rid] for rid, pid in releases_projects}

        results = []
        for row in primary_results:
            model = mapping.get(cast("tuple[int, str]", self.key_from_data(row)))
            if model is not None:
                results.append(model)

        if self.queryset_load_func and self.data_count_func and len(results) < limit:
            # If we hit the end of the results from the data load func, check whether there are
            # any additional results in the queryset_load_func, if one is provided.
            extra_limit = limit - len(results) + 1
            total_data_count = self.data_count_func()
            total_offset = offset + len(results)
            qs_offset = max(0, total_offset - total_data_count)
            qs_results = self.queryset_load_func(
                self.release_queryset, total_offset, qs_offset, extra_limit
            )
            results.extend(qs_results)
            has_more = len(qs_results) == extra_limit
        else:
            has_more = len(primary_results) > limit

        results = results[:limit]
        next_cursor = Cursor(limit, page + 1, False, has_more)
        prev_cursor = Cursor(limit, page - 1, True, page > 0)

        if self.on_results:
            results = cast("list[Release]", self.on_results(results))

        return CursorResult(results=results, next=next_cursor, prev=prev_cursor)
