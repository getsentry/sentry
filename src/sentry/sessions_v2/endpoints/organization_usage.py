from __future__ import annotations

from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.base import cell_silo_endpoint
from sentry.api.bases import NoProjects
from sentry.api.utils import handle_query_errors
from sentry.apidocs.response_types import as_validation_errors
from sentry.models.organization import Organization
from sentry.sessions_v2.endpoints.organization_sessions import (
    _SessionsEndpointBase,
    has_sessions_v2,
)
from sentry.sessions_v2.usage import UsageStats, fetch_usage


class UsageSerializer(serializers.Serializer[dict[str, str]]):
    query = serializers.CharField(required=False, allow_blank=True, default="", max_length=4000)


@cell_silo_endpoint
class OrganizationSessionUsageEndpoint(_SessionsEndpointBase):
    def get(self, request: Request, organization: Organization) -> Response:
        """How much the selected projects are used, from their sessions: active users per day
        with the rolling 7- and 30-day counts, new against returning users, stickiness, and
        weekly retention cohorts (did they come back the next week).

        `query` is a sessions search (`release:4.10.0`, `cli.invoked_by:human`). A user's
        first session is looked for as far back as session rows are kept (30 days).
        """
        if not has_sessions_v2(organization, request):
            return Response(status=404)
        serializer = UsageSerializer(data={"query": request.GET.get("query", "")})
        if not serializer.is_valid():
            return Response(as_validation_errors(serializer), status=400)
        try:
            snuba_params = self.get_snuba_params(request, organization)
        except NoProjects:
            return Response(status=404)
        with handle_query_errors():
            usage: UsageStats = fetch_usage(snuba_params, serializer.validated_data["query"])
        return Response(usage)
