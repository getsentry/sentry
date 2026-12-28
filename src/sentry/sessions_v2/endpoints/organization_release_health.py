from __future__ import annotations

from typing import TypedDict

from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.base import cell_silo_endpoint
from sentry.api.bases import NoProjects
from sentry.api.paginator import ChainPaginator
from sentry.api.utils import handle_query_errors
from sentry.apidocs.response_types import as_validation_errors
from sentry.models.organization import Organization
from sentry.search.eap.constants import VALID_GRANULARITIES
from sentry.sessions_v2.endpoints.organization_sessions import (
    _SessionsEndpointBase,
    has_sessions_v2,
)
from sentry.sessions_v2.release_health import (
    MAX_RELEASES,
    AdoptionPoint,
    ReleaseHealthRow,
    fetch_release_adoption,
    fetch_release_health,
)
from sentry.sessions_v2.users import activity_granularity


class ReleaseHealthQuery(TypedDict):
    releases: list[str]
    compare: bool


class ReleaseHealthSerializer(serializers.Serializer[ReleaseHealthQuery]):
    release = serializers.ListField(
        child=serializers.CharField(max_length=250),
        min_length=1,
        max_length=MAX_RELEASES,
        source="releases",
    )
    compare = serializers.BooleanField(required=False, default=True)


class ReleaseAdoptionQuery(TypedDict):
    release: str
    interval: int | None


class ReleaseAdoptionSerializer(serializers.Serializer[ReleaseAdoptionQuery]):
    release = serializers.CharField(max_length=250)
    interval = serializers.ChoiceField(
        choices=sorted(VALID_GRANULARITIES), required=False, allow_null=True, default=None
    )


class ReleaseAdoptionResponse(TypedDict):
    interval: int
    series: list[AdoptionPoint]


@cell_silo_endpoint
class OrganizationReleaseHealthV2Endpoint(_SessionsEndpointBase):
    def get(self, request: Request, organization: Organization) -> Response:
        """Health of each `release` (repeat it for several) in each selected project, from the
        session rows: sessions, users, healthy and crash-free rates of sessions and users, every
        health marker's rate and every binary classifier's hit rate. Unless `compare=0`, each
        row also carries the same numbers for the release before it in the project, read over
        the same range."""
        if not has_sessions_v2(organization, request):
            return Response(status=404)
        serializer = ReleaseHealthSerializer(
            data={
                "release": request.GET.getlist("release"),
                "compare": request.GET.get("compare", "1"),
            }
        )
        if not serializer.is_valid():
            return Response(as_validation_errors(serializer), status=400)
        try:
            snuba_params = self.get_snuba_params(request, organization)
        except NoProjects:
            return self.paginate(request=request, paginator=ChainPaginator([]))
        with handle_query_errors():
            rows: list[ReleaseHealthRow] = fetch_release_health(
                snuba_params,
                serializer.validated_data["releases"],
                serializer.validated_data["compare"],
            )
        # One row per release and project: at most MAX_RELEASES per selected project.
        return self.paginate(
            request=request,
            paginator=ChainPaginator([rows]),
            default_per_page=MAX_RELEASES,
            max_per_page=MAX_RELEASES,
        )


@cell_silo_endpoint
class OrganizationReleaseAdoptionV2Endpoint(_SessionsEndpointBase):
    def get(self, request: Request, organization: Organization) -> Response:
        """The `release`'s sessions and users over time, and its share of the selected projects'
        sessions in each bucket (`interval` seconds; chosen from the range when left out)."""
        if not has_sessions_v2(organization, request):
            return Response(status=404)
        serializer = ReleaseAdoptionSerializer(
            data={
                "release": request.GET.get("release", ""),
                "interval": request.GET.get("interval") or None,
            }
        )
        if not serializer.is_valid():
            return Response(as_validation_errors(serializer), status=400)
        try:
            snuba_params = self.get_snuba_params(request, organization)
        except NoProjects:
            return Response(status=404)
        granularity = serializer.validated_data["interval"] or activity_granularity(
            snuba_params, 48
        )
        with handle_query_errors():
            series = fetch_release_adoption(
                snuba_params, serializer.validated_data["release"], int(granularity)
            )
        response: ReleaseAdoptionResponse = {"interval": int(granularity), "series": series}
        return Response(response)
