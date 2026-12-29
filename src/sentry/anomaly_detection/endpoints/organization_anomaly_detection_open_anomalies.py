from __future__ import annotations

from datetime import datetime
from typing import TypedDict

from rest_framework.request import Request
from rest_framework.response import Response

from sentry import features
from sentry.anomaly_detection.checkpoint.codec import decode
from sentry.anomaly_detection.endpoints.responses import AnomalyResponse, evidence_response
from sentry.anomaly_detection.evaluation.organization import AnomalyDecision
from sentry.anomaly_detection.schedule import FEATURE
from sentry.anomaly_detection.state import get_state
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import OrganizationEndpoint
from sentry.api.exceptions import ResourceDoesNotExist
from sentry.api.paginator import SequencePaginator
from sentry.models.organization import Organization


class OpenAnomalyResponse(AnomalyResponse):
    title: str


class OpenAnomaliesResponse(TypedDict):
    evaluatedTo: str | None
    anomalies: list[OpenAnomalyResponse]


@cell_silo_endpoint
class OrganizationAnomalyDetectionOpenAnomaliesEndpoint(OrganizationEndpoint):
    """Currently open anomalies from the live evaluator state."""

    owner = ApiOwner.ISSUES
    publish_status = {"GET": ApiPublishStatus.PRIVATE}

    def get(self, request: Request, organization: Organization) -> Response:
        if not features.has(FEATURE, organization, actor=request.user):
            raise ResourceDoesNotExist

        state = get_state(organization.id)
        checkpoint = decode(state.checkpoint) if state is not None else None
        evaluated_to = state.next_minute.isoformat() if state and checkpoint else None

        open_decisions: dict[str, AnomalyDecision] = {}
        if checkpoint is not None:
            # The default is only projects the user is a member of.
            projects = self.get_projects(request, organization, include_all_accessible=True)
            accessible_project_ids = {project.id for project in projects}
            open_decisions = {
                key: decision
                for key, decision in checkpoint.state.published.items()
                if not decision.is_resolved and decision.project_id in accessible_project_ids
            }

        def on_results(keys: list[str]) -> OpenAnomaliesResponse:
            return {
                "evaluatedTo": evaluated_to,
                "anomalies": [_decision_response(open_decisions[key]) for key in keys],
            }

        # Newest change first; keys break ties so equal start minutes still sort.
        return self.paginate(
            request=request,
            paginator=SequencePaginator(
                [(_started_at_ms(decision), key) for key, decision in open_decisions.items()],
                reverse=True,
            ),
            on_results=on_results,
            default_per_page=100,
        )


def _started_at_ms(decision: AnomalyDecision) -> int:
    return int(datetime.fromisoformat(decision.evidence["started_at"]).timestamp() * 1000)


def _decision_response(decision: AnomalyDecision) -> OpenAnomalyResponse:
    return {
        "groupKey": decision.group_key,
        "projectId": str(decision.project_id),
        "environment": decision.env,
        "urgency": decision.urgency,
        "detectedAt": decision.timestamp.isoformat(),
        "title": decision.title,
        "evidence": evidence_response(decision.evidence),
    }
