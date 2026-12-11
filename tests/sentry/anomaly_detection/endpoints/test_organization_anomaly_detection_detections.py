from typing import Any
from uuid import uuid4

from sentry.investigations.models import WorkflowRun
from sentry.notebooks.models import Notebook, NotebookSourceType
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.features import with_feature
from sentry.workflow_engine.models import Detector
from sentry.workflow_engine.types import DetectorType


@with_feature("organizations:anomaly-detector")
class OrganizationAnomalyDetectionDetectionsTest(APITestCase):
    endpoint = "sentry-api-0-organization-anomaly-detection-detections"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)
        self.detector = self.create_detector(
            project=self.project, type=DetectorType.ANOMALY_DETECTION.value
        )

    def anomaly_input(self, detector: Detector) -> dict[str, Any]:
        return {
            "type": "anomaly",
            "detector_id": detector.id,
            "project_ids": [detector.project_id],
            "environment": "production",
            "group_key": "group-1",
            "urgency": "high",
            "detected_at": "2024-01-01T12:00:00+00:00",
            "evidence": {
                "signal": "endpoints",
                "change_type": "slowdown",
                "started_at": "2024-01-01T11:57:00+00:00",
                "actual": 1200.5,
                "expected": 400,
                "confidence": 4.8,
                "metric": "p95_duration",
                "dimension_value": "/api/checkout",
                "series": {"dataset": "spans", "aggregate": "p95(span.duration)", "query": ""},
            },
        }

    def create_investigation(self, detector: Detector) -> tuple[Notebook, WorkflowRun]:
        occurrence_id = uuid4()
        anomaly = self.anomaly_input(detector)
        notebook = self.create_notebook(
            organization=self.organization,
            title="Investigating p95 slowdown",
            source_type=NotebookSourceType.DETECTOR,
            source_key=occurrence_id.hex,
            source_revision=1,
            source={
                "type": NotebookSourceType.DETECTOR,
                "ref": {"detectorId": detector.id, "occurrenceId": occurrence_id.hex},
                "snapshot": {
                    "type": "anomaly",
                    "detector_id": detector.id,
                    "project_ids": anomaly["project_ids"],
                    "environment": "production",
                    "evidence": {
                        "signal": "endpoints",
                        "change_type": "slowdown",
                        "metric": "p95_duration",
                        "dimension_value": "/api/checkout",
                    },
                },
            },
        )
        run = self.create_workflow_run(organization=self.organization, user=self.user)
        run.update(
            request_id=occurrence_id,
            checkpoint={**run.checkpoint, "input": anomaly, "status": "succeeded"},
        )
        return notebook, run

    def test_returns_detection_evidence_and_outcome(self) -> None:
        notebook, run = self.create_investigation(self.detector)
        self.create_detector_state(
            detector=self.detector, detector_group_key="group-1", is_triggered=True
        )
        self.create_workflow_node_run(
            run,
            "judge",
            {
                "input": {"hypothesis": {"statement": "A deploy slowed checkout"}},
                "output_schema": "HypothesisJudgmentArtifact",
                "output": {"verdict": "supported", "confidence": 0.7},
            },
        )

        response = self.get_success_response(
            self.organization.slug, qs_params={"investigationId": notebook.id}
        )

        assert response.data == {
            "groupKey": "group-1",
            "projectId": str(self.project.id),
            "detectorId": str(self.detector.id),
            "environment": "production",
            "urgency": "high",
            "isOpen": True,
            "detectedAt": "2024-01-01T12:00:00+00:00",
            "evidence": {
                "signal": "endpoints",
                "changeType": "slowdown",
                "metric": "p95_duration",
                "dimensionValue": "/api/checkout",
                "startedAt": "2024-01-01T11:57:00+00:00",
                "actual": 1200.5,
                "expected": 400.0,
                "confidence": 4.8,
            },
            "investigation": {
                "id": str(notebook.id),
                "title": "Investigating p95 slowdown",
                "runId": str(run.uuid),
                "status": "succeeded",
                "createdAt": notebook.date_added.isoformat(),
                "judgments": [
                    {
                        "statement": "A deploy slowed checkout",
                        "verdict": "supported",
                        "confidence": 0.7,
                    }
                ],
            },
            "seriesQuery": {"dataset": "spans", "aggregate": "p95(span.duration)", "query": ""},
        }

    def test_falls_back_to_notebook_snapshot_without_run(self) -> None:
        notebook, run = self.create_investigation(self.detector)
        run.delete()

        response = self.get_success_response(
            self.organization.slug, qs_params={"investigationId": notebook.id}
        )

        assert response.data["groupKey"] is None
        assert response.data["isOpen"] is None
        assert response.data["evidence"]["signal"] == "endpoints"
        assert response.data["evidence"]["actual"] is None
        assert response.data["investigation"]["runId"] is None

    def test_requires_investigation_id(self) -> None:
        self.get_error_response(self.organization.slug, status_code=400)

    def test_manual_investigation_not_found(self) -> None:
        notebook = self.create_notebook(organization=self.organization, title="Manual")

        self.get_error_response(
            self.organization.slug, qs_params={"investigationId": notebook.id}, status_code=404
        )

    def test_other_organization_not_found(self) -> None:
        other_project = self.create_project(organization=self.create_organization())
        detector = self.create_detector(
            project=other_project, type=DetectorType.ANOMALY_DETECTION.value
        )
        notebook, _ = self.create_investigation(detector)
        notebook.update(organization=other_project.organization)

        self.get_error_response(
            self.organization.slug, qs_params={"investigationId": notebook.id}, status_code=404
        )

    def test_project_access_required(self) -> None:
        self.organization.update(flags=0)  # Members can't see projects outside their teams.
        project = self.create_project(organization=self.organization, teams=[])
        detector = self.create_detector(project=project, type=DetectorType.ANOMALY_DETECTION.value)
        notebook, _ = self.create_investigation(detector)
        member = self.create_user()
        self.create_member(user=member, organization=self.organization, role="member")
        self.login_as(member)

        self.get_error_response(
            self.organization.slug, qs_params={"investigationId": notebook.id}, status_code=403
        )

    def test_requires_feature(self) -> None:
        notebook, _ = self.create_investigation(self.detector)

        with self.feature({"organizations:anomaly-detector": False}):
            self.get_error_response(
                self.organization.slug,
                qs_params={"investigationId": notebook.id},
                status_code=404,
            )
