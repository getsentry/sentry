from __future__ import annotations

from typing import TYPE_CHECKING

from sentry.anomaly_detection.inputs.query import utc
from sentry.utils import metrics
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
    from sentry.investigations.services.orchestration import AnomalyInput

# The detector config key naming the service account that creates investigations.
SERVICE_ACCOUNT_CONFIG_KEY = "service_account_id"
# The Seer workflow an anomaly starts.
ANOMALY_INVESTIGATION_WORKFLOW = "anomaly_verification_then_full"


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

        decision = investigation.decision
        # How many related changes anomalies have, to tune what the input leaves out.
        metrics.distribution(
            "workflow_engine.seer_investigation.related_changes",
            len(decision.related) + decision.related_omitted,
            tags={"detector_type": detector.type},
            sample_rate=1,
        )
        create_detector_investigation.delay(
            detector_id=detector.id,
            detector_type=detector.type,
            service_account_id=service_account_id,
            investigation_workflow=ANOMALY_INVESTIGATION_WORKFLOW,
            source=_investigation_source(detector.id, decision),
            occurrence_id=investigation.id,
        )


def _investigation_source(detector_id: int, decision: AnomalyDecision) -> AnomalyInput:
    return {
        "type": "anomaly",
        "detectorId": detector_id,
        "projectIds": [decision.project_id],
        "environment": decision.env,
        "groupKey": decision.group_key,
        "urgency": decision.urgency,
        "detectedAt": utc(decision.timestamp).isoformat(),
        "evidence": decision.evidence,
        "related": decision.related,
        "relatedOmitted": decision.related_omitted,
        "issueIds": decision.issue_ids,
    }
