"""Release health from session rows, with Snuba mocked: these never touch Snuba or ClickHouse."""

from datetime import timedelta
from typing import Any
from unittest.mock import MagicMock, patch

from django.utils import timezone

from sentry.search.events.types import SnubaParams
from sentry.sessions_v2.models import HealthMarker, HealthMarkerKind
from sentry.sessions_v2.release_health import (
    fetch_release_adoption,
    fetch_release_health,
    previous_releases,
)
from sentry.telemetry_classifiers.types import TelemetryClassifierOutputType
from sentry.testutils.cases import TestCase
from sentry.utils.snuba import SnubaTSResult

MODULE = "sentry.sessions_v2.release_health"


def session_row(project_id: int, release: str, **values: Any) -> dict[str, Any]:
    return {
        "project.id": project_id,
        "release": release,
        "count_unique(session.id)": 100.0,
        "count_unique(user.id)": 40.0,
        "healthy_rate()": 0.9,
        "crash_free_rate()": 0.99,
        "healthy_user_rate()": 0.8,
        "crash_free_user_rate()": 0.95,
        **values,
    }


class PreviousReleasesTest(TestCase):
    def test_by_release_date_within_project(self) -> None:
        now = timezone.now()
        other = self.create_project()
        old = self.create_release(project=self.project, version="app@1.0", date_added=now)
        self.create_release(
            project=self.project, version="app@1.1", date_added=now + timedelta(hours=1)
        )
        current = self.create_release(
            project=self.project, version="app@2.0", date_added=now + timedelta(hours=2)
        )
        # A later-created release finalized before 2.0 still precedes it.
        self.create_release(
            project=self.project,
            version="app@1.9",
            date_added=now + timedelta(hours=3),
            date_released=now + timedelta(hours=1, minutes=30),
        )
        # Another project's release never counts.
        self.create_release(
            project=other, version="other@1.0", date_added=now + timedelta(hours=1, minutes=45)
        )
        current.add_project(other)

        result = previous_releases(
            self.organization.id,
            [
                (self.project.id, "app@2.0"),
                (other.id, "app@2.0"),
                (self.project.id, "app@1.0"),
                (self.project.id, "missing"),
            ],
        )

        assert result == {
            (self.project.id, "app@2.0"): "app@1.9",
            (other.id, "app@2.0"): "other@1.0",
        }
        assert old.version not in result.values()

    def test_one_query_for_every_release(self) -> None:
        now = timezone.now()
        projects = [self.project, self.create_project()]
        pairs = []
        for project in projects:
            for i in range(20):
                version = f"{project.slug}@{i}"
                self.create_release(
                    project=project, version=version, date_added=now + timedelta(minutes=i)
                )
                pairs.append((project.id, version))
        organization_id = self.organization.id

        with self.assertNumQueries(1):
            result = previous_releases(organization_id, pairs)

        assert len(result) == 2 * 19
        assert result[(projects[1].id, f"{projects[1].slug}@7")] == f"{projects[1].slug}@6"
        assert (self.project.id, f"{self.project.slug}@0") not in result

    def test_ties_on_the_date_go_to_the_newer_release(self) -> None:
        now = timezone.now()
        first = self.create_release(project=self.project, version="app@a", date_added=now)
        second = self.create_release(project=self.project, version="app@b", date_added=now)
        self.create_release(
            project=self.project, version="app@c", date_added=now + timedelta(hours=1)
        )
        assert second.id > first.id
        assert previous_releases(self.organization.id, [(self.project.id, "app@c")]) == {
            (self.project.id, "app@c"): "app@b"
        }

    def test_no_pairs(self) -> None:
        organization_id = self.organization.id
        with self.assertNumQueries(0):
            assert previous_releases(organization_id, []) == {}

    def test_another_organizations_release_is_not_read(self) -> None:
        other_org = self.create_organization()
        other_project = self.create_project(organization=other_org)
        now = timezone.now()
        self.create_release(project=other_project, version="app@2.0", date_added=now)
        self.create_release(project=self.project, version="app@1.0", date_added=now)
        # app@2.0 doesn't exist in this organization.
        assert previous_releases(self.organization.id, [(self.project.id, "app@2.0")]) == {}


class FetchReleaseHealthTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        now = timezone.now()
        self.create_release(project=self.project, version="app@1.0", date_added=now)
        self.create_release(
            project=self.project, version="app@2.0", date_added=now + timedelta(hours=1)
        )
        self.params = SnubaParams(
            start=now - timedelta(days=1),
            end=now,
            projects=[self.project],
            organization=self.organization,
        )

    @patch(f"{MODULE}.EnrichmentAttributes.run_table_query")
    @patch(f"{MODULE}.Sessions.run_table_query")
    @patch(f"{MODULE}.valid_markers", side_effect=lambda params, markers: list(markers))
    def test_rates_markers_and_previous_release(
        self, _valid: MagicMock, sessions: MagicMock, enrichment: MagicMock
    ) -> None:
        HealthMarker.objects.create(
            organization_id=self.organization.id,
            project_id=self.project.id,
            name="Checkout failed",
            query="flags.new_checkout:true session.errors:>0",
            kind=HealthMarkerKind.SESSION,
        )
        crashed = "marker_rate(`session.status:crashed`)"
        checkout = "marker_rate(`flags.new_checkout:true session.errors:>0`)"
        sessions.side_effect = [
            {"data": [session_row(self.project.id, "app@2.0", **{crashed: 0.02, checkout: 0.1})]},
            {"data": [session_row(self.project.id, "app@1.0", **{crashed: 0.01, checkout: 0.0})]},
        ]
        enrichment.return_value = {"data": []}

        rows = fetch_release_health(self.params, ["app@2.0"])

        assert len(rows) == 1
        row = rows[0]
        assert row["release"] == "app@2.0"
        assert row["projectId"] == self.project.id
        assert row["sessions"] == 100
        assert row["healthyRate"] == 0.9
        markers = {m["name"]: m["rate"] for m in row["markers"]}
        assert markers["Crashed"] == 0.02
        assert markers["Checkout failed"] == 0.1
        previous = row["previous"]
        assert previous is not None
        assert previous["release"] == "app@1.0"
        assert {m["name"]: m["rate"] for m in previous["markers"]}["Checkout failed"] == 0.0
        # The current release, then the previous one only.
        assert "app@2.0" in sessions.call_args_list[0].kwargs["query_string"]
        assert "app@1.0" in sessions.call_args_list[1].kwargs["query_string"]

    @patch(f"{MODULE}.EnrichmentAttributes.run_table_query")
    @patch(f"{MODULE}.Sessions.run_table_query")
    @patch(f"{MODULE}.valid_markers", side_effect=lambda params, markers: list(markers))
    def test_classifier_rates(
        self, _valid: MagicMock, sessions: MagicMock, enrichment: MagicMock
    ) -> None:
        self.create_telemetry_classifier(
            project=self.project,
            name="Agent not helpful",
            result_attribute="agent_not_helpful",
            prebuilt_classifier_key="conversation_agent_not_helpful",
        )
        matched = "count_unique_if(`classifier.agent_not_helpful:true`,session.id)"
        looked_at = "count_unique_if(`has:classifier.agent_not_helpful`,session.id)"
        sessions.return_value = {
            "data": [session_row(self.project.id, "app@2.0", **{matched: 10, looked_at: 40})]
        }
        enrichment.return_value = {"data": []}

        with patch(
            "sentry.sessions_v2.marker_evaluation.resolve_classifier_definition",
            return_value=MagicMock(
                output_type=TelemetryClassifierOutputType.BINARY, binary_threshold=0.5
            ),
        ):
            rows = fetch_release_health(self.params, ["app@2.0"], compare=False)

        assert matched in sessions.call_args.kwargs["selected_columns"]
        classifiers = rows[0]["classifiers"]
        assert classifiers == [
            {
                "attribute": "agent_not_helpful",
                "name": "Agent not helpful",
                "rate": 0.25,
                "sessions": 40,
            }
        ]
        assert rows[0]["previous"] is None

    @patch(f"{MODULE}.Sessions.run_table_query", return_value={"data": []})
    def test_no_releases(self, sessions: MagicMock) -> None:
        assert fetch_release_health(self.params, []) == []
        sessions.assert_not_called()


class FetchReleaseAdoptionTest(TestCase):
    @patch(f"{MODULE}.Sessions.run_timeseries_query")
    def test_share_of_project_sessions(self, timeseries: MagicMock) -> None:
        now = timezone.now()
        params = SnubaParams(
            start=now - timedelta(hours=2),
            end=now,
            projects=[self.project],
            organization=self.organization,
        )
        release_series = [
            {"time": 1000, "count_unique(session.id)": 5, "count_unique(user.id)": 3},
            {"time": 4600, "count_unique(session.id)": 0, "count_unique(user.id)": 0},
        ]
        all_series = [
            {"time": 1000, "count_unique(session.id)": 20},
            {"time": 4600, "count_unique(session.id)": 0},
        ]
        timeseries.side_effect = [
            SnubaTSResult({"data": release_series}, params.start, params.end, 3600),
            SnubaTSResult({"data": all_series}, params.start, params.end, 3600),
        ]

        points = fetch_release_adoption(params, "app@2.0", 3600)

        assert points == [
            {
                "timestamp": 1000,
                "sessions": 5,
                "users": 3,
                "projectSessions": 20,
                "adoption": 0.25,
            },
            {"timestamp": 4600, "sessions": 0, "users": 0, "projectSessions": 0, "adoption": None},
        ]
        assert timeseries.call_args_list[0].kwargs["query_string"] == 'release:"app@2.0"'
        assert timeseries.call_args_list[0].kwargs["params"].granularity_secs == 3600
