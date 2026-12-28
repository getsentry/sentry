from __future__ import annotations

from collections.abc import Sequence
from datetime import timedelta
from typing import TypedDict

from django.utils import timezone
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from sentry import features
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases import NoProjects, OrganizationEventsEndpointBase
from sentry.api.bases.organization import OrganizationTelemetryPermission
from sentry.api.paginator import ChainPaginator, GenericOffsetPaginator
from sentry.api.utils import handle_query_errors
from sentry.apidocs.response_types import as_validation_errors
from sentry.models.organization import Organization
from sentry.search.eap.occurrences.query_utils import build_escaped_term_filter
from sentry.search.events.types import SnubaParams
from sentry.sessions_v2.live import DEFAULT_WINDOW_MINUTES, WINDOW_MINUTES, fetch_live_sessions
from sentry.sessions_v2.query import (
    DEFAULT_SESSION_SORT,
    SESSION_SORTS,
    TELEMETRY_KINDS,
    SessionRow,
    SessionTelemetry,
    TelemetryKind,
    fetch_session_ids,
    fetch_session_telemetry,
    fetch_sessions,
    flag_keys_from_query,
    normalize_session_id,
)

SESSIONS_V2_FEATURE = "organizations:sessions-v2"
# EAP's standard retention; older ranges are read from downsampled storage.
MAX_RETENTION_DAYS = 30


def has_sessions_v2(organization: Organization, request: Request) -> bool:
    return features.has(SESSIONS_V2_FEATURE, organization, actor=request.user)


class SessionListQuery(TypedDict):
    query: str
    sort: str
    flags: list[str]


class SessionListSerializer(serializers.Serializer[SessionListQuery]):
    query = serializers.CharField(required=False, allow_blank=True, default="")
    sort = serializers.ChoiceField(
        choices=[sort for field in SESSION_SORTS for sort in (field, f"-{field}")],
        required=False,
        default=DEFAULT_SESSION_SORT,
    )
    # Flag keys to return the value of on each session, besides those in `query`.
    flag = serializers.ListField(
        child=serializers.CharField(max_length=200),
        required=False,
        default=list,
        max_length=20,
        source="flags",
    )


class SessionTelemetryQuery(TypedDict):
    kind: list[TelemetryKind]
    limit: int
    attributes: bool


class SessionTelemetrySerializer(serializers.Serializer[SessionTelemetryQuery]):
    kind = serializers.ListField(
        child=serializers.ChoiceField(choices=list(TELEMETRY_KINDS)),
        required=False,
        default=lambda: list(TELEMETRY_KINDS),
    )
    limit = serializers.IntegerField(required=False, default=1000, min_value=1, max_value=5000)
    attributes = serializers.BooleanField(required=False, default=False)


class LiveSessionsQuery(TypedDict):
    query: str
    window: int


class LiveSessionsSerializer(serializers.Serializer[LiveSessionsQuery]):
    query = serializers.CharField(required=False, allow_blank=True, default="")
    window = serializers.ChoiceField(
        choices=list(WINDOW_MINUTES), required=False, default=DEFAULT_WINDOW_MINUTES
    )


class _SessionsEndpointBase(OrganizationEventsEndpointBase):
    permission_classes = (OrganizationTelemetryPermission,)
    publish_status = {"GET": ApiPublishStatus.EXPERIMENTAL}
    owner = ApiOwner.TELEMETRY_EXPERIENCE

    def get_snuba_params(
        self,
        request: Request,
        organization: Organization,
        quantize_date_params: bool = True,
    ) -> SnubaParams:
        """The request's params, with the start clamped to EAP's standard retention.

        Snuba reads ranges that start before standard retention from downsampled storage,
        which keeps a fraction of the rows, and a list of sessions needs every row.
        """
        snuba_params = super().get_snuba_params(request, organization, quantize_date_params)
        earliest = timezone.now() - timedelta(days=MAX_RETENTION_DAYS)
        if snuba_params.start is not None and snuba_params.start < earliest:
            snuba_params.start = earliest
        return snuba_params

    def _list(self, request: Request, organization: Organization, base_query: str) -> Response:
        if not has_sessions_v2(organization, request):
            return Response(status=404)
        data = {
            "query": request.GET.get("query", ""),
            "sort": request.GET.get("sort", DEFAULT_SESSION_SORT),
            "flag": request.GET.getlist("flag"),
        }
        serializer = SessionListSerializer(data=data)
        if not serializer.is_valid():
            return Response(as_validation_errors(serializer), status=400)
        try:
            snuba_params = self.get_snuba_params(request, organization)
        except NoProjects:
            return self.paginate(request=request, paginator=ChainPaginator([]))
        validated = serializer.validated_data
        query = f"{base_query} {validated['query']}".strip()
        flag_keys = sorted({*validated["flags"], *flag_keys_from_query(query)})

        def data_fn(offset: int, limit: int) -> Sequence[SessionRow]:
            session_ids = fetch_session_ids(snuba_params, query, validated["sort"], offset, limit)
            return fetch_sessions(snuba_params, session_ids, flag_keys)

        with handle_query_errors():
            return self.paginate(
                request=request,
                paginator=GenericOffsetPaginator(data_fn=data_fn),
                default_per_page=25,
                max_per_page=100,
            )


@cell_silo_endpoint
class OrganizationSessionsV2Endpoint(_SessionsEndpointBase):
    def get(self, request: Request, organization: Organization) -> Response:
        """Sessions with their latest state, newest first.

        `query` is Sentry search syntax over session attributes (`session.status:crashed`,
        `user.id:cust-1`, `flags.new_checkout:true`, `release:1.0`). A session is returned
        when any of its rows matches. `sort` is one of `started`, `lastSeen`, `duration`,
        `errors`, with `-` for descending. `flag` (repeatable) adds that flag's value to
        each session.
        """
        return self._list(request, organization, "")


@cell_silo_endpoint
class OrganizationLiveSessionsEndpoint(_SessionsEndpointBase):
    def get(self, request: Request, organization: Organization) -> Response:
        """The sessions active right now: not ended, with an update in the last `window`
        minutes (1, 5, 15 or 30; 5 by default).

        Answers the counts of active sessions, active users and sessions erroring in the
        window, active sessions per minute over the last hour, the active sessions by project,
        release and environment, the newest 100 active sessions and the sessions that crashed
        in the last 15 minutes. `query` keeps the sessions with a row matching it. The date
        range is ignored: live is always now.
        """
        if not has_sessions_v2(organization, request):
            return Response(status=404)
        serializer = LiveSessionsSerializer(
            data={
                "query": request.GET.get("query", ""),
                "window": request.GET.get("window", DEFAULT_WINDOW_MINUTES),
            }
        )
        if not serializer.is_valid():
            return Response(as_validation_errors(serializer), status=400)
        try:
            snuba_params = self.get_snuba_params(request, organization)
        except NoProjects:
            return Response(status=404)
        validated = serializer.validated_data
        with handle_query_errors():
            live = fetch_live_sessions(
                snuba_params,
                timezone.now(),
                window_minutes=int(validated["window"]),
                query=validated["query"],
            )
        return Response(live)


@cell_silo_endpoint
class OrganizationUserSessionsEndpoint(_SessionsEndpointBase):
    def get(self, request: Request, organization: Organization, user_id: str) -> Response:
        """A user's sessions, newest first. Takes the same parameters as the sessions list."""
        return self._list(request, organization, build_escaped_term_filter("user.id", [user_id]))


@cell_silo_endpoint
class OrganizationSessionTelemetryEndpoint(_SessionsEndpointBase):
    def get(self, request: Request, organization: Organization, session_id: str) -> Response:
        """Every item carrying the session's id, oldest first: the session's own updates,
        spans, logs, metrics, errors and classifier results.

        `kind` (repeatable) narrows the item kinds. `limit` caps the items (1000 by default,
        at most 5000). `attributes=1` returns every attribute of every item.
        """
        if not has_sessions_v2(organization, request):
            return Response(status=404)
        normalized = normalize_session_id(session_id)
        if normalized is None:
            return Response({"detail": "Session ids are UUIDs."}, status=400)
        try:
            snuba_params = self.get_snuba_params(request, organization)
        except NoProjects:
            return Response(status=404)

        data = {
            "kind": request.GET.getlist("kind") or list(TELEMETRY_KINDS),
            "limit": request.GET.get("limit", 1000),
            "attributes": request.GET.get("attributes", False),
        }
        serializer = SessionTelemetrySerializer(data=data)
        if not serializer.is_valid():
            return Response(as_validation_errors(serializer), status=400)
        validated = serializer.validated_data

        with handle_query_errors():
            telemetry: SessionTelemetry = fetch_session_telemetry(
                snuba_params,
                normalized,
                kinds=validated["kind"],
                limit=validated["limit"],
                include_attributes=validated["attributes"],
            )
        if not telemetry["items"] and not any(telemetry["counts"].values()):
            return Response(status=404)
        return Response(telemetry)
