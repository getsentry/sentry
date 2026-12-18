"""Replay each integration test case through the detector and collect what scoring needs.

A case is a label file plus the capture of the same name. Replay runs the current code over
the captured inputs; scoring reads the decisions and which series each anomaly held.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from sentry.anomaly_detection.checkpoint.capture import (
    CAPTURE_VERSION,
    Capture,
    CaptureVersionError,
    MissingFootprint,
    decode,
    replay_runs,
)
from sentry.anomaly_detection.contracts import AnomalyKey, Minute, SeriesKey
from sentry.anomaly_detection.correlation.correlator import CorrelationState
from sentry.anomaly_detection.evaluation.organization import AnomalyDecision, EvaluatorConfig
from sentry.anomaly_detection.integration_tests.labels import (
    LABELS_VERSION,
    CaseLabels,
    load_labels,
)


class CaseStatus(StrEnum):
    OK = "ok"
    # The code under test asked for a trace lookup the capture doesn't have, so the case
    # can't be scored until it is captured again.
    NEEDS_RECAPTURE = "needs_recapture"
    # The capture is from another CAPTURE_VERSION.
    BAD_VERSION = "bad_version"


@dataclass
class AnomalyTimeline:
    """One anomaly across the replay, including members the evaluator later pruned."""

    opened_at: Minute
    closed_at: Minute | None = None
    # Folded into another anomaly, which took over its members.
    merged: bool = False
    # Each member series and the first replayed minute it was in this anomaly.
    members: dict[SeriesKey, Minute] = field(default_factory=dict)


@dataclass(frozen=True)
class CaseResult:
    case: str
    status: CaseStatus
    labels: CaseLabels
    # Empty unless the status is OK: a partial replay isn't scored.
    decisions: list[AnomalyDecision] = field(default_factory=list)
    anomalies: dict[AnomalyKey, AnomalyTimeline] = field(default_factory=dict)
    # Why the case wasn't replayed, for any status but OK.
    detail: str = ""


def run_cases(directory: Path, config: EvaluatorConfig | None = None) -> list[CaseResult]:
    """Replay every labelled case under `directory`, laid out like the bucket.

    Raises for a label file that doesn't load or has no capture: those are mistakes in the
    cases, not results.
    """
    captures = directory / "captures" / f"v{CAPTURE_VERSION}"
    results = []
    for path in sorted((directory / "labels" / f"v{LABELS_VERSION}").glob("*.toml")):
        labels = load_labels(path)
        blob = (captures / f"{labels.case}.capture").read_bytes()
        try:
            captured = decode(blob)
        except CaptureVersionError as e:
            results.append(CaseResult(labels.case, CaseStatus.BAD_VERSION, labels, detail=str(e)))
            continue
        results.append(run_case(captured, labels, config))
    return results


def run_case(
    captured: Capture, labels: CaseLabels, config: EvaluatorConfig | None = None
) -> CaseResult:
    """Replay one case; `config` replaces the captured one, as in `replay_runs`."""
    decisions: list[AnomalyDecision] = []
    anomalies: dict[AnomalyKey, AnomalyTimeline] = {}
    try:
        for replayed in replay_runs(captured, config):
            decisions.extend(replayed.decisions)
            _record_membership(
                anomalies, replayed.checkpoint.state.correlation, replayed.run.publish_from
            )
    except MissingFootprint as e:
        return CaseResult(labels.case, CaseStatus.NEEDS_RECAPTURE, labels, detail=str(e))
    return CaseResult(labels.case, CaseStatus.OK, labels, decisions, anomalies)


def _record_membership(
    anomalies: dict[AnomalyKey, AnomalyTimeline], state: CorrelationState, minute: Minute
) -> None:
    """Add what the correlator holds after evaluating `minute` to the timelines.

    The correlator prunes old members and closed anomalies, so only accumulating across runs
    keeps every series an anomaly ever held. Only copies of immutable values are kept: the
    next run changes `state` in place.
    """
    held = set()
    for anomaly in (*state.open_anomalies.values(), *state.closed_anomalies.values()):
        held.add(anomaly.id)
        timeline = anomalies.setdefault(anomaly.id, AnomalyTimeline(anomaly.opened_at))
        # A merge can move the opening earlier, and a reopen clears the close.
        timeline.opened_at = anomaly.opened_at
        timeline.closed_at = anomaly.closed_at
        for key in anomaly.members:
            timeline.members.setdefault(key.series_key, minute)
    for anomaly_id, timeline in anomalies.items():
        # Pruning drops closed anomalies, but the only way an open one leaves the state is
        # a merge into another anomaly.
        if anomaly_id not in held and timeline.closed_at is None:
            timeline.closed_at = minute
            timeline.merged = True
