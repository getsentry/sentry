from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Literal, TypedDict, assert_never
from uuid import UUID

from pydantic import BaseModel, ValidationError

from sentry.anomaly_detection.contracts import ChangeType, Metric, Signal
from sentry.api.serializers.rest_framework.base import convert_dict_key_case, snake_to_camel_case
from sentry.investigations.services.actor_access import resolve_investigation_service_account
from sentry.investigations.services.workflow_client import start_workflow_run
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.notebooks.models import Notebook, NotebookSourceType
from sentry.notebooks.services.notebooks import (
    NotebookValidationError,
    create_notebook,
    get_or_create_source_notebook,
)
from sentry.seer.anomaly_context.context import get_anomaly_context
from sentry.viewer_context import Actor, ActorId, ActorType, ViewerContext, viewer_context_scope
from sentry.workflow_engine.models import Detector
from sentry.workflow_engine.types import DetectorType

if TYPE_CHECKING:
    from sentry.anomaly_detection.evaluation.organization import AnomalyEvidence

logger = logging.getLogger(__name__)


class AnomalyInput(TypedDict):
    """The anomaly Seer's verification workflow investigates."""

    type: Literal["anomaly"]
    detectorId: int
    projectIds: list[int]
    environment: str  # Empty means events with no environment, never all environments.
    groupKey: str
    urgency: str
    detectedAt: str  # ISO 8601, UTC: the start of the minute the detector fired in.
    evidence: AnomalyEvidence


def start_detector_investigation_workflow(
    *,
    organization: Organization,
    service_account_id: int,
    project: Project,
    workflow: str,
    input: AnomalyInput,
    request_id: str,
) -> bool:
    """Start Seer's `workflow` for one detector trigger, as the detector's service account.

    `request_id` is the trigger's occurrence UUID, so Seer answers a repeated call (task
    retries, redelivery) with the run it already started. Returns False when Seer rejects
    the run, and raises when a retry could succeed.
    """
    access = resolve_investigation_service_account(
        organization=organization, account_id=service_account_id, project_ids=[project.id]
    )
    viewer = ViewerContext(
        organization_id=organization.id,
        actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=service_account_id),
    )
    with viewer_context_scope(viewer):
        context = get_anomaly_context(
            organization=organization,
            project=project,
            access=access,
            environment=input["environment"],
            evidence=input["evidence"],
        )
        sent: dict[str, Any] = {
            **input,
            "evidence": convert_dict_key_case(input["evidence"], snake_to_camel_case),
        }
        if context is not None:
            sent["anomalyContext"] = convert_dict_key_case(context, snake_to_camel_case)
        response = start_workflow_run(
            {"workflow": workflow, "requestId": request_id, "input": sent}
        )
    if response.status_code >= 500 or response.status_code in (408, 429):
        raise RuntimeError(f"Seer returned {response.status_code}")
    if response.status_code >= 400:
        logger.warning(
            "investigations.detector_workflow.rejected",
            extra={
                "workflow": workflow,
                "status": response.status_code,
                "detail": str(response.data)[:1000],
            },
        )
        return False
    return True


class WorkflowAnomalyEvidence(BaseModel):
    signal: Signal
    change_type: ChangeType
    metric: Metric
    dimension_value: str | None = None


class WorkflowAnomaly(BaseModel):
    """The anomaly in a workflow run's input, as Seer saved it (snake_case)."""

    type: Literal["anomaly"]
    detector_id: int
    project_ids: list[int]
    environment: str
    evidence: WorkflowAnomalyEvidence


def workflow_anomaly(workflow_input: dict[str, Any]) -> WorkflowAnomaly | None:
    """The run's anomaly, or None when the run isn't for one."""
    if workflow_input.get("type") != "anomaly":
        return None
    try:
        return WorkflowAnomaly.parse_obj(workflow_input)
    except ValidationError as exc:
        logger.warning("investigations.anomaly_input.invalid", extra={"errors": exc.errors()})
        raise NotebookValidationError({"input": "Invalid anomaly."}) from exc


def get_or_create_anomaly_notebook(
    *,
    organization: Organization,
    anomaly: WorkflowAnomaly,
    request_id: UUID,
    creator: ActorId,
) -> tuple[Notebook, bool]:
    """The detector notebook for one anomaly run. The bool is True when it was created."""
    if not Detector.objects.filter(
        id=anomaly.detector_id,
        type=DetectorType.ANOMALY_DETECTION,
        project__organization_id=organization.id,
        project_id__in=anomaly.project_ids,
    ).exists():
        raise NotebookValidationError({"source": "Unknown detector."})
    source_key = request_id.hex
    return get_or_create_source_notebook(
        organization=organization,
        source_key=source_key,
        create=lambda revision: create_notebook(
            organization=organization,
            created_by_id=creator.id if creator.type == ActorType.USER else None,
            created_by_service_account_id=creator.id
            if creator.type == ActorType.SERVICE_ACCOUNT
            else None,
            title=anomaly_investigation_title(anomaly),
            source_type=NotebookSourceType.DETECTOR,
            source_key=source_key,
            source={
                "type": NotebookSourceType.DETECTOR,
                "ref": {"detectorId": anomaly.detector_id, "occurrenceId": source_key},
                # Only the parsed fields: Seer's input can carry other projects' changes.
                "snapshot": anomaly.dict(),
            },
            source_revision=revision,
            project_ids=anomaly.project_ids,
            filters={},
        ),
    )


def anomaly_investigation_title(anomaly: WorkflowAnomaly) -> str:
    """Placeholder title until Seer names the notebook, e.g. "Investigating p95 slowdown on
    SELECT ... FROM users (production)". No values: the evidence doesn't give their units.
    """
    evidence = anomaly.evidence
    words = [
        "Investigating",
        _anomaly_subject(evidence.signal, evidence.metric),
        _anomaly_change(evidence.change_type),
    ]
    if evidence.dimension_value:
        words.append("on")
        # New issues are sliced by issue ID, which alone reads as a bare number.
        if evidence.signal == Signal.NEW_ISSUE:
            words.append("issue")
        words.append(_shorten(evidence.dimension_value))
    if anomaly.environment:
        words.append(f"({anomaly.environment})")
    return " ".join(words)


_TITLE_DIMENSION_CHARS = 80


def _anomaly_subject(signal: Signal, metric: Metric) -> str:
    match metric:
        case Metric.P95_DURATION:
            return "p95"
        case Metric.FAILURE_RATE | Metric.FAILED_PER_REQUEST:
            return "failure rate"
        case Metric.ERRORS_PER_REQUEST:
            return "error rate"
        case Metric.COUNT_UNIQUE_USER:
            return "affected users"
        case Metric.COST:
            return "cost"
        case Metric.COUNT | Metric.COUNT_SAMPLE:
            pass
        case _:
            assert_never(metric)
    match signal:
        case Signal.ERRORS | Signal.ERRORS_BY_RELEASE | Signal.ERROR_RATE | Signal.NEW_ISSUE:
            return "errors"
        case Signal.REQUESTS | Signal.ENDPOINTS:
            return "requests"
        case Signal.FAILED_REQUESTS | Signal.FAILED_RATE:
            return "failed requests"
        case Signal.OUTBOUND_DB:
            return "queries"
        case Signal.OUTBOUND_HTTP:
            return "outbound requests"
        case Signal.AI_CALLS | Signal.AI_MODELS:
            return "AI calls"
        case Signal.AI_TOOLS:
            return "tool calls"
        case _:
            assert_never(signal)


def _anomaly_change(change_type: ChangeType) -> str:
    match change_type:
        case ChangeType.SPIKE:
            return "spike"
        case ChangeType.DROP:
            return "drop"
        case ChangeType.SLOWDOWN:
            return "slowdown"
        case ChangeType.CHANGE_POINT:
            return "shift"
        case ChangeType.FLAG_REGRESSION:
            return "flag regression"
        case ChangeType.NEW_FAILURE_MODE:
            return "new failure"
        case ChangeType.SILENCE:
            return "went silent"
        case _:
            assert_never(change_type)


def _shorten(text: str) -> str:
    if len(text) <= _TITLE_DIMENSION_CHARS:
        return text
    return text[: _TITLE_DIMENSION_CHARS - 1] + "…"
