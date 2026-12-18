"""Durable history of what the detector found.

The evaluator's Redis state expires after a day, so each run copies the anomalies it
reported and the changes it rejected into `AnomalyDetectionEvent`. Writes are idempotent,
because a crashed run replays the same minutes.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence
from datetime import datetime

from sentry.anomaly_detection.evaluation.organization import AnomalyDecision, Rejection
from sentry.models.organization import Organization
from sentry.utils import metrics
from sentry.workflow_engine.models.anomaly_detection_event import (
    AnomalyDetectionEvent,
    AnomalyEventStatus,
)

logger = logging.getLogger(__name__)

# A noisy organization can reject far more changes than it reports.
MAX_REJECTIONS_PER_RUN = 200


def record_events(
    organization: Organization,
    decisions: Iterable[AnomalyDecision],
    rejections: Sequence[Rejection],
) -> None:
    """Store a run's decisions and rejections. History is best effort: a failure here is
    reported but never stops detection."""
    try:
        _record_decisions(organization, decisions)
        _record_rejections(organization, rejections)
    except Exception:
        logger.exception(
            "anomaly_detection.events_write_failed", extra={"organization_id": organization.id}
        )


def _record_decisions(organization: Organization, decisions: Iterable[AnomalyDecision]) -> None:
    # Decisions arrive in minute order, so the last one per anomaly is its current state.
    latest = {decision.group_key: decision for decision in decisions}
    for group_key, decision in latest.items():
        evidence = decision.evidence
        resolved_at = decision.timestamp if decision.is_resolved else None
        AnomalyDetectionEvent.objects.update_or_create(
            organization=organization,
            group_key=group_key,
            defaults={
                "status": (
                    AnomalyEventStatus.RESOLVED if decision.is_resolved else AnomalyEventStatus.OPEN
                ),
                "urgency": decision.urgency,
                "resolved_at": resolved_at,
            },
            create_defaults={
                "project_id": decision.project_id,
                "status": (
                    AnomalyEventStatus.RESOLVED if decision.is_resolved else AnomalyEventStatus.OPEN
                ),
                "urgency": decision.urgency,
                "title": decision.title,
                "environment": decision.env,
                "signal": evidence["signal"],
                "metric": evidence["metric"],
                "dimension_value": evidence.get("dimension_value", ""),
                "change_type": evidence["change_type"],
                "actual": evidence.get("actual"),
                "expected": evidence.get("expected"),
                "started_at": datetime.fromisoformat(evidence["started_at"]),
                "detected_at": decision.timestamp,
                "resolved_at": resolved_at,
            },
        )


def _record_rejections(organization: Organization, rejections: Sequence[Rejection]) -> None:
    if len(rejections) > MAX_REJECTIONS_PER_RUN:
        metrics.incr(
            "anomaly_detection.rejections_truncated",
            amount=len(rejections) - MAX_REJECTIONS_PER_RUN,
            sample_rate=1.0,
        )
    AnomalyDetectionEvent.objects.bulk_create(
        [
            AnomalyDetectionEvent(
                organization=organization,
                project_id=rejection.project_id,
                group_key=rejection.key,
                status=AnomalyEventStatus.RULED_OUT,
                reason=rejection.reason,
                urgency=rejection.urgency,
                title=rejection.title,
                environment=rejection.env,
                signal=rejection.signal,
                metric=rejection.metric,
                dimension_value=rejection.dim_value,
                change_type=rejection.change_type,
                actual=rejection.actual,
                expected=rejection.expected,
                started_at=rejection.started_at,
                detected_at=rejection.started_at,
                resolved_at=rejection.ended_at,
            )
            for rejection in rejections[:MAX_REJECTIONS_PER_RUN]
        ],
        ignore_conflicts=True,
    )
