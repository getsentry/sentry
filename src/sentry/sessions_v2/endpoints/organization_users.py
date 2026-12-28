from __future__ import annotations

from collections.abc import Sequence

from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.base import cell_silo_endpoint
from sentry.api.bases import NoProjects
from sentry.api.paginator import ChainPaginator, GenericOffsetPaginator
from sentry.api.utils import handle_query_errors
from sentry.apidocs.response_types import as_validation_errors
from sentry.models.organization import Organization
from sentry.sessions_v2.endpoints.organization_sessions import (
    _SessionsEndpointBase,
    has_sessions_v2,
)
from sentry.sessions_v2.users import (
    DEFAULT_USER_SORT,
    USER_SORTS,
    UserClassifiers,
    UserDetail,
    UserListRow,
    UserSort,
    UserStats,
    fetch_user,
    fetch_user_classifiers,
    fetch_user_stats,
    fetch_user_timeline,
    fetch_users,
)


class UserListSerializer(serializers.Serializer[dict[str, str]]):
    query = serializers.CharField(required=False, allow_blank=True, default="", max_length=4000)
    sort = serializers.ChoiceField(choices=list(USER_SORTS), default=DEFAULT_USER_SORT)


class UserStatsSerializer(serializers.Serializer[dict[str, str | int | None]]):
    query = serializers.CharField(required=False, allow_blank=True, default="", max_length=4000)
    interval = serializers.IntegerField(required=False, allow_null=True, default=None, min_value=60)


@cell_silo_endpoint
class OrganizationSessionUsersEndpoint(_SessionsEndpointBase):
    def get(self, request: Request, organization: Organization) -> Response:
        """Users with sessions in range, with their numbers, latest attributes, the health
        markers their sessions tripped and their activity.

        `query` is the Users search: session attributes (`release:1.0`, `os.name:Windows`),
        per-user counts (`sessions:>5`, `crashed:>0`, `errors:>3`), error attributes that keep
        users with a matching event (`error.type:TypeError`, `level:fatal`), identity
        (`user.email:a@b.com`, a whole email or IP typed) and free text. `sort` is one of
        `affected` (the default: crashed, then unhealthy, then last seen), `lastSeen`,
        `firstSeen`, `sessions`, `errors`, `unhealthy` and `crashed`, all descending.
        """
        if not has_sessions_v2(organization, request):
            return Response(status=404)
        serializer = UserListSerializer(
            data={
                "query": request.GET.get("query", ""),
                "sort": request.GET.get("sort", DEFAULT_USER_SORT),
            }
        )
        if not serializer.is_valid():
            return Response(as_validation_errors(serializer), status=400)
        try:
            snuba_params = self.get_snuba_params(request, organization)
        except NoProjects:
            return self.paginate(request=request, paginator=ChainPaginator([]))
        query = serializer.validated_data["query"]
        sort: UserSort = serializer.validated_data["sort"]

        def data_fn(offset: int, limit: int) -> Sequence[UserListRow]:
            return fetch_users(snuba_params, query, sort, offset, limit)

        with handle_query_errors():
            return self.paginate(
                request=request,
                paginator=GenericOffsetPaginator(data_fn=data_fn),
                default_per_page=25,
                max_per_page=100,
            )


@cell_silo_endpoint
class OrganizationSessionUsersStatsEndpoint(_SessionsEndpointBase):
    def get(self, request: Request, organization: Organization) -> Response:
        """Who the users matching `query` are: how many, new and returning, affected by errors
        and crashes, active now, over time (`interval` seconds a bucket) and by release."""
        if not has_sessions_v2(organization, request):
            return Response(status=404)
        serializer = UserStatsSerializer(
            data={
                "query": request.GET.get("query", ""),
                "interval": request.GET.get("interval") or None,
            }
        )
        if not serializer.is_valid():
            return Response(as_validation_errors(serializer), status=400)
        try:
            snuba_params = self.get_snuba_params(request, organization)
        except NoProjects:
            return Response(status=404)
        with handle_query_errors():
            stats: UserStats = fetch_user_stats(
                snuba_params,
                serializer.validated_data["query"],
                serializer.validated_data["interval"],
            )
        return Response(stats)


@cell_silo_endpoint
class OrganizationSessionUserDetailsEndpoint(_SessionsEndpointBase):
    def get(self, request: Request, organization: Organization, user_id: str) -> Response:
        """One user: their numbers, who they are (the latest value of each attribute), their
        activity, the issues they hit and the health markers their sessions tripped."""
        if not has_sessions_v2(organization, request):
            return Response(status=404)
        try:
            snuba_params = self.get_snuba_params(request, organization)
        except NoProjects:
            return Response(status=404)
        with handle_query_errors():
            user: UserDetail | None = fetch_user(snuba_params, user_id)
        if user is None:
            return Response(status=404)
        return Response(user)


@cell_silo_endpoint
class OrganizationSessionUserTimelineEndpoint(_SessionsEndpointBase):
    def get(self, request: Request, organization: Organization, user_id: str) -> Response:
        """Everything that happened to a user, newest first: sessions, errors, feedback, and
        flags whose value changed between their sessions."""
        if not has_sessions_v2(organization, request):
            return Response(status=404)
        try:
            snuba_params = self.get_snuba_params(request, organization)
        except NoProjects:
            return Response({"entries": []})
        with handle_query_errors():
            # An object, not a list: lists from endpoints must be paginated, and the timeline
            # is one capped page.
            return Response({"entries": fetch_user_timeline(snuba_params, user_id)})


@cell_silo_endpoint
class OrganizationSessionUserClassifiersEndpoint(_SessionsEndpointBase):
    def get(self, request: Request, organization: Organization, user_id: str) -> Response:
        """A user's classifier history across their sessions: each verdict, newest first, with
        its evidence, and per classifier how many of their sessions it looked at and matched."""
        if not has_sessions_v2(organization, request):
            return Response(status=404)
        try:
            snuba_params = self.get_snuba_params(request, organization)
        except NoProjects:
            return Response({"summary": [], "verdicts": [], "models": []})
        with handle_query_errors():
            # One capped page, like the timeline.
            history: UserClassifiers = fetch_user_classifiers(snuba_params, user_id)
        return Response(history)
