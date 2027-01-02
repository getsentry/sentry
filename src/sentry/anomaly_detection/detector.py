"""Workflow Engine detector that starts a Seer investigation for each correlated anomaly."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import override

from sentry.anomaly_detection.checkpoint.replay import advance_org
from sentry.anomaly_detection.contracts import AnomalyKey, Episode, Minute, SeriesKey
from sentry.anomaly_detection.correlation.correlator import FootprintSource
from sentry.anomaly_detection.evaluation.baseline import MINUTE
from sentry.anomaly_detection.evaluation.organization import (
    AnomalyDecision,
    Checkpoint,
    EvaluatorConfig,
)
from sentry.anomaly_detection.frame import Frame
from sentry.anomaly_detection.inputs.shapes import SeriesShape
from sentry.utils import metrics
from sentry.workflow_engine.handlers.detector.base import (
    BaseDetectorHandler,
    DetectorEvaluations,
    DetectorGroupValues,
    DetectorOccurrence,
    EventData,
)
from sentry.workflow_engine.handlers.detector.stateful import DetectorStateManager
from sentry.workflow_engine.handlers.detector_outcome import DetectorOutcome
from sentry.workflow_engine.handlers.detector_outcome.seer_investigation import (
    SERVICE_ACCOUNT_CONFIG_KEY,
)
from sentry.workflow_engine.models import DataPacket, Detector, DetectorState
from sentry.workflow_engine.processors import DetectorEvaluation
from sentry.workflow_engine.registry import detector_settings_registry
from sentry.workflow_engine.types import (
    NO_API_OPERATIONS_AVAILABLE,
    DetectorGroupKey,
    DetectorInvestigation,
    DetectorPriorityLevel,
    DetectorSettings,
    DetectorType,
)

# Every open anomaly shares one triggered level, so an urgency change isn't a transition
# and each open starts exactly one investigation.
TRIGGERED = DetectorPriorityLevel.HIGH


@dataclass(frozen=True)
class MinuteDecisions:
    """One project's anomaly decisions for one evaluated minute, keyed by group.

    `open_anomalies`, when set, is every anomaly the evaluator holds open for the project as of
    `minute`. The handler resolves triggered `DetectorState` groups outside it, so state the
    evaluator lost (a cold start, a replay that saw different data) can't stay open.
    """

    minute: Minute  # UTC, like the evaluator.
    decisions: Mapping[AnomalyKey, AnomalyDecision]
    open_anomalies: frozenset[AnomalyKey] | None = None


class AnomalyDetectionDetectorHandler(BaseDetectorHandler[MinuteDecisions, DetectorPriorityLevel]):
    """Evaluate an organization window and turn each project's decisions into investigations.

    `prepare_window` runs detection and correlation once across the organization. Each
    detector instance then applies its project's decisions against `DetectorState`, the
    authority on which groups are open. Per-group dedupe skips replayed minutes, and the
    evaluator's open set only ever closes groups.
    Each open, reopens included, starts its own Seer investigation, created by the service
    account in the detector's config.
    """

    on_complete = DetectorOutcome.SEER_INVESTIGATION.dispatch

    def __init__(self, detector: Detector):
        super().__init__(detector)
        self.state_manager = DetectorStateManager(detector)

    @staticmethod
    def prepare_window(
        *,
        detectors: Mapping[int, Detector],
        frames: Sequence[Frame[Minute]],
        shapes: Mapping[SeriesKey, SeriesShape],
        start: Minute,
        end: Minute,
        footprints: FootprintSource,
        new_issues: Sequence[Episode] = (),
        checkpoint: Checkpoint | None = None,
        config: EvaluatorConfig | None = None,
    ) -> tuple[Iterator[tuple[Detector, DataPacket[MinuteDecisions]]], Checkpoint]:
        """Advance [start, end) and prepare packets in minute, then project order."""
        decisions, next_checkpoint = advance_org(
            frames=frames,
            shapes=shapes,
            start=start,
            end=end,
            footprints=footprints,
            projects=detectors.keys(),
            new_issues=new_issues,
            checkpoint=checkpoint,
            config=config,
        )
        last_minute = end - MINUTE
        open_by_project = next_checkpoint.open_anomalies()
        grouped: dict[tuple[Minute, int], dict[AnomalyKey, AnomalyDecision]] = defaultdict(dict)
        # Reconcile every selected project on the last minute, even if it had no decisions.
        for project_id in detectors:
            grouped[last_minute, project_id] = {}
        for decision in decisions:
            if decision.project_id in detectors:
                grouped[decision.timestamp, decision.project_id][decision.group_key] = decision

        def packets() -> Iterator[tuple[Detector, DataPacket[MinuteDecisions]]]:
            for minute, project_id in sorted(grouped):
                detector = detectors[project_id]
                yield (
                    detector,
                    DataPacket(
                        source_id=str(detector.id),
                        packet=MinuteDecisions(
                            minute=minute,
                            decisions=grouped[minute, project_id],
                            open_anomalies=(
                                open_by_project.get(project_id, frozenset())
                                if minute == last_minute
                                else None
                            ),
                        ),
                    ),
                )

        return packets(), next_checkpoint

    @override
    def extract_value(
        self, data_packet: DataPacket[MinuteDecisions]
    ) -> DetectorGroupValues[DetectorPriorityLevel]:
        packet = data_packet.packet
        values: dict[DetectorGroupKey, DetectorPriorityLevel] = {}
        for group_key, decision in packet.decisions.items():
            if decision.project_id == self.detector.project_id:
                values[group_key] = DetectorPriorityLevel.OK if decision.is_resolved else TRIGGERED
        if packet.open_anomalies is not None:
            stranded = self._triggered_group_keys() - packet.open_anomalies - values.keys()
            if stranded:
                metrics.incr(
                    "anomaly_detection.stranded_groups_resolved",
                    amount=len(stranded),
                    sample_rate=1.0,
                )
                values.update(dict.fromkeys(stranded, DetectorPriorityLevel.OK))
        return DetectorGroupValues(values)

    def _triggered_group_keys(self) -> set[str]:
        return {
            group_key
            for group_key in DetectorState.objects.filter(
                detector_id=self.detector.id, is_triggered=True
            ).values_list("detector_group_key", flat=True)
            if group_key is not None
        }

    @override
    def evaluate(
        self,
        data_packet: DataPacket[MinuteDecisions],
        values: Mapping[DetectorGroupKey, DetectorPriorityLevel],
    ) -> DetectorEvaluations:
        """Open or resolve each group whose state changes at a minute it hasn't processed.

        Each open carries the `DetectorInvestigation` to start; resolves only update state.
        The scheduler publishes before committing its checkpoint, so a retry can replay
        minutes; dedupe keeps a replayed open/resolve/reopen from starting another investigation.
        """
        packet = data_packet.packet
        minute = int(packet.minute.timestamp())
        state = self.state_manager.get_state_data(list(values))
        evaluations: dict[DetectorGroupKey, DetectorEvaluation] = {}
        opened: list[AnomalyDecision] = []

        for group_key, priority in values.items():
            group_state = state[group_key]
            if minute <= group_state.dedupe_value:
                continue
            self.state_manager.enqueue_dedupe_update(group_key, minute)

            is_open = priority != DetectorPriorityLevel.OK
            if is_open == group_state.is_triggered:
                continue

            self.state_manager.enqueue_state_update(group_key, is_open, priority)
            if is_open:
                assert group_key is not None, "extract_value always groups by anomaly key"
                decision = packet.decisions[AnomalyKey(group_key)]
                opened.append(decision)
                evaluations[group_key] = DetectorEvaluation.create_issue(
                    group_key, priority
                ).with_result(
                    # The platform's occurrence id for this open: replaying the minute
                    # yields the same id, so it can't start a second investigation.
                    DetectorInvestigation(
                        id=self.get_occurrence_id(group_key, str(minute)), decision=decision
                    )
                )

        self.state_manager.commit_state_updates()
        # Count only committed opens: a retry replays these minutes, and dedupe skips them.
        for decision in opened:
            metrics.incr(
                "anomaly_detection.anomalies_detected",
                tags={"urgency": decision.urgency.value},
                sample_rate=1.0,
            )
        return DetectorEvaluations(evaluations=evaluations, tainted=False)

    @override
    def create_occurrence(
        self, evaluation: DetectorEvaluation, data_packet: DataPacket[MinuteDecisions]
    ) -> tuple[DetectorOccurrence, EventData]:
        raise NotImplementedError("Anomalies start investigations and never create occurrences")


@detector_settings_registry.register(DetectorType.ANOMALY_DETECTION)
class AnomalyDetectionDetectorSettings(DetectorSettings):
    handler = AnomalyDetectionDetectorHandler
    api_availability = NO_API_OPERATIONS_AVAILABLE
    config_schema = {
        "type": "object",
        "properties": {SERVICE_ACCOUNT_CONFIG_KEY: {"type": "integer", "minimum": 1}},
        "additionalProperties": False,
    }
