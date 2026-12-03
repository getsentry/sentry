from contextlib import AbstractContextManager
from datetime import UTC, datetime
from typing import Any
from unittest.mock import patch
from uuid import uuid4

import pytest
from rest_framework.response import Response

from sentry.anomaly_detection.detector import MinuteDecisions
from sentry.constants import ObjectStatus
from sentry.investigations.models import WorkflowRun
from sentry.investigations.services.workflow_runtime import create_run
from sentry.seer.models.workflow import (
    SeerWorkflowConfig,
    SeerWorkflowRun,
    SeerWorkflowRunSource,
    SeerWorkflowRunStatus,
    SeerWorkflowStrategy,
)
from sentry.seer.workflows.anomaly import AnomalyInvestigationDefinition
from sentry.seer.workflows.anomaly_investigation import (
    FEATURE,
    AutomationNotReady,
    SeerUnavailable,
    build_workflow_input,
    start_anomaly_investigation,
)
from sentry.seer.workflows.base import SelectedProjects
from sentry.seer.workflows.workflow import SeerWorkflow
from sentry.seer_workflow_outputs.models import SeerWorkflowOutputLink
from sentry.testutils.cases import TestCase
from sentry.testutils.outbox import outbox_runner
from sentry.viewer_context import ActorType, get_viewer_context
from sentry.workflow_engine.models import DataPacket
from sentry.workflow_engine.processors.detector import process_detectors
from sentry.workflow_engine.types import DetectorType
from tests.sentry.anomaly_detection.test_helpers import anomaly_decision

DETECTED_AT = datetime(2024, 3, 1, 3, 10, tzinfo=UTC)
EVIDENCE = {
    "signal": "failed_requests",
    "change_type": "spike",
    "started_at": "2024-03-01T03:04:00+00:00",
    "issue_ids": [7],
}


class StartAnomalyInvestigationTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(
            self.feature(
                [
                    FEATURE,
                    "organizations:seer-automations",
                    "organizations:service-accounts",
                    "organizations:investigations",
                ]
            )
        )
        self.organization.flags.allow_joinleave = True
        self.organization.save()
        self.detector = self.create_detector(project=self.project)
        self.requests: list[dict[str, Any]] = []

    def start(self, **kwargs: Any) -> None:
        with outbox_runner():
            start_anomaly_investigation(
                **{
                    "detector_id": self.detector.id,
                    "occurrence_id": "occ-1",
                    "title": "Failed requests rose on /checkout",
                    "subtitle": "12x the previous hour",
                    "evidence": EVIDENCE,
                    "evidence_lines": ["Actual: 120/min", "Expected: 10/min"],
                    "detected_at": DETECTED_AT.isoformat(),
                    "environment": "production",
                    **kwargs,
                }
            )

    def seer(self, status: int = 201, *, save_run: bool = True) -> AbstractContextManager[object]:
        def respond(method: str, path: str, *, operation: str, data: Any) -> Response:
            assert (method, path) == ("POST", "/runs")
            viewer = get_viewer_context()
            assert viewer is not None
            self.requests.append({"data": data, "viewer": viewer})
            if status < 300 and save_run:
                # Seer saves the workflow run in Sentry before it answers.
                create_run(
                    self.organization,
                    {
                        "id": str(uuid4()),
                        "request_id": data["requestId"],
                        "workflow_id": str(uuid4()),
                        "input": data["input"],
                        "organization_id": self.organization.id,
                        "execution_identity": {
                            "actor_type": viewer.actor.type,
                            "actor_id": viewer.actor.actor_id,
                            "organization_id": self.organization.id,
                        },
                        "max_attempts": 1,
                        "status": "succeeded",
                    },
                    {
                        "name": data["workflow"],
                        "nodes": {"scan": {}},
                        "output": "$scan",
                        "notebook": True,
                    },
                    [],
                    {"projectIds": data["input"]["projectIds"]},
                )
            return Response({"id": "run"}, status=status)

        return patch(
            "sentry.seer.workflows.anomaly_investigation.forward_workflow_request",
            side_effect=respond,
        )

    def automation(self) -> SeerWorkflowConfig:
        return SeerWorkflowConfig.objects.get(
            organization_id=self.organization.id,
            strategy=SeerWorkflowStrategy.ANOMALY_INVESTIGATION,
        )

    def test_creates_the_automation_and_runs_as_its_account(self) -> None:
        with self.seer():
            self.start()

        config = self.automation()
        assert config.service_account_id is not None
        assert AnomalyInvestigationDefinition.is_enabled(config)
        (request,) = self.requests
        assert request["viewer"].actor.type == ActorType.SERVICE_ACCOUNT
        assert request["viewer"].actor.actor_id == config.service_account_id
        assert request["viewer"].organization_id == self.organization.id
        body = request["data"]
        assert body["workflow"] == "anomaly_verification_then_full"
        assert body["input"]["detectorId"] == self.detector.id
        assert body["input"]["seed"]["evidence"] == EVIDENCE
        run = SeerWorkflowRun.objects.get(workflow_config=config)
        assert run.source == SeerWorkflowRunSource.DETECTOR
        assert run.trigger_key == f"anomaly:{self.detector.id}:occ-1"
        assert run.status == SeerWorkflowRunStatus.COMPLETE

    def test_reuses_the_automation_and_each_anomalys_run(self) -> None:
        with self.seer():
            self.start()
            self.start()
            self.start(occurrence_id="occ-2")

        config = self.automation()
        assert SeerWorkflowRun.objects.filter(workflow_config=config).count() == 2
        ids = [request["data"]["requestId"] for request in self.requests]
        assert len(ids) == 2
        assert ids[0] != ids[1]

    def test_detector_open_reaches_the_named_workflow(self) -> None:
        detector = self.create_detector(
            project=self.project, type=DetectorType.ANOMALY_DETECTION.value, config={}
        )
        decision = anomaly_decision(self.project.id, DETECTED_AT)
        packet = DataPacket(
            source_id=str(detector.id),
            packet=MinuteDecisions(minute=DETECTED_AT, decisions={decision.group_key: decision}),
        )
        with self.seer(), self.tasks(), outbox_runner():
            process_detectors(packet, [detector])
            process_detectors(packet, [detector])

        (request,) = self.requests
        body = request["data"]
        assert body["workflow"] == "anomaly_verification_then_full"
        assert body["input"]["projectIds"] == [self.project.id]
        assert body["input"]["detectorId"] == detector.id
        assert body["input"]["seed"]["groupKey"] == decision.group_key
        assert body["input"]["seed"]["evidence"] == decision.evidence
        assert request["viewer"].actor.type == ActorType.SERVICE_ACCOUNT
        config = self.automation()
        run = WorkflowRun.objects.get(organization=self.organization, request_id=body["requestId"])
        assert (
            run.service_account_id == config.service_account_id == request["viewer"].actor.actor_id
        )
        link = SeerWorkflowOutputLink.objects.get(execution__run__workflow_config=config)
        assert link.notebook_id == run.checkpoint["notebook_id"]
        assert link.notebook is not None
        assert link.notebook.created_by_service_account_id == config.service_account_id

    def test_respects_a_disabled_automation(self) -> None:
        with self.seer():
            self.start()
        config = self.automation()
        assert config.backing_workflow is not None
        config.backing_workflow.update(enabled=False)

        with self.seer():
            self.start(occurrence_id="occ-2")

        assert len(self.requests) == 1

    def test_skips_a_project_outside_the_automation(self) -> None:
        with self.seer():
            self.start()
        other = self.create_project(organization=self.organization)
        with SeerWorkflow(
            config_id=self.automation().id, organization_id=self.organization.id
        ).update_config() as update:
            update.set_scope(SelectedProjects((other.id,)))

        with self.seer():
            self.start(occurrence_id="occ-2")

        assert len(self.requests) == 1

    def test_waits_for_the_automations_service_account(self) -> None:
        with self.seer():
            self.start()
        self.automation().update(service_account_id=None)

        with self.seer(), pytest.raises(AutomationNotReady):
            self.start(occurrence_id="occ-2")

        assert len(self.requests) == 1

    def test_does_nothing_without_the_feature(self) -> None:
        with self.feature({FEATURE: False}), self.seer():
            self.start()
        assert self.requests == []
        assert not SeerWorkflowConfig.objects.filter(organization_id=self.organization.id).exists()

    def test_skips_an_inactive_project(self) -> None:
        self.project.update(status=ObjectStatus.PENDING_DELETION)
        with self.seer():
            self.start()
        assert self.requests == []

    def test_retries_when_seer_is_unavailable(self) -> None:
        with self.seer(status=502), pytest.raises(SeerUnavailable):
            self.start()
        run = SeerWorkflowRun.objects.get(workflow_config=self.automation())
        assert run.status == SeerWorkflowRunStatus.RUNNING

        with self.seer():
            self.start()

        assert len(self.requests) == 2
        assert self.requests[0]["data"]["requestId"] == self.requests[1]["data"]["requestId"]
        run.refresh_from_db()
        assert run.status == SeerWorkflowRunStatus.COMPLETE

    def test_does_not_retry_a_rejected_run(self) -> None:
        with self.seer(status=400):
            self.start()
        assert len(self.requests) == 1
        run = SeerWorkflowRun.objects.get(workflow_config=self.automation())
        assert run.status == SeerWorkflowRunStatus.FAILED

    def test_retries_when_seer_has_not_saved_the_run(self) -> None:
        with self.seer(save_run=False), pytest.raises(SeerUnavailable):
            self.start()
        run = SeerWorkflowRun.objects.get(workflow_config=self.automation())
        assert run.status == SeerWorkflowRunStatus.RUNNING

        with self.seer():
            self.start()

        run.refresh_from_db()
        assert run.status == SeerWorkflowRunStatus.COMPLETE

    def test_skips_an_automation_deleted_while_starting(self) -> None:
        with (
            self.seer(),
            patch(
                "sentry.seer.workflows.anomaly_investigation.lock_config",
                side_effect=SeerWorkflowConfig.DoesNotExist,
            ),
        ):
            self.start()

        assert self.requests == []
        assert not SeerWorkflowRun.objects.exists()


def test_workflow_input_windows() -> None:
    value = build_workflow_input(
        detector_id=1,
        project_id=2,
        project_slug="checkout",
        title="Failed requests rose",
        subtitle="",
        evidence=EVIDENCE,
        evidence_lines=[],
        detected_at=DETECTED_AT,
        environment=None,
    )
    assert value["type"] == "breached_metric"
    assert value["monitor"]["dataset"] == "spans"
    assert value["monitor"]["direction"] == "above"
    assert value["analysisWindow"] == {
        "baselineStart": "2024-03-01T02:04:00+00:00",
        "breachStart": "2024-03-01T03:04:00+00:00",
        "end": "2024-03-01T03:11:00+00:00",
    }


def test_workflow_input_falls_back_when_the_start_is_missing() -> None:
    value = build_workflow_input(
        detector_id=1,
        project_id=2,
        project_slug="checkout",
        title="Errors dropped",
        subtitle="",
        evidence={"signal": "errors", "change_type": "drop"},
        evidence_lines=[],
        detected_at=DETECTED_AT,
        environment=None,
    )
    assert value["openPeriod"]["start"] == "2024-03-01T03:05:00+00:00"
    assert value["monitor"]["direction"] == "below"
