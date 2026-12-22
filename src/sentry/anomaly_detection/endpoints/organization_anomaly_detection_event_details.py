from __future__ import annotations

from typing import Any
from uuid import uuid4

from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response

from sentry import features
from sentry.anomaly_detection.contracts import Metric, SeriesKey, Signal
from sentry.anomaly_detection.endpoints.organization_anomaly_detection_events import (
    _investigation_ids,
)
from sentry.anomaly_detection.inputs.measurements import series_query
from sentry.anomaly_detection.schedule import FEATURE
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import OrganizationEndpoint
from sentry.api.exceptions import ResourceDoesNotExist
from sentry.investigations.types import ANOMALY_INVESTIGATION_WORKFLOW
from sentry.models.organization import Organization
from sentry.workflow_engine.handlers.detector_outcome.seer_investigation import (
    SERVICE_ACCOUNT_CONFIG_KEY,
)
from sentry.workflow_engine.models import Detector
from sentry.workflow_engine.models.anomaly_detection_event import (
    AnomalyDetectionEvent,
    AnomalyEventStatus,
)
from sentry.workflow_engine.tasks.seer_investigation import create_detector_investigation
from sentry.workflow_engine.types import DetectorType


class _EventEndpoint(OrganizationEndpoint):
    owner = ApiOwner.ISSUES

    def get_event(
        self, request: Request, organization: Organization, event_id: int
    ) -> AnomalyDetectionEvent:
        if not features.has(FEATURE, organization, actor=request.user):
            raise ResourceDoesNotExist
        event = AnomalyDetectionEvent.objects.filter(
            organization=organization, id=event_id
        ).get_or_none()
        if event is None:
            raise ResourceDoesNotExist
        # Raises PermissionDenied without access to the project.
        self.get_projects(request, organization, project_ids={event.project_id})
        return event


def _detector(event: AnomalyDetectionEvent) -> Detector | None:
    return Detector.objects.filter(
        project_id=event.project_id, type=DetectorType.ANOMALY_DETECTION.value
    ).first()


@cell_silo_endpoint
class OrganizationAnomalyDetectionEventDetailsEndpoint(_EventEndpoint):
    """One detector event, in the shape of the investigation's anomaly."""

    publish_status = {"GET": ApiPublishStatus.PRIVATE}

    def get(self, request: Request, organization: Organization, event_id: int) -> Response:
        event = self.get_event(request, organization, event_id)
        detector = _detector(event)
        investigation_id = _investigation_ids(organization, {event.group_key}).get(event.group_key)
        series = series_query(
            SeriesKey(
                event.project_id,
                event.environment,
                Signal(event.signal),
                Metric(event.metric),
                event.dimension_value,
            )
        )
        body: dict[str, Any] = {
            "eventId": str(event.id),
            "status": event.status,
            "reason": event.reason,
            "title": event.title,
            "groupKey": event.group_key,
            "projectId": str(event.project_id),
            "detectorId": str(detector.id) if detector else "",
            "investigationId": str(investigation_id) if investigation_id else None,
            "environment": event.environment,
            "urgency": event.urgency,
            "isOpen": None
            if event.status == AnomalyEventStatus.RULED_OUT
            else (event.status == AnomalyEventStatus.OPEN),
            "detectedAt": event.detected_at.isoformat(),
            "evidence": {
                "signal": event.signal,
                "changeType": event.change_type,
                "metric": event.metric,
                "dimensionValue": event.dimension_value or None,
                "startedAt": event.started_at.isoformat(),
                "actual": event.actual,
                "expected": event.expected,
                "confidence": None,
            },
            "seriesQuery": dict(series),
        }
        return Response(body)


@cell_silo_endpoint
class OrganizationAnomalyDetectionEventInvestigateEndpoint(_EventEndpoint):
    """Start a Seer investigation for an event, such as one the evaluator ruled out."""

    publish_status = {"POST": ApiPublishStatus.PRIVATE}

    def post(self, request: Request, organization: Organization, event_id: int) -> Response:
        event = self.get_event(request, organization, event_id)
        if _investigation_ids(organization, {event.group_key}).get(event.group_key):
            return Response({"detail": "Already investigated"}, status=status.HTTP_409_CONFLICT)
        detector = _detector(event)
        service_account_id = detector.config.get(SERVICE_ACCOUNT_CONFIG_KEY) if detector else None
        if detector is None or service_account_id is None:
            return Response(
                {"detail": "No detector service account can start this investigation"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        series = series_query(
            SeriesKey(
                event.project_id,
                event.environment,
                Signal(event.signal),
                Metric(event.metric),
                event.dimension_value,
            )
        )
        evidence: dict[str, Any] = {
            "signal": event.signal,
            "change_type": event.change_type,
            "started_at": event.started_at.isoformat(),
            "metric": event.metric,
            "series": series,
        }
        if event.actual is not None:
            evidence["actual"] = event.actual
        if event.expected is not None:
            evidence["expected"] = event.expected
        if event.dimension_value:
            evidence["dimension_value"] = event.dimension_value
        create_detector_investigation.delay(
            detector_id=detector.id,
            detector_type=detector.type,
            service_account_id=service_account_id,
            investigation_workflow=ANOMALY_INVESTIGATION_WORKFLOW,
            source={
                "type": "anomaly",
                "detectorId": detector.id,
                "projectIds": [event.project_id],
                "environment": event.environment,
                "groupKey": event.group_key,
                "urgency": event.urgency or "low",
                "detectedAt": event.detected_at.isoformat(),
                "evidence": evidence,  # type: ignore[typeddict-item]
            },
            occurrence_id=str(uuid4()),
        )
        return Response({"detail": "Investigation requested"}, status=status.HTTP_202_ACCEPTED)
