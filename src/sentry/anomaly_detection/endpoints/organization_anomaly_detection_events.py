from __future__ import annotations

from datetime import timedelta
from typing import Any, TypedDict

from django.db.models import Q
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from sentry import features
from sentry.anomaly_detection.schedule import FEATURE
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import OrganizationEndpoint
from sentry.api.exceptions import ResourceDoesNotExist
from sentry.api.paginator import DateTimePaginator
from sentry.api.utils import get_date_range_from_stats_period
from sentry.models.organization import Organization
from sentry.workflow_engine.models.anomaly_detection_event import (
    AnomalyDetectionEvent,
    AnomalyEventStatus,
)


class EventsQuerySerializer(serializers.Serializer[dict[str, Any]]):
    status = serializers.ChoiceField(choices=AnomalyEventStatus.values, required=False)


class EventResponse(TypedDict):
    id: str
    groupKey: str
    projectId: str
    environment: str
    status: str
    reason: str | None
    urgency: str | None
    title: str
    signal: str
    metric: str
    dimensionValue: str | None
    changeType: str
    actual: float | None
    expected: float | None
    startedAt: str
    detectedAt: str
    resolvedAt: str | None


@cell_silo_endpoint
class OrganizationAnomalyDetectionEventsEndpoint(OrganizationEndpoint):
    """Anomalies the detector found, newest first: ongoing, resolved, and ruled out.

    Ruled out changes were detected but rejected by the evaluator, so no investigation was
    started for them. Send `status` to list one kind, and read the total from `X-Hits`.
    """

    owner = ApiOwner.ISSUES
    publish_status = {"GET": ApiPublishStatus.PRIVATE}

    @extend_schema(parameters=[EventsQuerySerializer])
    def get(self, request: Request, organization: Organization) -> Response:
        if not features.has(FEATURE, organization, actor=request.user):
            raise ResourceDoesNotExist
        query = EventsQuerySerializer(data=request.GET)
        query.is_valid(raise_exception=True)

        projects = self.get_projects(request, organization)
        events = AnomalyDetectionEvent.objects.filter(
            organization=organization, project__in=projects
        )
        status = query.validated_data.get("status")
        if status:
            events = events.filter(status=status)

        start, _ = get_date_range_from_stats_period(
            request.GET, optional=True, default_stats_period=timedelta(days=7)
        )
        if start is not None:
            # An ongoing anomaly belongs to every period it is still open in.
            events = events.filter(Q(started_at__gte=start) | Q(status=AnomalyEventStatus.OPEN))

        return self.paginate(
            request=request,
            queryset=events,
            order_by="-started_at",
            paginator_cls=DateTimePaginator,
            on_results=lambda results: [_serialize(event) for event in results],
            count_hits=True,
            default_per_page=50,
        )


def _serialize(event: AnomalyDetectionEvent) -> EventResponse:
    return {
        "id": str(event.id),
        "groupKey": event.group_key,
        "projectId": str(event.project_id),
        "environment": event.environment,
        "status": event.status,
        "reason": event.reason,
        "urgency": event.urgency,
        "title": event.title,
        "signal": event.signal,
        "metric": event.metric,
        "dimensionValue": event.dimension_value or None,
        "changeType": event.change_type,
        "actual": event.actual,
        "expected": event.expected,
        "startedAt": event.started_at.isoformat(),
        "detectedAt": event.detected_at.isoformat(),
        "resolvedAt": event.resolved_at.isoformat() if event.resolved_at else None,
    }
