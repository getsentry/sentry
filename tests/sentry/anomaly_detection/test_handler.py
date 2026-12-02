import dataclasses
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

from sentry.anomaly_detection.contracts import AnomalyKey, ChangeType, Urgency
from sentry.anomaly_detection.detector import (
    TRIGGERED,
    AnomalyDetectionDetectorHandler,
    MinuteDecisions,
)
from sentry.anomaly_detection.evaluation.organization import AnomalyDecision, AnomalyEvidence
from sentry.seer.workflows.anomaly_investigation import start_anomaly_investigation
from sentry.testutils.cases import TestCase
from sentry.testutils.silo import cell_silo_test
from sentry.utils import metrics
from sentry.workflow_engine.models import DataPacket, Detector, DetectorState
from sentry.workflow_engine.processors import DetectorEvaluation
from sentry.workflow_engine.processors.detector import process_detectors
from sentry.workflow_engine.registry import detector_settings_registry
from sentry.workflow_engine.types import (
    DetectorGroupKey,
    DetectorInvestigation,
    DetectorType,
    WorkflowEngineAPIOperation,
)
from tests.sentry.anomaly_detection.test_helpers import anomaly_decision

MINUTE = datetime(2025, 1, 1, 12, tzinfo=UTC)
PRODUCE = (
    "sentry.workflow_engine.handlers.detector_outcome.issue_platform.produce_occurrence_to_kafka"
)
EVIDENCE: AnomalyEvidence = {
    "signal": "errors",
    "change_type": ChangeType.SPIKE,
    "started_at": "2025-01-01T11:57:00",
    "actual": 200.0,
    "expected": 10.0,
}


@cell_silo_test
class TestAnomalyDetectionDetectorHandler(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.detector = self.create_detector(
            project=self.project,
            type=DetectorType.ANOMALY_DETECTION.value,
            config={},
        )
        self.produce: MagicMock = self.enterContext(patch(PRODUCE))
        self.enqueue: MagicMock = self.enterContext(
            patch.object(start_anomaly_investigation, "delay")
        )

    def decision(
        self,
        minute: datetime,
        *,
        urgency: Urgency = Urgency.MEDIUM,
        resolved: bool = False,
        project_id: int | None = None,
        group_key: str = "group",
    ) -> AnomalyDecision:
        return anomaly_decision(
            self.project.id if project_id is None else project_id,
            minute,
            group_key=group_key,
            urgency=urgency,
            is_resolved=resolved,
            title="Errors increased in production",
            evidence=EVIDENCE,
        )

    def process(
        self, *decisions: AnomalyDecision
    ) -> list[tuple[Detector, dict[DetectorGroupKey, DetectorEvaluation]]]:
        packet = DataPacket(
            source_id=str(self.detector.id),
            packet=MinuteDecisions(
                minute=decisions[0].timestamp,
                decisions={decision.group_key: decision for decision in decisions},
            ),
        )
        with self.tasks():
            return process_detectors(packet, [self.detector])

    def open(self, decision: AnomalyDecision) -> DetectorInvestigation:
        [(detector, evaluations)] = self.process(decision)
        assert detector == self.detector
        investigation = evaluations[decision.group_key].result
        assert isinstance(investigation, DetectorInvestigation)
        return investigation

    def resolve(self, decision: AnomalyDecision) -> None:
        assert self.process(decision) == []
        assert not DetectorState.objects.get(
            detector=self.detector, detector_group_key=decision.group_key
        ).is_triggered

    def test_registration(self) -> None:
        settings = detector_settings_registry.get(DetectorType.ANOMALY_DETECTION)
        assert settings.handler is AnomalyDetectionDetectorHandler
        assert settings.api_availability == {
            operation: False for operation in WorkflowEngineAPIOperation
        }
        assert isinstance(self.detector.detector_handler, AnomalyDetectionDetectorHandler)

    def test_open_starts_investigation_instead_of_an_issue(self) -> None:
        investigation = self.open(self.decision(MINUTE))
        self.produce.assert_not_called()
        self.enqueue.assert_called_once_with(
            detector_id=self.detector.id,
            occurrence_id=investigation.id,
            group_key="group",
            title="Errors increased in production",
            subtitle="Anomaly detected",
            evidence=EVIDENCE,
            evidence_lines=[
                "Signal: errors",
                "Change: spike",
                "Urgency: medium",
                "Started: 2025-01-01T11:57:00",
                "Observed: 200.0",
                "Expected: 10.0",
            ],
            detected_at=MINUTE.isoformat(),
            environment="production",
        )

    def test_investigation_omits_absent_measurements_and_environment(self) -> None:
        decision = dataclasses.replace(
            self.decision(MINUTE, urgency=Urgency.LOW),
            evidence={
                "signal": "other",
                "change_type": ChangeType.SILENCE,
                "started_at": "2025-01-01T11:50:00",
            },
            env="",
        )

        self.open(decision)

        payload = self.enqueue.call_args.kwargs
        assert payload["environment"] is None
        assert payload["evidence"] == decision.evidence
        assert payload["evidence_lines"] == [
            "Signal: other",
            "Change: silence",
            "Urgency: low",
            "Started: 2025-01-01T11:50:00",
        ]

    def test_urgency_change_does_not_start_another_investigation(self) -> None:
        self.open(self.decision(MINUTE))

        assert (
            self.process(self.decision(MINUTE + timedelta(minutes=1), urgency=Urgency.HIGH)) == []
        )
        self.enqueue.assert_called_once()
        state = DetectorState.objects.get(detector=self.detector, detector_group_key="group")
        assert state.is_triggered
        assert state.state == str(TRIGGERED.value)

    def test_resolution_closes_the_activation_without_starting_anything(self) -> None:
        self.open(self.decision(MINUTE))
        self.resolve(self.decision(MINUTE + timedelta(minutes=1), resolved=True))

        self.enqueue.assert_called_once()
        self.produce.assert_not_called()

    def test_reopen_starts_its_own_investigation(self) -> None:
        first = self.open(self.decision(MINUTE))
        self.resolve(self.decision(MINUTE + timedelta(minutes=1), resolved=True))
        reopened = self.open(self.decision(MINUTE + timedelta(minutes=2)))

        assert reopened.id != first.id
        assert [call.kwargs["occurrence_id"] for call in self.enqueue.call_args_list] == [
            first.id,
            reopened.id,
        ]

    def test_replayed_reopen_does_not_start_another_investigation(self) -> None:
        self.open(self.decision(MINUTE))
        self.resolve(self.decision(MINUTE + timedelta(minutes=1), resolved=True))
        self.open(self.decision(MINUTE + timedelta(minutes=2)))

        # A retry before the checkpoint commit republishes the same minutes.
        assert self.process(self.decision(MINUTE)) == []
        assert self.process(self.decision(MINUTE + timedelta(minutes=1), resolved=True)) == []
        assert self.process(self.decision(MINUTE + timedelta(minutes=2))) == []
        assert self.enqueue.call_count == 2

    def test_replayed_minute_is_skipped(self) -> None:
        self.open(self.decision(MINUTE))

        assert self.process(self.decision(MINUTE, urgency=Urgency.HIGH)) == []
        assert self.process(self.decision(MINUTE - timedelta(minutes=1), resolved=True)) == []
        self.enqueue.assert_called_once()

    def test_ignores_other_project_decisions(self) -> None:
        other_project = self.create_project()

        assert self.process(self.decision(MINUTE, project_id=other_project.id)) == []
        self.enqueue.assert_not_called()
        assert not DetectorState.objects.filter(detector=self.detector).exists()

    def test_mixed_packet_skips_processed_group_and_opens_new_one(self) -> None:
        self.open(self.decision(MINUTE, group_key="a"))
        other_project = self.create_project()

        [(_, evaluations)] = self.process(
            self.decision(MINUTE, group_key="a", urgency=Urgency.HIGH),
            self.decision(MINUTE, group_key="b"),
            self.decision(MINUTE, group_key="foreign", project_id=other_project.id),
        )

        assert evaluations.keys() == {"b"}
        assert isinstance(evaluations["b"].result, DetectorInvestigation)
        assert self.enqueue.call_count == 2
        assert dict(
            DetectorState.objects.filter(detector=self.detector).values_list(
                "detector_group_key", "is_triggered"
            )
        ) == {"a": True, "b": True}

    def test_open_anomalies_resolve_groups_the_evaluator_no_longer_holds(self) -> None:
        self.open(self.decision(MINUTE, group_key="held"))
        self.open(self.decision(MINUTE, group_key="lost"))
        packet = DataPacket(
            source_id=str(self.detector.id),
            packet=MinuteDecisions(
                minute=MINUTE + timedelta(minutes=1),
                decisions={},
                open_anomalies=frozenset({AnomalyKey("held")}),
            ),
        )
        with patch.object(metrics, "incr") as incr:
            assert process_detectors(packet, [self.detector]) == []

        assert dict(
            DetectorState.objects.filter(detector=self.detector).values_list(
                "detector_group_key", "is_triggered"
            )
        ) == {"held": True, "lost": False}
        assert self.enqueue.call_count == 2
        incr.assert_any_call("anomaly_detection.stranded_groups_resolved", amount=1)
