from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Literal, NotRequired, TypedDict, assert_never
from uuid import UUID

from django.db import router, transaction

from sentry.anomaly_detection.contracts import ChangeType, Metric, Signal
from sentry.investigations.services.actor_access import resolve_investigation_service_account
from sentry.investigations.services.workflow_client import start_workflow_run
from sentry.models.organization import Organization
from sentry.notebooks.models import Notebook, NotebookSourceType, NotebookWorkflowRun
from sentry.notebooks.services.notebooks import create_notebook, get_or_create_source_notebook
from sentry.viewer_context import viewer_context_scope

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
    notebookId: NotRequired[str]


def start_detector_investigation_workflow(
    *,
    organization: Organization,
    service_account_id: int,
    project_ids: list[int],
    workflow: str,
    input: AnomalyInput,
    request_id: str,
    final_attempt: bool = False,
) -> bool:
    """Start Seer's `workflow` for one detector trigger, as the detector's service account.

    `request_id` is the trigger's occurrence UUID, so Seer answers a repeated call (task
    retries, redelivery) with the run it already started. Returns False when Seer rejects
    the run, and raises when a retry could succeed. On the `final_attempt` a notebook Seer
    never bound is deleted before raising.
    """
    viewer = resolve_investigation_service_account(
        organization=organization, account_id=service_account_id, project_ids=project_ids
    )
    # Detectors send hex; the run's request ID is hyphenated.
    source_key = str(UUID(request_id))
    notebook, _ = get_or_create_source_notebook(
        organization=organization,
        source_key=source_key,
        create=lambda revision: create_notebook(
            organization=organization,
            created_by_id=None,
            created_by_service_account_id=service_account_id,
            title=anomaly_investigation_title(input),
            source_type=NotebookSourceType.DETECTOR,
            source_key=source_key,
            source={
                "type": NotebookSourceType.DETECTOR,
                "ref": {"detectorId": input["detectorId"], "occurrenceId": source_key},
                "snapshot": dict(input),
            },
            source_revision=revision,
            project_ids=project_ids,
            filters={},
        ),
    )
    input = {**input, "notebookId": str(notebook.id)}
    with viewer_context_scope(viewer):
        response = start_workflow_run(
            {"workflow": workflow, "requestId": request_id, "input": input}
        )
    if response.status_code >= 500 or response.status_code in (408, 429):
        if final_attempt:
            _delete_unbound_notebook(notebook)
        raise RuntimeError(f"Seer returned {response.status_code}")
    if response.status_code >= 400:
        _delete_unbound_notebook(notebook)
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


def anomaly_investigation_title(input: AnomalyInput) -> str:
    """Placeholder title until Seer names the notebook, e.g. "Investigating p95 slowdown on
    SELECT ... FROM users (production)". No values: the evidence doesn't give their units.
    """
    evidence = input["evidence"]
    signal = Signal(evidence["signal"])
    subject = _anomaly_subject(signal, Metric(evidence["metric"]))
    change = _anomaly_change(ChangeType(evidence["change_type"]))
    words = ["Investigating", subject, change]
    if dimension := evidence.get("dimension_value"):
        words.append("on")
        # New issues are sliced by issue ID, which alone reads as a bare number.
        if signal == Signal.NEW_ISSUE:
            words.append("issue")
        words.append(_shorten(dimension))
    if input["environment"]:
        words.append(f"({input['environment']})")
    return " ".join(words)


_TITLE_DIMENSION_CHARS = 80


def _delete_unbound_notebook(notebook: Notebook) -> None:
    """Nothing will ever write to a notebook Seer never bound."""
    # Binding a run locks the notebook too, so a run can't bind between check and delete.
    with transaction.atomic(using=router.db_for_write(Notebook)):
        locked = Notebook.objects.select_for_update().filter(pk=notebook.pk).get_or_none()
        if locked and not NotebookWorkflowRun.objects.filter(notebook=locked).exists():
            locked.delete()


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
