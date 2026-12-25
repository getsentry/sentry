from collections.abc import Sequence
from datetime import datetime, timedelta
from unittest.mock import patch

from sentry.anomaly_detection.contracts import (
    Metric,
    Minute,
    SeriesKey,
    SeriesRow,
    Signal,
    as_minute,
)
from sentry.anomaly_detection.endpoints import (
    project_anomaly_detection_series_evaluation as evaluation,
)
from sentry.anomaly_detection.endpoints import series_replay
from sentry.anomaly_detection.frame import MINUTELY, Frame, Interval
from sentry.anomaly_detection.inputs.measurements import IncompleteCollection
from sentry.anomaly_detection.inputs.shapes import DailyShapes, day_of, store
from sentry.api.utils import TimeoutException
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.datetime import before_now
from sentry.testutils.helpers.features import with_feature
from sentry.utils.snuba import QueryExecutionTimeMaximum
from tests.sentry.anomaly_detection.test_helpers import minute_frames


@with_feature("organizations:anomaly-detector")
class ProjectAnomalyDetectionSeriesEvaluationTest(APITestCase):
    endpoint = "sentry-api-0-project-anomaly-detection-series-evaluation"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)
        self.detected_at = as_minute(before_now(minutes=30).replace(second=0, microsecond=0))
        self.key = SeriesKey(self.project.id, "production", Signal.ERRORS, Metric.COUNT)

    def errors(
        self,
        organization: Organization,
        projects: Sequence[Project],
        start: datetime,
        end: datetime,
        interval: Interval[Minute],
    ) -> list[Frame[Minute]]:
        spike_start = self.detected_at - timedelta(minutes=3)
        rows = []
        minute = as_minute(start)
        while minute < end:
            spiking = spike_start <= minute < spike_start + timedelta(minutes=8)
            value = 300.0 if spiking else float(9 + minute.minute % 3)
            rows.append(SeriesRow(minute, self.key, value))
            minute += timedelta(minutes=1)
        return minute_frames(rows)

    def params(self, **overrides: object) -> dict[str, object]:
        return {
            "environment": "production",
            "signal": "errors",
            "metric": "count",
            "detectedAt": self.detected_at.isoformat(),
            **overrides,
        }

    def test_replays_detection(self) -> None:
        with patch.object(series_replay, "collect", side_effect=self.errors) as collect:
            response = self.get_success_response(
                self.organization.slug, self.project.slug, qs_params=self.params()
            )

        (_, _, start, end, interval) = collect.call_args.args
        assert start == self.detected_at - evaluation.BEFORE_DETECTION - series_replay.WARMUP
        assert interval == MINUTELY
        data = response.data
        assert data["series"] == {
            "signal": "errors",
            "metric": "count",
            "dimensionValue": "",
            "environment": "production",
        }
        assert data["watched"] is True
        assert data["changeType"] == "spike"
        assert data["quorumRequired"] == 3
        assert data["shapesStatus"] == "unavailable"
        assert data["displayStart"] == (self.detected_at - evaluation.BEFORE_DETECTION).isoformat()
        assert data["replayedTo"] == end.isoformat()
        minutes = {row["timestamp"]: row for row in data["minutes"]}
        assert (
            len(minutes) == (end - (self.detected_at - evaluation.BEFORE_DETECTION)).seconds // 60
        )

        quiet = minutes[(self.detected_at - timedelta(minutes=10)).isoformat()]
        assert quiet["expected"] is not None
        assert quiet["flagged"] is False
        assert quiet["episodeOpen"] is False

        opened = [row for row in data["minutes"] if row.get("event") == "open"]
        assert len(opened) == 1
        assert opened[0]["flagged"] is True
        assert opened[0]["quorumCount"] >= 3
        assert opened[0]["actual"] == 300.0
        assert opened[0]["zscore"] > data["zscoreThreshold"]
        assert opened[0]["ratio"] > data["minChangeRatio"]

    def test_replay_ending_at_midnight_uses_replayed_days_shapes(self) -> None:
        midnight = day_of(before_now(days=1))
        self.detected_at = as_minute(
            midnight - evaluation.MAX_DISPLAY + evaluation.BEFORE_DETECTION
        )
        replayed_day = midnight - timedelta(days=1)
        store(
            self.organization.id,
            DailyShapes(replayed_day, frozenset({self.project.id}), {}, {}),
        )

        with patch.object(series_replay, "collect", side_effect=self.errors):
            response = self.get_success_response(
                self.organization.slug, self.project.slug, qs_params=self.params()
            )

        assert response.data["replayedTo"] == midnight.isoformat()
        assert response.data["shapesStatus"] == "available"

    def test_unknown_series_not_found(self) -> None:
        with patch.object(series_replay, "collect", side_effect=self.errors):
            self.get_error_response(
                self.organization.slug,
                self.project.slug,
                qs_params=self.params(environment="staging"),
                status_code=404,
            )

    def test_query_timeout(self) -> None:
        with patch.object(series_replay, "collect", side_effect=QueryExecutionTimeMaximum()):
            self.get_error_response(
                self.organization.slug,
                self.project.slug,
                qs_params=self.params(),
                status_code=TimeoutException.status_code,
            )

    def test_incomplete_collection(self) -> None:
        with patch.object(series_replay, "collect", side_effect=IncompleteCollection()):
            response = self.get_error_response(
                self.organization.slug,
                self.project.slug,
                qs_params=self.params(),
                status_code=500,
            )

        assert "could not be fully collected" in response.data["detail"]

    def test_invalid_params(self) -> None:
        self.get_error_response(
            self.organization.slug,
            self.project.slug,
            qs_params=self.params(signal="nope"),
            status_code=400,
        )
        self.get_error_response(
            self.organization.slug,
            self.project.slug,
            qs_params=self.params(detectedAt=before_now(minutes=-10).isoformat()),
            status_code=400,
        )
        self.get_error_response(
            self.organization.slug,
            self.project.slug,
            qs_params=self.params(detectedAt=before_now(days=91).isoformat()),
            status_code=400,
        )

    def test_detection_whose_warmup_predates_retention(self) -> None:
        now = before_now()
        lookback = evaluation.BEFORE_DETECTION + series_replay.WARMUP
        retained = now - evaluation.MAX_AGE + lookback + timedelta(minutes=5)
        self.detected_at = as_minute(retained.replace(second=0, microsecond=0))
        with patch.object(series_replay, "collect", side_effect=self.errors):
            self.get_success_response(
                self.organization.slug, self.project.slug, qs_params=self.params()
            )

        warmup_expired = now - evaluation.MAX_AGE + lookback - timedelta(minutes=5)
        self.get_error_response(
            self.organization.slug,
            self.project.slug,
            qs_params=self.params(detectedAt=warmup_expired.isoformat()),
            status_code=400,
        )

    def test_project_access_required(self) -> None:
        self.organization.update(flags=0)  # Members can't see projects outside their teams.
        project = self.create_project(organization=self.organization, teams=[])
        member = self.create_user()
        self.create_member(user=member, organization=self.organization, role="member")
        self.login_as(member)

        self.get_error_response(
            self.organization.slug, project.slug, qs_params=self.params(), status_code=403
        )

    def test_requires_feature(self) -> None:
        with self.feature({"organizations:anomaly-detector": False}):
            self.get_error_response(
                self.organization.slug, self.project.slug, qs_params=self.params(), status_code=404
            )
