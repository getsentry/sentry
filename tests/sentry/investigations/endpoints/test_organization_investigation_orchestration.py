from __future__ import annotations

from datetime import timedelta

from django.urls import reverse
from django.utils import timezone

from sentry.investigations.models import (
    InvestigationOrchestrationRun,
)
from sentry.notebooks.models import Notebook
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.features import with_feature

FEATURE = "organizations:investigations"


@with_feature(FEATURE)
class OrganizationInvestigationOrchestrationTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)

    def create_agentic(self) -> tuple[Notebook, InvestigationOrchestrationRun]:
        return self.create_legacy_investigation(self.organization, self.user)

    def orchestration_url(self, investigation_id: int | str) -> str:
        return reverse(
            "sentry-api-0-organization-investigation-orchestration",
            kwargs={
                "organization_id_or_slug": self.organization.slug,
                "notebook_id": investigation_id,
            },
        )

    def test_returns_the_stored_projection(self) -> None:
        investigation, run = self.create_agentic()

        response = self.client.get(self.orchestration_url(investigation.id))

        assert response.status_code == 200, response.data
        assert response.data["investigationId"] == str(investigation.id)
        assert response.data["runId"] is None
        assert response.data["sourceType"] == "manual"
        assert response.data["phase"] == "broad_scan"
        assert response.data["status"] == "pending"
        assert response.data["workflowVersion"] == 1
        assert response.data["generation"] == 1
        assert response.data["notebookRevision"] == 0
        assert response.data["heartbeatAt"] is None
        assert response.data["updatedAt"] == run.date_updated
        assert response.data["hypotheses"] == []
        assert response.data["broadScan"]["status"] == "queued"
        assert response.data["pendingInput"] is None
        assert response.data["report"]["revision"] == 0
        assert response.data["report"]["notebookRevision"] == 0
        assert "startedAt" not in response.data
        assert "activeTimeElapsedSeconds" not in response.data

    def test_timing_survives_reads_with_a_fresh_server_anchor(self) -> None:
        investigation, run = self.create_agentic()
        start = timezone.now() - timedelta(seconds=30)
        timing = {
            "startedAt": start.isoformat(),
            "finishedAt": None,
            "activeSince": (start + timedelta(seconds=20)).isoformat(),
            "activeTimeElapsedSeconds": 5.5,
        }
        run.update(status="processing", projection={**run.projection, **timing})
        url = self.orchestration_url(investigation.id)
        first = self.client.get(url)
        second = self.client.get(url)
        assert first.status_code == second.status_code == 200
        assert {key: second.data[key] for key in timing} == timing
        assert second.data["serverTime"] > first.data["serverTime"]
        run.refresh_from_db()
        assert "serverTime" not in run.projection

    def test_terminal_timing_is_not_replaced_by_update_time(self) -> None:
        investigation, run = self.create_agentic()
        finished = "2025-01-01T00:05:00Z"
        timing = {
            "startedAt": "2025-01-01T00:00:00Z",
            "finishedAt": finished,
            "activeSince": None,
            "activeTimeElapsedSeconds": 72.5,
        }
        run.update(status="completed", projection={**run.projection, **timing})
        response = self.client.get(self.orchestration_url(investigation.id))
        assert response.status_code == 200
        assert {key: response.data[key] for key in timing} == timing
        assert response.data["updatedAt"] != finished

    def test_prefers_the_run_columns_over_the_stored_projection(self) -> None:
        investigation, run = self.create_agentic()
        heartbeat = timezone.now()
        # The stored projection keeps its creation-time scalars; the columns move on.
        run.update(
            phase="investigating",
            status="processing",
            workflow_version=3,
            generation=2,
            notebook_revision=7,
            heartbeat_at=heartbeat,
        )
        assert run.projection["phase"] == "broad_scan"
        assert run.projection["workflowVersion"] == 1

        response = self.client.get(self.orchestration_url(investigation.id))

        assert response.status_code == 200, response.data
        assert response.data["phase"] == "investigating"
        assert response.data["status"] == "processing"
        assert response.data["workflowVersion"] == 3
        assert response.data["generation"] == 2
        assert response.data["notebookRevision"] == 7
        assert response.data["heartbeatAt"] == heartbeat
        # The report's notebook revision is overlaid too, not just the top-level one.
        assert response.data["report"]["notebookRevision"] == 7

    def test_reports_seers_run_id_once_seer_accepts_the_run(self) -> None:
        investigation, run = self.create_agentic()
        seer_run = self.create_seer_run(organization=self.organization, seer_run_state_id=4242)
        run.update(seer_run=seer_run)

        response = self.client.get(self.orchestration_url(investigation.id))

        assert response.status_code == 200, response.data
        assert response.data["runId"] == "4242"
        assert response.data["runId"] != str(seer_run.id)

    def test_reports_no_run_id_while_the_seer_run_is_still_mirroring(self) -> None:
        investigation, run = self.create_agentic()
        run.update(seer_run=self.create_seer_run(organization=self.organization))

        response = self.client.get(self.orchestration_url(investigation.id))

        assert response.status_code == 200, response.data
        assert response.data["runId"] is None

    def test_returns_not_found_for_an_investigation_without_a_run(self) -> None:
        investigation = self.create_notebook(
            organization=self.organization, created_by=self.user, title="Manual"
        )

        assert self.client.get(self.orchestration_url(investigation.id)).status_code == 404

    def test_returns_not_found_for_an_unknown_investigation(self) -> None:
        assert self.client.get(self.orchestration_url(2**32)).status_code == 404
