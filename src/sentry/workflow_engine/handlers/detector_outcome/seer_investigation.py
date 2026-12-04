from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING, Any

from sentry.anomaly_detection.contracts import ChangeType
from sentry.anomaly_detection.inputs.query import utc
from sentry.workflow_engine.handlers.detector_outcome.base import DetectorOutcomeHandler
from sentry.workflow_engine.handlers.detector_outcome.supported_outcomes import (
    DetectorOutcome,
    detector_outcome_registry,
)
from sentry.workflow_engine.models import Detector
from sentry.workflow_engine.processors import DetectorEvaluation
from sentry.workflow_engine.tasks.seer_investigation import (
    SkipReason,
    create_detector_investigation,
    record_investigation_skipped,
)
from sentry.workflow_engine.types import DetectorInvestigation

if TYPE_CHECKING:
    from sentry.anomaly_detection.evaluation.organization import AnomalyDecision

# The detector config key naming the service account that creates investigations.
SERVICE_ACCOUNT_CONFIG_KEY = "service_account_id"


@detector_outcome_registry.add(DetectorOutcome.SEER_INVESTIGATION)
class SeerInvestigationOutcomeHandler(DetectorOutcomeHandler):
    """
    Start a Seer investigation for each `DetectorInvestigation` result. No issue is created.

    Each result is one detector trigger, identified by its `id`, so it gets its own
    investigation and task retries for it reuse that one. Other results produce nothing,
    since investigations don't resolve.

    The detector commits its state before this runs, so the investigation is created by a
    retried task rather than inline: a failure here would otherwise be lost to dedupe.
    The task creates it as the existing service account in
    `detector.config["service_account_id"]`, which needs an investigation scope and access
    to the detector's project; investigations are skipped, with a metric, when it can't be used.
    """

    def handle(self, detector: Detector, evaluation: DetectorEvaluation) -> None:
        investigation = evaluation.result
        if not isinstance(investigation, DetectorInvestigation):
            return

        service_account_id = detector.config.get(SERVICE_ACCOUNT_CONFIG_KEY)
        if service_account_id is None:
            record_investigation_skipped(detector.type, SkipReason.NO_SERVICE_ACCOUNT)
            return

        create_detector_investigation.delay(
            detector_id=detector.id,
            detector_type=detector.type,
            service_account_id=service_account_id,
            workflow="anomaly_verification_then_full",
            workflow_input=_investigation_source(detector.id, investigation.decision),
            occurrence_id=investigation.id,
        )


def _investigation_source(detector_id: int, decision: AnomalyDecision) -> dict[str, Any]:
    evidence = decision.evidence
    detected = utc(decision.timestamp)
    started = utc(evidence["started_at"])
    return {
        "detectorId": detector_id,
        "projectIds": [decision.project_id],
        "monitor": {
            "id": detector_id,
            "name": decision.title,
            "detectionType": "anomaly",
            "direction": "below"
            if evidence["change_type"] in (ChangeType.DROP, ChangeType.SILENCE)
            else "above",
            "environment": decision.env or None,
        },
        "queryWindows": {
            "incident": {
                "start": started.isoformat(),
                "end": (detected + timedelta(minutes=1)).isoformat(),
            },
            "baseline": {
                "start": (started - timedelta(hours=1)).isoformat(),
                "end": started.isoformat(),
            },
        },
        "seed": {
            "anomalyDetectionV2": True,
            "groupKey": decision.group_key,
            "urgency": decision.urgency,
            "detectedAt": detected.isoformat(),
            # Seer's "other" variant represents a trigger without a runnable series.
            "evidence": evidence
            if "series" in evidence
            else {**evidence, "detector_signal": evidence["signal"], "signal": "other"},
        },
    }
