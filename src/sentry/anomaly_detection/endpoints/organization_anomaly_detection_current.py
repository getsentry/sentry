from __future__ import annotations

from typing import TypedDict

from rest_framework.request import Request
from rest_framework.response import Response

from sentry import features
from sentry.anomaly_detection.checkpoint.codec import decode
from sentry.anomaly_detection.evaluation.organization import AnomalyDecision
from sentry.anomaly_detection.schedule import FEATURE
from sentry.anomaly_detection.state import get_state
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import OrganizationEndpoint
from sentry.api.exceptions import ResourceDoesNotExist
from sentry.models.organization import Organization


class CurrentEvidenceResponse(TypedDict):
    signal: str
    changeType: str
    metric: str
    dimensionValue: str | None
    startedAt: str
    actual: float | None
    expected: float | None
    confidence: float | None


class CurrentAnomalyResponse(TypedDict):
    groupKey: str
    projectId: str
    environment: str
    urgency: str
    detectedAt: str
    title: str
    evidence: CurrentEvidenceResponse


class CurrentAnomaliesResponse(TypedDict):
    evaluatedTo: str
    anomalies: list[CurrentAnomalyResponse]


@cell_silo_endpoint
class OrganizationAnomalyDetectionCurrentEndpoint(OrganizationEndpoint):
    """Currently open anomalies from the live evaluator state."""

    owner = ApiOwner.ISSUES
    publish_status = {"GET": ApiPublishStatus.PRIVATE}

    def get(self, request: Request, organization: Organization) -> Response:
        if not features.has(FEATURE, organization, actor=request.user):
            raise ResourceDoesNotExist

        state = get_state(organization.id)
        if state is None:
            return Response({"evaluatedTo": None, "anomalies": []})

        checkpoint = decode(state.checkpoint)
        if checkpoint is None:
            return Response({"evaluatedTo": None, "anomalies": []})

        accessible_project_ids = {p.id for p in self.get_projects(request, organization)}

        anomalies: list[CurrentAnomalyResponse] = []
        for decision in checkpoint.state.published.values():
            if decision.is_resolved:
                continue
            if decision.project_id not in accessible_project_ids:
                continue
            anomalies.append(_decision_response(decision))

        return Response(
            {
                "evaluatedTo": state.next_minute.isoformat(),
                "anomalies": anomalies,
            }
        )


def _decision_response(decision: AnomalyDecision) -> CurrentAnomalyResponse:
    evidence = decision.evidence
    return {
        "groupKey": decision.group_key,
        "projectId": str(decision.project_id),
        "environment": decision.env,
        "urgency": decision.urgency,
        "detectedAt": decision.timestamp.isoformat(),
        "title": decision.title,
        "evidence": {
            "signal": str(evidence["signal"]),
            "changeType": str(evidence["change_type"]),
            "metric": str(evidence["metric"]),
            "dimensionValue": evidence.get("dimension_value"),
            "startedAt": evidence["started_at"],
            "actual": evidence.get("actual"),
            "expected": evidence.get("expected"),
            "confidence": evidence.get("confidence"),
        },
    }
