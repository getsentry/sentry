from datetime import timedelta
from uuid import uuid4

from django.utils import timezone

from sentry.notebooks.models import NotebookSourceType
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.features import with_feature
from sentry.workflow_engine.models import AnomalyDetectionEvent
from sentry.workflow_engine.models.anomaly_detection_event import AnomalyEventStatus


@with_feature("organizations:anomaly-detector")
class OrganizationAnomalyDetectionEventsTest(APITestCase):
    endpoint = "sentry-api-0-organization-anomaly-detection-events"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)
        self.now = timezone.now()

    def _event(
        self, group_key: str, status: str, *, started_ago: timedelta, project=None
    ) -> AnomalyDetectionEvent:
        started_at = self.now - started_ago
        return AnomalyDetectionEvent.objects.create(
            organization=self.organization,
            project=project or self.project,
            group_key=group_key,
            status=status,
            reason="routine" if status == AnomalyEventStatus.RULED_OUT else None,
            title="Endpoint latency increased",
            environment="production",
            signal="endpoints",
            metric="p95_duration",
            dimension_value="/api/checkout",
            change_type="slowdown",
            actual=900.0,
            expected=300.0,
            started_at=started_at,
            detected_at=started_at,
        )

    def test_lists_every_status_newest_first(self) -> None:
        self._event("old", AnomalyEventStatus.RESOLVED, started_ago=timedelta(hours=5))
        self._event("new", AnomalyEventStatus.OPEN, started_ago=timedelta(hours=1))
        self._event("middle", AnomalyEventStatus.RULED_OUT, started_ago=timedelta(hours=3))

        response = self.get_success_response(self.organization.slug)
        assert [row["groupKey"] for row in response.data] == ["new", "middle", "old"]
        assert response.data[1]["status"] == "ruled_out"
        assert response.data[1]["reason"] == "routine"
        assert response.data[1]["dimensionValue"] == "/api/checkout"

    def test_filters_by_status_and_reports_total(self) -> None:
        self._event("a", AnomalyEventStatus.RULED_OUT, started_ago=timedelta(hours=1))
        self._event("b", AnomalyEventStatus.RULED_OUT, started_ago=timedelta(hours=2))
        self._event("c", AnomalyEventStatus.OPEN, started_ago=timedelta(hours=3))

        response = self.get_success_response(self.organization.slug, status="ruled_out", per_page=1)
        assert [row["groupKey"] for row in response.data] == ["a"]
        assert response["X-Hits"] == "2"

    def test_stats_period_drops_old_events_but_keeps_ongoing(self) -> None:
        self._event("recent", AnomalyEventStatus.RESOLVED, started_ago=timedelta(hours=2))
        self._event("stale", AnomalyEventStatus.RESOLVED, started_ago=timedelta(days=3))
        self._event("stale-open", AnomalyEventStatus.OPEN, started_ago=timedelta(days=3))

        response = self.get_success_response(self.organization.slug, statsPeriod="24h")
        assert {row["groupKey"] for row in response.data} == {"recent", "stale-open"}

    def test_excludes_other_organizations_and_inaccessible_projects(self) -> None:
        other_org = self.create_organization()
        other_project = self.create_project(organization=other_org)
        AnomalyDetectionEvent.objects.create(
            organization=other_org,
            project=other_project,
            group_key="other-org",
            status=AnomalyEventStatus.OPEN,
            title="x",
            signal="endpoints",
            metric="p95_duration",
            change_type="slowdown",
            started_at=self.now,
            detected_at=self.now,
        )
        self._event("mine", AnomalyEventStatus.OPEN, started_ago=timedelta(hours=1))

        response = self.get_success_response(self.organization.slug)
        assert [row["groupKey"] for row in response.data] == ["mine"]

    def test_rejects_unknown_status(self) -> None:
        self.get_error_response(self.organization.slug, status="bogus", status_code=400)

    def test_requires_feature(self) -> None:
        with self.feature({"organizations:anomaly-detector": False}):
            self.get_error_response(self.organization.slug, status_code=404)

    def test_links_reported_anomalies_to_their_investigation(self) -> None:
        self._event("investigated", AnomalyEventStatus.OPEN, started_ago=timedelta(hours=1))
        self._event(
            "no-investigation", AnomalyEventStatus.RULED_OUT, started_ago=timedelta(hours=2)
        )
        occurrence_id = uuid4()
        notebook = self.create_notebook(
            organization=self.organization,
            title="Investigating p95 slowdown",
            source_type=NotebookSourceType.DETECTOR,
            source_key=occurrence_id.hex,
            source_revision=1,
            source={"type": NotebookSourceType.DETECTOR, "snapshot": {}},
        )
        run = self.create_workflow_run(organization=self.organization, user=self.user)
        run.update(
            request_id=occurrence_id,
            checkpoint={
                **run.checkpoint,
                "input": {"type": "anomaly", "group_key": "investigated"},
            },
        )

        response = self.get_success_response(self.organization.slug)
        by_key = {row["groupKey"]: row["investigationId"] for row in response.data}
        assert by_key == {"investigated": str(notebook.id), "no-investigation": None}
