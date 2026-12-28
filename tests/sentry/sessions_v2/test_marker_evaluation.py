"""Health marker evaluation with the Snuba RPCs mocked: these never touch ClickHouse."""

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock, patch
from uuid import uuid4

from sentry.search.events.types import SnubaParams
from sentry.sessions_v2 import marker_evaluation
from sentry.sessions_v2.models import HealthMarker, HealthMarkerKind
from sentry.telemetry_classifiers.models import TelemetryClassifier
from sentry.telemetry_classifiers.types import TelemetryClassifierStatus
from sentry.testutils.cases import TestCase

MODULE = "sentry.sessions_v2.marker_evaluation"
SESSION_A = str(uuid4())
SESSION_B = str(uuid4())
FRUSTRATED = "tags[sentry.enrichment.user_frustrated,number]:>=0.8"


class MarkerTestCase(TestCase):
    def setUp(self) -> None:
        super().setUp()
        now = datetime.now(UTC)
        self.params = SnubaParams(
            start=now - timedelta(days=1),
            end=now,
            organization=self.organization,
            projects=[self.project],
        )

    def create_classifier(self, **kwargs: Any) -> TelemetryClassifier:
        defaults: dict[str, Any] = {
            "name": "User frustrated",
            "result_attribute": "user_frustrated",
            "prebuilt_classifier_key": "conversation_frustrated_user",
        }
        return self.create_telemetry_classifier(**{**defaults, **kwargs})


class ApplicableMarkersTest(MarkerTestCase):
    def test_defaults_saved_and_classifiers(self) -> None:
        other_project = self.create_project(organization=self.organization)
        org_wide = HealthMarker.objects.create(
            organization=self.organization, name="Checkout", query="flags.new_checkout:true"
        )
        HealthMarker.objects.create(
            organization=self.organization,
            project=other_project,
            name="Elsewhere",
            query="session.errors:>0",
        )
        mine = HealthMarker.objects.create(
            organization=self.organization,
            project=self.project,
            name="Frustrated",
            query=FRUSTRATED,
            kind=HealthMarkerKind.CONVERSATION,
        )
        self.create_classifier()
        self.create_classifier(
            name="Off",
            result_attribute="agent_refused",
            prebuilt_classifier_key="conversation_refusal",
            status=TelemetryClassifierStatus.DISABLED,
        )

        markers = marker_evaluation.applicable_markers(self.organization, [self.project.id])

        assert [m.id for m in markers] == [
            "crashed",
            "anr",
            "errored",
            "unhandled",
            str(org_wide.id),
            str(mine.id),
            "classifier:user_frustrated",
        ]
        # A verdict is a row of the session it is about, so a classifier marks sessions.
        classifier = markers[-1]
        assert classifier.kind == HealthMarkerKind.SESSION
        assert classifier.query == "classifier.user_frustrated:true"
        assert classifier.project_id == self.project.id

    def test_classifier_markers_leave_out_praise_and_merge_projects(self) -> None:
        other_project = self.create_project(organization=self.organization)
        self.create_classifier()
        self.create_classifier(project=other_project)
        self.create_classifier(
            name="Praise",
            result_attribute="user_praised_agent",
            prebuilt_classifier_key="conversation_user_praise",
        )

        markers = marker_evaluation.classifier_markers([self.project.id, other_project.id])

        assert [(m.id, m.project_id) for m in markers] == [("classifier:user_frustrated", None)]

    def test_invalid_queries_are_skipped(self) -> None:
        markers = [
            marker_evaluation.MarkerSpec("a", "A", "session.status:crashed", "session"),
            marker_evaluation.MarkerSpec("b", "B", "session.errors:>abc", "session"),
            marker_evaluation.MarkerSpec("c", "C", "has:`x`", "session"),
            marker_evaluation.MarkerSpec("d", "D", FRUSTRATED, "conversation"),
        ]
        assert [m.id for m in marker_evaluation.valid_markers(self.params, markers)] == ["a", "d"]


@patch(f"{MODULE}.EnrichmentAttributes.run_table_query")
@patch(f"{MODULE}.Sessions.run_table_query")
class FetchSessionMarkerHitsTest(MarkerTestCase):
    def test_session_and_conversation_markers(
        self, sessions: MagicMock, enrichment: MagicMock
    ) -> None:
        saved = HealthMarker.objects.create(
            organization=self.organization,
            project=self.project,
            name="Frustrated",
            query=FRUSTRATED,
            kind=HealthMarkerKind.CONVERSATION,
        )
        sessions.return_value = {
            "data": [
                {
                    "session.id": SESSION_A.replace("-", ""),
                    "count_unique_if(`session.status:crashed`,session.id)": 1,
                    "count_unique_if(`session.status:errored`,session.id)": 1,
                },
                {
                    "session.id": SESSION_B,
                    "count_unique_if(`session.status:crashed`,session.id)": 0,
                },
            ]
        }
        enrichment.return_value = {
            "data": [
                {
                    "sentry.session_id": SESSION_B,
                    f"count_unique_if(`{FRUSTRATED}`,sentry.session_id)": 1,
                }
            ]
        }

        hits = marker_evaluation.fetch_session_marker_hits(
            self.params,
            [SESSION_A, SESSION_B],
            {SESSION_A: self.project.id, SESSION_B: self.project.id},
        )

        assert hits == {SESSION_A: ["crashed", "errored"], SESSION_B: [str(saved.id)]}
        session_kwargs = sessions.call_args.kwargs
        assert session_kwargs["query_string"] == f'session.id:["{SESSION_A}", "{SESSION_B}"]'
        assert (
            "count_unique_if(`session.status:abnormal`,session.id)"
            in (session_kwargs["selected_columns"])
        )
        enrichment_kwargs = enrichment.call_args.kwargs
        assert enrichment_kwargs["query_string"].startswith("sentry.session_id:[")
        assert enrichment_kwargs["selected_columns"] == [
            "sentry.session_id",
            f"count_unique_if(`{FRUSTRATED}`,sentry.session_id)",
        ]

    def test_classifier_hits_are_markers(self, sessions: MagicMock, enrichment: MagicMock) -> None:
        self.create_classifier()
        column = "count_unique_if(`classifier.user_frustrated:true`,session.id)"
        sessions.return_value = {"data": [{"session.id": SESSION_A, column: 1}]}

        hits = marker_evaluation.fetch_session_marker_hits(
            self.params, [SESSION_A], {SESSION_A: self.project.id}
        )

        assert hits == {SESSION_A: ["classifier:user_frustrated"]}
        assert column in sessions.call_args.kwargs["selected_columns"]
        enrichment.assert_not_called()

    def test_project_markers_only_mark_their_project(
        self, sessions: MagicMock, enrichment: MagicMock
    ) -> None:
        other = self.create_project(organization=self.organization)
        self.params.projects = [self.project, other]
        marker = HealthMarker.objects.create(
            organization=self.organization,
            project=self.project,
            name="Mine",
            query="session.errors:>0",
        )
        column = "count_unique_if(`session.errors:>0`,session.id)"
        sessions.return_value = {
            "data": [{"session.id": SESSION_A, column: 1}, {"session.id": SESSION_B, column: 1}]
        }

        hits = marker_evaluation.fetch_session_marker_hits(
            self.params, [SESSION_A, SESSION_B], {SESSION_A: self.project.id, SESSION_B: other.id}
        )

        assert hits == {SESSION_A: [str(marker.id)], SESSION_B: []}
        enrichment.assert_not_called()

    def test_failures_leave_markers_out(self, sessions: MagicMock, enrichment: MagicMock) -> None:
        self.create_classifier()
        sessions.side_effect = Exception("boom")
        enrichment.side_effect = Exception("boom")

        assert marker_evaluation.fetch_session_marker_hits(
            self.params, [SESSION_A], {SESSION_A: self.project.id}
        ) == {SESSION_A: []}

    def test_no_sessions_no_queries(self, sessions: MagicMock, enrichment: MagicMock) -> None:
        assert marker_evaluation.fetch_session_marker_hits(self.params, [], {}) == {}
        sessions.assert_not_called()
        enrichment.assert_not_called()
