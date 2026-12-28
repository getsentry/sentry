from __future__ import annotations

from typing import Any

from django.utils import timezone
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import OrganizationEndpoint
from sentry.api.paginator import OffsetPaginator
from sentry.api.serializers import serialize
from sentry.constants import ObjectStatus
from sentry.models.organization import Organization
from sentry.sessions_v2.endpoints.organization_sessions import has_sessions_v2
from sentry.sessions_v2.monitors import stored_slo_statuses
from sentry.workflow_engine.endpoints.serializers.detector_serializer import DetectorSerializer
from sentry.workflow_engine.models import Detector
from sentry.workflow_engine.types import DetectorType

# The SLOs a page shows at most.
MAX_SLOS = 50


@cell_silo_endpoint
class OrganizationSessionSlosEndpoint(OrganizationEndpoint):
    owner = ApiOwner.TELEMETRY_EXPERIENCE
    publish_status = {"GET": ApiPublishStatus.EXPERIMENTAL}

    def get(self, request: Request, organization: Organization) -> Response:
        """The session SLOs of the selected projects: each session health monitor of kind `slo`,
        with each cohort's attainment over the SLO window, the error budget spent and left, and
        its burn rate over 1 hour, 6 hours and 3 days.

        The status is the one the monitor task stored at its last run (`evaluatedAt`), so the
        page reads no sessions. An SLO not evaluated yet is evaluated once, here.

        An SLO whose marker is gone, or whose query no longer resolves, is returned with its
        `error` and no cohorts.
        """
        if not has_sessions_v2(organization, request):
            return Response(status=404)
        projects = self.get_projects(request, organization)
        queryset = Detector.objects.filter(
            project__in=projects,
            type=DetectorType.SESSION_HEALTH,
            status=ObjectStatus.ACTIVE,
            config__kind="slo",
        ).select_related("project__organization")
        now = timezone.now()

        def on_results(detectors: list[Detector]) -> list[dict[str, Any]]:
            serialized = serialize(detectors, request.user, serializer=DetectorSerializer())
            statuses = stored_slo_statuses(detectors, now)
            out = []
            for detector, monitor in zip(detectors, serialized):
                status = statuses[detector.id]
                out.append(
                    {
                        "monitor": monitor,
                        "cohorts": status["cohorts"],
                        "error": status["error"],
                        "evaluatedAt": status["evaluatedAt"],
                    }
                )
            return out

        return self.paginate(
            request=request,
            queryset=queryset,
            order_by=("name", "id"),
            paginator_cls=OffsetPaginator,
            on_results=on_results,
            default_per_page=MAX_SLOS,
            max_per_page=MAX_SLOS,
        )
