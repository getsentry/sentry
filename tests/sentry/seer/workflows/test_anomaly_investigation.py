from contextlib import AbstractContextManager
from datetime import UTC, datetime
from typing import Any
from unittest.mock import patch

import pytest
from rest_framework.response import Response

from sentry.constants import ObjectStatus
from sentry.seer.workflows.anomaly_investigation import (
    FEATURE,
    SeerUnavailable,
    build_workflow_input,
    start_anomaly_investigation,
)
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.outbox import outbox_runner
from sentry.viewer_context import ActorType, get_viewer_context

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
        self.enterContext(self.feature("organizations:service-accounts"))
        self.enterContext(self.feature("organizations:investigations"))
        self.organization.flags.allow_joinleave = True
        self.organization.save()
        with outbox_runner():
            self.account = self.create_service_account(
                organization=self.organization, project_ids=[self.project.id]
            )
        self.detector = self.create_detector(project=self.project)
        self.requests: list[dict[str, Any]] = []

    def start(self, **kwargs: Any) -> None:
        start_anomaly_investigation(
            **{
                "detector_id": self.detector.id,
                "service_account_id": self.account.id,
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

    def seer(self, status: int = 201) -> AbstractContextManager[object]:
        def respond(method: str, path: str, *, operation: str, data: Any) -> Response:
            viewer = get_viewer_context()
            assert viewer is not None
            self.requests.append({"data": data, "viewer": viewer})
            return Response({"id": "run"}, status=status)

        return patch(
            "sentry.seer.workflows.anomaly_investigation.forward_workflow_request",
            side_effect=respond,
        )

    @with_feature(FEATURE)
    def test_starts_the_fast_step_workflow_as_the_service_account(self) -> None:
        with self.seer():
            self.start()

        (request,) = self.requests
        assert request["viewer"].actor.type == ActorType.SERVICE_ACCOUNT
        assert request["viewer"].actor.actor_id == self.account.id
        assert request["viewer"].organization_id == self.organization.id
        body = request["data"]
        assert body["workflow"] == "adv2_fast_then_full"
        assert body["input"]["detectorId"] == self.detector.id
        assert body["input"]["seed"]["evidence"] == EVIDENCE

    @with_feature(FEATURE)
    def test_retries_reuse_the_same_run(self) -> None:
        with self.seer():
            self.start()
            self.start()
            self.start(occurrence_id="occ-2")

        ids = [request["data"]["requestId"] for request in self.requests]
        assert ids[0] == ids[1]
        assert ids[2] != ids[0]

    def test_does_nothing_without_the_feature(self) -> None:
        with self.seer():
            self.start()
        assert self.requests == []

    @with_feature(FEATURE)
    def test_skips_an_unknown_service_account(self) -> None:
        with self.seer():
            self.start(service_account_id=self.account.id + 1000)
        assert self.requests == []

    @with_feature(FEATURE)
    def test_skips_an_inactive_project(self) -> None:
        self.project.update(status=ObjectStatus.PENDING_DELETION)
        with self.seer():
            self.start()
        assert self.requests == []

    @with_feature(FEATURE)
    def test_retries_when_seer_is_unavailable(self) -> None:
        with self.seer(status=502), pytest.raises(SeerUnavailable):
            self.start()

    @with_feature(FEATURE)
    def test_does_not_retry_a_rejected_run(self) -> None:
        with self.seer(status=400):
            self.start()
        assert len(self.requests) == 1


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
