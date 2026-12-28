"""Response types shared by the anomaly detection endpoints."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TypedDict


class EvidenceResponse(TypedDict):
    """AnomalyEvidence in camelCase, without its series query.

    Every field is nullable because evidence may be read back from stored JSON, which can
    hold only a subset. Keep the fields in step with AnomalyEvidence.
    """

    signal: str | None
    changeType: str | None
    metric: str | None
    dimensionValue: str | None
    startedAt: str | None
    actual: float | None
    expected: float | None
    confidence: float | None


class AnomalyResponse(TypedDict):
    """What every anomaly has; endpoints extend it with what their source knows."""

    groupKey: str | None
    projectId: str
    environment: str
    urgency: str | None
    detectedAt: str | None
    evidence: EvidenceResponse


def evidence_response(evidence: Mapping[str, object]) -> EvidenceResponse:
    """Render an AnomalyEvidence, or the JSON stored from one."""
    return {
        "signal": str_or_none(evidence.get("signal")),
        "changeType": str_or_none(evidence.get("change_type")),
        "metric": str_or_none(evidence.get("metric")),
        "dimensionValue": str_or_none(evidence.get("dimension_value")),
        "startedAt": str_or_none(evidence.get("started_at")),
        "actual": _float_or_none(evidence.get("actual")),
        "expected": _float_or_none(evidence.get("expected")),
        "confidence": _float_or_none(evidence.get("confidence")),
    }


def str_or_none(value: object) -> str | None:
    # str() turns the evaluator's enums into plain strings.
    return str(value) if isinstance(value, str) else None


def _float_or_none(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)
