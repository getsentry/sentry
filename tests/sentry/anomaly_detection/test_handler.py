from datetime import timedelta
from typing import Any
from unittest.mock import MagicMock, patch
from uuid import UUID

import pytest
from rest_framework.response import Response

from sentry.anomaly_detection.contracts import (
    AnomalyKey,
    ChangeType,
    Metric,
    Minute,
    Signal,
    Urgency,
    utc_minute,
)
from sentry.anomaly_detection.detector import (
    TRIGGERED,
    AnomalyDetectionDetectorHandler,
    MinuteDecisions,
)
from sentry.anomaly_detection.evaluation.organization import (
    AnomalyDecision,
    AnomalyEvidence,
    Checkpoint,
    EvaluatorState,
)
from sentry.notebooks.models import NotebookSourceType
from sentry.seer.sentry_data_models import GcpSaImpersonationConnectionData
from sentry.testutils.cases import TestCase
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import cell_silo_test
from sentry.utils import metrics
from sentry.viewer_context import Actor, ActorType, get_viewer_context
from sentry.workflow_engine.models import DataPacket, Detector, DetectorState
from sentry.workflow_engine.processors import DetectorEvaluation
from sentry.workflow_engine.processors.detector import process_detectors
from sentry.workflow_engine.registry import detector_settings_registry
from sentry.workflow_engine.tasks import seer_investigation
from sentry.workflow_engine.tasks.seer_investigation import create_detector_investigation
from sentry.workflow_engine.types import (
    DetectorGroupKey,
    DetectorInvestigation,
    DetectorType,
    WorkflowEngineAPIOperation,
)
from tests.sentry.anomaly_detection.test_helpers import NoFootprints, anomaly_decision

MINUTE = utc_minute(2025, 1, 1, 12)

PRODUCE = (
    "sentry.workflow_engine.handlers.detector_outcome.issue_platform.produce_occurrence_to_kafka"
)
EVIDENCE: AnomalyEvidence = {
    "signal": Signal.ERRORS,
    "change_type": ChangeType.SPIKE,
    "started_at": "2025-01-01T11:57:00",
    "actual": 200.0,
    "expected": 10.0,
    "metric": Metric.COUNT,
    "series": {"dataset": "errors", "aggregate": "count()", "query": ""},
}
MEASUREMENTS = {"endedAt": "2025-01-01T12:01:00+00:00"}


def test_prepare_window_keeps_last_decision_and_reconciles_every_selected_project() -> None:
    active = Detector(id=1, project_id=20)
    idle = Detector(id=2, project_id=10)
    last_minute = MINUTE + timedelta(minutes=1)
    earlier = anomaly_decision(20, MINUTE)
    superseded = anomaly_decision(20, last_minute, is_resolved=True)
    final = anomaly_decision(20, last_minute, urgency=Urgency.HIGH)
    disabled = anomaly_decision(30, MINUTE, is_resolved=True)
    checkpoint = Checkpoint(
        series={}, shapes={}, state=EvaluatorState(published={final.group_key: final})
    )

    with patch(
        "sentry.anomaly_detection.detector.advance_org",
        return_value=([superseded, disabled, earlier, final], checkpoint),
    ):
        packets, _ = AnomalyDetectionDetectorHandler.prepare_window(
            detectors={20: active, 10: idle},
            rows=[],
            shapes={},
            start=MINUTE,
            end=last_minute + timedelta(minutes=1),
            footprints=NoFootprints(),
        )

    assert [(detector, packet.source_id, packet.packet) for detector, packet in packets] == [
        (active, "1", MinuteDecisions(MINUTE, {earlier.group_key: earlier}, None)),
        (idle, "2", MinuteDecisions(last_minute, {}, frozenset())),
        (
            active,
            "1",
            MinuteDecisions(last_minute, {final.group_key: final}, frozenset({final.group_key})),
        ),
    ]


@cell_silo_test
class TestAnomalyDetectionDetectorHandler(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(self.feature("organizations:investigations"))
        self.organization.flags.allow_joinleave = True
        self.organization.save()
        self.service_account_id = self.service_account("anomalies", [self.project.id])
        self.detector = self.create_detector(
            project=self.project,
            type=DetectorType.ANOMALY_DETECTION.value,
            config={"service_account_id": self.service_account_id},
        )
        self.produce: MagicMock = self.enterContext(patch(PRODUCE))
        self.enterContext(
            patch(
                "sentry.investigations.services.anomaly.anomaly_measurements",
                return_value=MEASUREMENTS,
            )
        )
        self.seer: MagicMock = self.enterContext(
            patch(
                "sentry.investigations.services.workflow_client.forward_workflow_request",
                return_value=Response(status=200),
            )
        )

    def service_account(self, name: str, project_ids: list[int]) -> int:
        with outbox_runner():
            return self.create_service_account(
                organization=self.organization,
                name=name,
                project_ids=project_ids,
                scope_list=["org:read", "seer:write"],
            ).id

    def decision(
        self,
        minute: Minute,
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

    def test_open_starts_the_anomaly_verification_workflow_instead_of_an_issue(self) -> None:
        def accept_run(*args: Any, **kwargs: Any) -> Response:
            viewer = get_viewer_context()
            assert viewer is not None
            assert viewer.actor == Actor(
                type=ActorType.SERVICE_ACCOUNT, actor_id=self.service_account_id
            )
            return Response(status=200)

        self.seer.side_effect = accept_run
        gcp = GcpSaImpersonationConnectionData(
            provider_key="gcp",
            url="https://logging.googleapis.com/mcp",
            sentry_sa_email="sentry@connector.iam.gserviceaccount.com",
            customer_sa_email="reader@customer.iam.gserviceaccount.com",
        )
        with patch(
            "sentry.investigations.seer_client.get_monitoring_provider_connections",
            return_value=[gcp],
        ) as connections:
            investigation = self.open(self.decision(MINUTE))

        connections.assert_called_once_with(self.organization, None, skip_rpc_errors=True)
        self.produce.assert_not_called()
        self.seer.assert_called_once_with(
            "POST",
            "/runs",
            operation="runs",
            data={
                "workflow": "anomaly_verification_then_full",
                "requestId": investigation.id,
                "input": {
                    "type": "anomaly",
                    "detectorId": self.detector.id,
                    "projectIds": [self.project.id],
                    "environment": "production",
                    "groupKey": "group",
                    "urgency": "medium",
                    "detectedAt": MINUTE.isoformat(),
                    "evidence": EVIDENCE,
                    "measurements": MEASUREMENTS,
                },
                "monitoringProviders": [gcp.dict()],
                "userOrgContext": {
                    "org_slug": self.organization.slug,
                    "all_org_projects": [
                        {"id": self.project.id, "slug": self.project.slug, "repos": []}
                    ],
                },
            },
        )

    def test_urgency_change_does_not_start_another_investigation(self) -> None:
        self.open(self.decision(MINUTE))

        assert (
            self.process(self.decision(MINUTE + timedelta(minutes=1), urgency=Urgency.HIGH)) == []
        )
        assert self.seer.call_count == 1
        state = DetectorState.objects.get(detector=self.detector, detector_group_key="group")
        assert state.is_triggered
        assert state.state == str(TRIGGERED.value)

    def test_resolution_closes_the_activation_without_starting_anything(self) -> None:
        self.open(self.decision(MINUTE))
        self.resolve(self.decision(MINUTE + timedelta(minutes=1), resolved=True))

        assert self.seer.call_count == 1
        self.produce.assert_not_called()

    def test_reopen_starts_its_own_investigation(self) -> None:
        first = self.open(self.decision(MINUTE))
        self.resolve(self.decision(MINUTE + timedelta(minutes=1), resolved=True))
        reopened = self.open(self.decision(MINUTE + timedelta(minutes=2)))

        assert reopened.id != first.id
        assert [call.kwargs["data"]["requestId"] for call in self.seer.call_args_list] == [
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
        assert self.seer.call_count == 2

    def test_counts_each_open_once_by_urgency(self) -> None:
        with patch.object(metrics, "incr") as incr:
            self.open(self.decision(MINUTE))
            self.process(self.decision(MINUTE + timedelta(minutes=1), urgency=Urgency.HIGH))
            self.resolve(self.decision(MINUTE + timedelta(minutes=2), resolved=True))
            self.open(self.decision(MINUTE + timedelta(minutes=3), urgency=Urgency.HIGH))
            # A retry before the checkpoint commit republishes the same minutes.
            self.process(self.decision(MINUTE + timedelta(minutes=3), urgency=Urgency.HIGH))

        assert [
            call.kwargs["tags"]
            for call in incr.call_args_list
            if call.args == ("anomaly_detection.anomalies_detected",)
        ] == [{"urgency": "medium"}, {"urgency": "high"}]

    def test_replayed_minute_is_skipped(self) -> None:
        self.open(self.decision(MINUTE))

        assert self.process(self.decision(MINUTE, urgency=Urgency.HIGH)) == []
        assert self.process(self.decision(MINUTE - timedelta(minutes=1), resolved=True)) == []
        assert self.seer.call_count == 1

    def test_ignores_other_project_decisions(self) -> None:
        other_project = self.create_project()

        assert self.process(self.decision(MINUTE, project_id=other_project.id)) == []
        self.seer.assert_not_called()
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
        assert self.seer.call_count == 2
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
        assert self.seer.call_count == 2
        incr.assert_any_call(
            "anomaly_detection.stranded_groups_resolved", amount=1, sample_rate=1.0
        )

    def test_seer_failure_retries_with_the_same_request(self) -> None:
        with patch.object(create_detector_investigation, "delay") as enqueue:
            [(_, evaluations)] = self.process(self.decision(MINUTE))

        # The open is committed before the run exists; the task must carry it.
        assert isinstance(evaluations["group"].result, DetectorInvestigation)
        assert DetectorState.objects.get(detector=self.detector).is_triggered
        [enqueued] = enqueue.call_args_list
        self.seer.return_value = Response(status=502)
        with pytest.raises(RuntimeError):
            create_detector_investigation(*enqueued.args, **enqueued.kwargs)

        self.seer.return_value = Response(status=200)
        with patch.object(metrics, "incr") as incr:
            create_detector_investigation(*enqueued.args, **enqueued.kwargs)
        first, retried = self.seer.call_args_list
        assert retried == first
        incr.assert_any_call(
            "workflow_engine.seer_investigation.started",
            tags={"detector_type": DetectorType.ANOMALY_DETECTION.value},
            sample_rate=1,
        )

    def test_rejected_input_is_skipped_without_retrying(self) -> None:
        self.seer.return_value = Response(status=422)

        with patch.object(metrics, "incr") as incr:
            self.open(self.decision(MINUTE))

        assert self.seer.call_count == 1
        incr.assert_any_call(
            "workflow_engine.seer_investigation.skipped",
            tags={"detector_type": DetectorType.ANOMALY_DETECTION.value, "reason": "rejected"},
            sample_rate=1,
        )

    def test_a_run_an_earlier_attempt_started_is_not_skipped(self) -> None:
        with patch.object(create_detector_investigation, "delay") as enqueue:
            self.process(self.decision(MINUTE))
        [enqueued] = enqueue.call_args_list
        self.create_notebook(
            organization=self.organization,
            source_type=NotebookSourceType.DETECTOR,
            source_key=UUID(enqueued.kwargs["occurrence_id"]).hex,
            source_revision=1,
        )
        self.seer.return_value = Response(status=409)

        with patch.object(metrics, "incr") as incr:
            create_detector_investigation(*enqueued.args, **enqueued.kwargs)

        incr.assert_any_call(
            "workflow_engine.seer_investigation.started",
            tags={"detector_type": DetectorType.ANOMALY_DETECTION.value},
            sample_rate=1,
        )

    def test_detector_without_service_account_skips_investigation(self) -> None:
        self.detector.update(config={})

        with patch.object(metrics, "incr") as incr:
            self.open(self.decision(MINUTE))

        self.seer.assert_not_called()
        incr.assert_any_call(
            "workflow_engine.seer_investigation.skipped",
            tags={
                "detector_type": DetectorType.ANOMALY_DETECTION.value,
                "reason": "no_service_account",
            },
            sample_rate=1,
        )

    def test_service_account_without_project_access_is_rejected(self) -> None:
        self.detector.update(
            config={
                "service_account_id": self.service_account("elsewhere", [self.create_project().id])
            }
        )

        with (
            patch.object(metrics, "incr") as incr,
            patch.object(seer_investigation.logger, "warning") as log_warning,
        ):
            self.open(self.decision(MINUTE))

        self.seer.assert_not_called()
        log_warning.assert_called_once()
        incr.assert_any_call(
            "workflow_engine.seer_investigation.skipped",
            tags={
                "detector_type": DetectorType.ANOMALY_DETECTION.value,
                "reason": "creator_rejected",
            },
            sample_rate=1,
        )
