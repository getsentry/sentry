from __future__ import annotations

from typing import Any, NotRequired, TypedDict
from uuid import UUID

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
from sentry.investigations.models import WorkflowNodeRun, WorkflowRun
from sentry.models.organization import Organization
from sentry.notebooks.models import Notebook, NotebookSourceType
from sentry.workflow_engine.models import Detector, DetectorState
from sentry.workflow_engine.types import DetectorType

# The output schema of the workflow nodes that judge a hypothesis.
JUDGMENT_SCHEMA = "HypothesisJudgmentArtifact"


class DetectionQuerySerializer(serializers.Serializer[dict[str, Any]]):
    investigationId = serializers.IntegerField()


class EvidenceResponse(TypedDict):
    signal: str | None
    changeType: str | None
    metric: str | None
    dimensionValue: str | None
    startedAt: str | None
    actual: float | None
    expected: float | None
    confidence: float | None


class JudgmentResponse(TypedDict):
    statement: str | None
    verdict: str | None
    confidence: float | None


class InvestigationResponse(TypedDict):
    id: str
    title: str
    runId: str | None
    status: str | None
    createdAt: str
    judgments: list[JudgmentResponse]


class DetectionResponse(TypedDict):
    groupKey: str | None
    projectId: str
    detectorId: str
    environment: str
    urgency: str | None
    isOpen: bool | None
    detectedAt: str | None
    evidence: EvidenceResponse
    investigation: InvestigationResponse
    seriesQuery: NotRequired[dict[str, Any] | None]


@cell_silo_endpoint
class OrganizationAnomalyDetectionDetectionsEndpoint(OrganizationEndpoint):
    """The anomaly a detector investigation was opened for, with its detection evidence."""

    owner = ApiOwner.ISSUES
    publish_status = {"GET": ApiPublishStatus.PRIVATE}

    def get(self, request: Request, organization: Organization) -> Response:
        if not features.has(FEATURE, organization, actor=request.user):
            raise ResourceDoesNotExist
        query = DetectionQuerySerializer(data=request.GET)
        query.is_valid(raise_exception=True)
        notebook_id = query.validated_data["investigationId"]

        notebook = Notebook.objects.filter(
            id=notebook_id, organization=organization, source_type=NotebookSourceType.DETECTOR
        ).get_or_none()
        if notebook is None:
            raise ResourceDoesNotExist
        try:
            occurrence_id = UUID(notebook.source_key or "")
        except ValueError:
            raise ResourceDoesNotExist

        # The run started for the trigger: its request ID is the trigger's occurrence ID, and
        # its input keeps the full anomaly (the notebook's snapshot keeps only a subset).
        run = WorkflowRun.objects.filter(
            organization=organization, request_id=occurrence_id
        ).get_or_none()
        anomaly = _anomaly_input(run, notebook)
        project_ids = anomaly.get("project_ids")
        detector_id = anomaly.get("detector_id")
        if (
            not isinstance(project_ids, list)
            or len(project_ids) != 1
            or not isinstance(detector_id, int)
        ):
            raise ResourceDoesNotExist
        # Raises PermissionDenied without access to the project.
        (project,) = self.get_projects(request, organization, project_ids={project_ids[0]})

        detector = Detector.objects.filter(
            id=detector_id, project=project, type=DetectorType.ANOMALY_DETECTION
        ).get_or_none()
        if detector is None:
            raise ResourceDoesNotExist

        group_key = anomaly.get("group_key")
        is_open: bool | None = None
        if isinstance(group_key, str):
            state = DetectorState.objects.filter(
                detector=detector, detector_group_key=group_key
            ).get_or_none()
            is_open = state.is_triggered if state else None

        evidence = anomaly.get("evidence")
        evidence = evidence if isinstance(evidence, dict) else {}
        body: DetectionResponse = {
            "groupKey": group_key if isinstance(group_key, str) else None,
            "projectId": str(project.id),
            "detectorId": str(detector.id),
            "environment": anomaly.get("environment") or "",
            "urgency": _str(anomaly.get("urgency")),
            "isOpen": is_open,
            "detectedAt": _str(anomaly.get("detected_at")),
            "evidence": {
                "signal": _str(evidence.get("signal")),
                "changeType": _str(evidence.get("change_type")),
                "metric": _str(evidence.get("metric")),
                "dimensionValue": _str(evidence.get("dimension_value")),
                "startedAt": _str(evidence.get("started_at")),
                "actual": _num(evidence.get("actual")),
                "expected": _num(evidence.get("expected")),
                "confidence": _num(evidence.get("confidence")),
            },
            "investigation": {
                "id": str(notebook.id),
                "title": notebook.title,
                "runId": str(run.uuid) if run else None,
                "status": _str(run.checkpoint.get("status")) if run else None,
                "createdAt": notebook.date_added.isoformat(),
                "judgments": _judgments(run) if run else [],
            },
            "seriesQuery": evidence.get("series")
            if isinstance(evidence.get("series"), dict)
            else None,
        }
        return Response(body)


def _anomaly_input(run: WorkflowRun | None, notebook: Notebook) -> dict[str, Any]:
    """The anomaly as Seer saved it (snake_case), falling back to the notebook's snapshot."""
    if run is not None:
        workflow_input = run.checkpoint.get("input")
        if isinstance(workflow_input, dict) and workflow_input.get("type") == "anomaly":
            return workflow_input
    snapshot = notebook.source.get("snapshot")
    return snapshot if isinstance(snapshot, dict) else {}


def _judgments(run: WorkflowRun) -> list[JudgmentResponse]:
    checkpoints = WorkflowNodeRun.objects.filter(
        run=run,
        checkpoint__status="succeeded",
        checkpoint__state__output_schema=JUDGMENT_SCHEMA,
    ).order_by("id")
    judgments: list[JudgmentResponse] = []
    for node in checkpoints:
        state = node.checkpoint.get("state") or {}
        output = state.get("output") or {}
        hypothesis = (state.get("input") or {}).get("hypothesis") or {}
        judgments.append(
            {
                "statement": _str(hypothesis.get("statement")),
                "verdict": _str(output.get("verdict")),
                "confidence": _num(output.get("confidence")),
            }
        )
    return judgments


def _str(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _num(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)
