"""Start Seer's fast-step investigation workflow for an anomaly detection (ADv2) anomaly.

ADv2's detector calls `start_anomaly_investigation` for each anomaly it opens, in place of
`create_detector_investigation`. The task hands the anomaly to Seer's `adv2_fast_then_full`
workflow, which decides quickly whether it is real, alerts, and then runs the full
investigation.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from rest_framework.exceptions import PermissionDenied
from taskbroker_client.retry import Retry

from sentry import features
from sentry.anomaly_detection.contracts import Signal
from sentry.anomaly_detection.inputs.measurements import (
    FAILED_REQUESTS,
    REQUESTS,
    SPAN_SLICES,
)
from sentry.constants import ObjectStatus
from sentry.investigations.services.actor_access import resolve_investigation_service_account
from sentry.investigations.services.workflow_client import forward_workflow_request
from sentry.notebooks.services.notebooks import NotebookValidationError
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import seer_tasks
from sentry.utils import metrics
from sentry.viewer_context import viewer_context_scope
from sentry.workflow_engine.models import Detector

logger = logging.getLogger(__name__)

FEATURE = "organizations:seer-anomaly-fast-step"
WORKFLOW_NAME = "adv2_fast_then_full"

# What each ADv2 signal measures, as the monitor query the investigation reads it with:
# (dataset, aggregate, query). Span queries come from ADv2's own collection, so the
# investigation reads the same population the detector measured.
SIGNAL_QUERIES: Mapping[str, tuple[str, str, str]] = {
    Signal.ERRORS: ("events", "count()", "event.type:error"),
    Signal.ERRORS_BY_RELEASE: ("events", "count()", "event.type:error"),
    Signal.NEW_ISSUE: ("events", "count()", "event.type:error"),
    Signal.ERROR_RATE: ("events", "count()", "event.type:error"),
    Signal.REQUESTS: ("spans", "count()", REQUESTS.query),
    Signal.FAILED_REQUESTS: ("spans", "count()", FAILED_REQUESTS.query),
    # A rate of failed requests; the count of failures is what the investigation can query.
    Signal.FAILED_RATE: ("spans", "count()", FAILED_REQUESTS.query),
    **{signal.name: ("spans", "p95(span.duration)", signal.query) for signal in SPAN_SLICES},
}
_DEFAULT_QUERY = ("events", "count()", "")
_FALLING_CHANGES = frozenset({"drop", "silence"})


class SeerUnavailable(Exception):
    """Seer could not be reached or failed; the task retries."""


class SkipReason(StrEnum):
    DETECTOR_MISSING = "detector_missing"
    PROJECT_INACTIVE = "project_inactive"
    FEATURE_DISABLED = "feature_disabled"
    CREATOR_REJECTED = "creator_rejected"
    REJECTED = "rejected"


def _record(outcome: str, reason: str | None = None) -> None:
    metrics.incr(
        "seer.anomaly_investigation.start",
        tags={"outcome": outcome, "reason": reason or "none"},
        sample_rate=1.0,
    )


def _parse_time(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def build_workflow_input(
    *,
    detector_id: int,
    project_id: int,
    project_slug: str,
    title: str,
    subtitle: str,
    evidence: Mapping[str, Any],
    evidence_lines: Sequence[str],
    detected_at: datetime,
    environment: str | None,
) -> dict[str, Any]:
    """The anomaly as a breached-metric source, which Seer's workflow input accepts.

    The incident window runs from the anomaly's start to a minute after detection, and the
    baseline is the hour before it. All of the detector's evidence goes along in the seed.
    """
    dataset, aggregate, query = SIGNAL_QUERIES.get(str(evidence.get("signal")), _DEFAULT_QUERY)
    detected = detected_at.astimezone(UTC)
    started = _parse_time(evidence.get("started_at")) or detected - timedelta(minutes=5)
    started = min(started, detected - timedelta(minutes=1))
    end = detected + timedelta(minutes=1)
    baseline_start = started - timedelta(hours=1)
    direction = "below" if evidence.get("change_type") in _FALLING_CHANGES else "above"
    return {
        "type": "breached_metric",
        "detectorId": detector_id,
        "monitorId": detector_id,
        "monitorName": title,
        "metricQuery": query,
        "projectIds": [project_id],
        "project": {"id": project_id, "slug": project_slug},
        "environment": environment,
        "thresholdDirection": direction,
        "monitor": {
            "id": detector_id,
            "name": title,
            "dataset": dataset,
            "query": query,
            "aggregate": aggregate,
            "timeWindowSeconds": 60,
            "detectionType": "anomaly",
            "direction": direction,
            "environment": environment,
        },
        "analysisWindow": {
            "baselineStart": baseline_start.isoformat(),
            "breachStart": started.isoformat(),
            "end": end.isoformat(),
        },
        "openPeriod": {"start": started.isoformat(), "end": end.isoformat()},
        "baselinePeriod": {"start": baseline_start.isoformat(), "end": started.isoformat()},
        "seed": {
            "anomalyDetectionV2": True,
            "summary": "\n".join(line for line in (title, subtitle, *evidence_lines) if line),
            "evidence": dict(evidence),
            "detectedAt": detected.isoformat(),
        },
    }


def workflow_request_id(detector_id: int, occurrence_id: str) -> str:
    return str(uuid5(NAMESPACE_URL, f"sentry:anomaly-investigation:{detector_id}:{occurrence_id}"))


@instrumented_task(
    name="sentry.seer.workflows.anomaly_investigation.start_anomaly_investigation",
    namespace=seer_tasks,
    processing_deadline_duration=60,
    retry=Retry(times=3, delay=30, on=(SeerUnavailable,)),
    silo_mode=SiloMode.CELL,
)
def start_anomaly_investigation(
    *,
    detector_id: int,
    service_account_id: int,
    occurrence_id: str,
    title: str,
    subtitle: str,
    evidence: dict[str, Any],
    evidence_lines: list[str],
    detected_at: str,
    environment: str | None = None,
) -> None:
    """Start the fast-step workflow for one anomaly, as the detector's service account.

    The account must still be active, hold an investigation scope and reach the detector's
    project; otherwise the anomaly is skipped, as `create_detector_investigation` does.

    The request id is derived from the occurrence, so retries and redelivery reuse the run
    an earlier attempt started.
    """
    detector = Detector.objects.select_related("project__organization").get_or_none(
        id=detector_id, project__isnull=False
    )
    if detector is None:
        _record("skipped", SkipReason.DETECTOR_MISSING)
        return
    project = detector.linked_project
    if project.status != ObjectStatus.ACTIVE:
        _record("skipped", SkipReason.PROJECT_INACTIVE)
        return
    organization = project.organization
    if not features.has(FEATURE, organization):
        _record("skipped", SkipReason.FEATURE_DISABLED)
        return

    workflow_input = build_workflow_input(
        detector_id=detector.id,
        project_id=project.id,
        project_slug=project.slug,
        title=title,
        subtitle=subtitle,
        evidence=evidence,
        evidence_lines=evidence_lines,
        detected_at=datetime.fromisoformat(detected_at),
        environment=environment,
    )
    try:
        viewer = resolve_investigation_service_account(
            organization=organization, account_id=service_account_id, project_ids=[project.id]
        )
    except (PermissionDenied, NotebookValidationError) as error:
        # The account was disabled, lost its investigation scope, or can't reach the project.
        logger.warning(
            "seer.anomaly_investigation.creator_rejected",
            extra={
                "detector_id": detector.id,
                "service_account_id": service_account_id,
                "error": type(error).__name__,
            },
        )
        _record("skipped", SkipReason.CREATOR_REJECTED)
        return
    with viewer_context_scope(viewer):
        response = forward_workflow_request(
            "POST",
            "/runs",
            operation="runs",
            data={
                "workflow": WORKFLOW_NAME,
                "requestId": workflow_request_id(detector.id, occurrence_id),
                "input": workflow_input,
            },
        )

    extra = {
        "organization_id": organization.id,
        "detector_id": detector.id,
        "occurrence_id": occurrence_id,
        "status": response.status_code,
    }
    if response.status_code >= 500 or response.status_code in (408, 429):
        raise SeerUnavailable(f"Seer returned {response.status_code}")
    if response.status_code >= 400:
        # A rejected input or owner won't succeed on retry.
        logger.warning(
            "seer.anomaly_investigation.rejected",
            extra={**extra, "detail": str(response.data)[:1000]},
        )
        _record("skipped", SkipReason.REJECTED)
        return
    logger.info("seer.anomaly_investigation.started", extra=extra)
    _record("started")
