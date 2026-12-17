from typing import Annotated, Any, TypedDict

from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases import OrganizationEndpoint
from sentry.api.bases.organization import OrganizationDetectorPermission
from sentry.api.exceptions import ResourceDoesNotExist
from sentry.apidocs.constants import (
    RESPONSE_BAD_REQUEST,
    RESPONSE_FORBIDDEN,
    RESPONSE_NOT_FOUND,
    RESPONSE_UNAUTHORIZED,
)
from sentry.apidocs.descriptions import ApiDescription
from sentry.apidocs.parameters import GlobalParams
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.models.organization import Organization
from sentry.monitors.models import Monitor, get_detector_for_monitor


class MonitorDetectorValidator(serializers.Serializer[Any]):
    project = serializers.CharField()
    monitor_slug = serializers.CharField()


class MonitorDetectorResponse(TypedDict):
    detectorId: Annotated[str, ApiDescription("ID of the monitor's detector")]
    monitorSlug: Annotated[str, ApiDescription("Slug of the monitor")]
    projectSlug: Annotated[str, ApiDescription("Slug of the monitor's project")]


@cell_silo_endpoint
class OrganizationMonitorDetectorIndexEndpoint(OrganizationEndpoint):
    # Only used by the legacy cron page redirects in
    # static/app/views/alerts/workflowEngineRedirects.tsx. Delete it when those redirects go.
    publish_status = {
        "GET": ApiPublishStatus.PRIVATE,
    }
    owner = ApiOwner.CRONS
    permission_classes = (OrganizationDetectorPermission,)

    @extend_schema(
        operation_id="Fetch the Detector for a Cron Monitor",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            MonitorDetectorValidator,
        ],
        responses={
            200: inline_sentry_response_serializer("MonitorDetector", MonitorDetectorResponse),
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
    )
    def get(self, request: Request, organization: Organization) -> Response:
        """
        Returns the detector ID of the cron monitor with the given project and slug.
        """
        validator = MonitorDetectorValidator(data=request.query_params)
        validator.is_valid(raise_exception=True)
        monitor_slug = validator.validated_data["monitor_slug"]

        # get_projects reads the project ID or slug from the `project` query param.
        try:
            projects = self.get_projects(request, organization, include_all_accessible=True)
        except PermissionDenied:
            raise ResourceDoesNotExist
        if len(projects) != 1:
            raise ResourceDoesNotExist
        project = projects[0]

        try:
            monitor = Monitor.objects.get(
                organization_id=organization.id, project_id=project.id, slug=monitor_slug
            )
        except Monitor.DoesNotExist:
            raise ResourceDoesNotExist

        detector = get_detector_for_monitor(monitor)
        if detector is None:
            raise ResourceDoesNotExist

        response: MonitorDetectorResponse = {
            "detectorId": str(detector.id),
            "monitorSlug": monitor.slug,
            "projectSlug": project.slug,
        }
        return Response(response)
