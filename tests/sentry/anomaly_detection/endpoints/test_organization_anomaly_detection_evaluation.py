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
    organization_anomaly_detection_evaluation as evaluation,
)
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.datetime import before_now, freeze_time
from sentry.testutils.helpers.features import with_feature


@with_feature("organizations:anomaly-detector")
class OrganizationAnomalyDetectionEvaluationTest(APITestCase):
    endpoint = "sentry-api-0-organization-anomaly-detection-series-evaluate"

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
        interval: str,
    ) -> list[SeriesRow[Minute]]:
        spike_start = self.detected_at - timedelta(minutes=3)
        rows = []
        minute = as_minute(start)
        while minute < end:
            spiking = spike_start <= minute < spike_start + timedelta(minutes=8)
            value = 300.0 if spiking else float(9 + minute.minute % 3)
            rows.append(SeriesRow(minute, self.key, value))
            minute += timedelta(minutes=1)
        return rows

    def params(self, **overrides: object) -> dict[str, object]:
        return {
            "projectId": self.project.id,
            "environment": "production",
            "signal": "errors",
            "metric": "count",
            "detectedAt": self.detected_at.isoformat(),
            **overrides,
        }

    def test_replays_detection(self) -> None:
        with patch.object(evaluation, "collect", side_effect=self.errors) as collect:
            response = self.get_success_response(self.organization.slug, qs_params=self.params())

        (_, _, start, end, interval) = collect.call_args.args
        assert start == self.detected_at - evaluation.DISPLAY_PADDING - evaluation.WARMUP
        assert interval == "1m"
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
        assert data["shapesAvailable"] is False
        assert data["displayStart"] == (self.detected_at - evaluation.DISPLAY_PADDING).isoformat()
        assert data["displayEnd"] == (self.detected_at + evaluation.DISPLAY_PADDING).isoformat()
        assert data["replayedTo"] == end.isoformat()
        minutes = {row["timestamp"]: row for row in data["minutes"]}
        assert len(minutes) == (end - (self.detected_at - evaluation.DISPLAY_PADDING)).seconds // 60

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
        assert [o["timestamp"] for o in data["opens"]] == [opened[0]["timestamp"]]
        assert data["opens"][0]["series"] == data["series"]

    def test_reload_fills_only_settled_minutes_without_moving_the_window(self) -> None:
        self.detected_at = as_minute(self.detected_at.replace(hour=23, minute=55))
        onset = self.detected_at - timedelta(minutes=3)
        params = self.params(startedAt=onset.isoformat())
        with (
            patch.object(evaluation, "collect", side_effect=self.errors),
            patch.object(evaluation, "load_shapes", return_value=None) as shapes,
            freeze_time(self.detected_at) as clock,
        ):
            initial = self.get_success_response(self.organization.slug, qs_params=params).data
            clock.shift(3600)
            later = self.get_success_response(self.organization.slug, qs_params=params).data
            clock.shift(86400)
            next_day = self.get_success_response(self.organization.slug, qs_params=params).data

        assert (
            initial["displayStart"]
            == later["displayStart"]
            == (onset - timedelta(minutes=30)).isoformat()
        )
        assert (
            initial["displayEnd"]
            == later["displayEnd"]
            == (self.detected_at + timedelta(minutes=30)).isoformat()
        )
        assert initial["replayedTo"] == (self.detected_at - evaluation.SETTLE).isoformat()
        assert later["replayedTo"] == later["displayEnd"]
        assert later["minutes"][: len(initial["minutes"])] == initial["minutes"]
        assert later == next_day
        assert {call.args[1] for call in shapes.call_args_list} == {
            evaluation.day_of(self.detected_at)
        }

    def test_old_onset_keeps_detection_in_bounded_replay(self) -> None:
        onset = self.detected_at - timedelta(days=3)
        with patch.object(evaluation, "collect", side_effect=self.errors):
            result = self.get_success_response(
                self.organization.slug, qs_params=self.params(startedAt=onset.isoformat())
            ).data
        assert result["displayStart"] == (self.detected_at - timedelta(hours=1)).isoformat()
        assert result["displayEnd"] == (self.detected_at + timedelta(minutes=30)).isoformat()

    def test_unknown_series_not_found(self) -> None:
        with patch.object(evaluation, "collect", side_effect=self.errors):
            self.get_error_response(
                self.organization.slug,
                qs_params=self.params(environment="staging"),
                status_code=404,
            )

    def test_invalid_params(self) -> None:
        self.get_error_response(
            self.organization.slug,
            qs_params=self.params(startedAt=(self.detected_at + timedelta(minutes=1)).isoformat()),
            status_code=400,
        )
        self.get_error_response(
            self.organization.slug, qs_params=self.params(signal="nope"), status_code=400
        )
        self.get_error_response(
            self.organization.slug,
            qs_params=self.params(detectedAt=before_now(minutes=-10).isoformat()),
            status_code=400,
        )
        self.get_error_response(
            self.organization.slug,
            qs_params=self.params(detectedAt=before_now(days=91).isoformat()),
            status_code=400,
        )
        self.get_error_response(
            self.organization.slug, qs_params=self.params(projectId="-1"), status_code=400
        )
        self.get_error_response(
            self.organization.slug, qs_params=self.params(projectId="0"), status_code=400
        )

    def test_project_access_required(self) -> None:
        self.organization.update(flags=0)  # Members can't see projects outside their teams.
        project = self.create_project(organization=self.organization, teams=[])
        member = self.create_user()
        self.create_member(user=member, organization=self.organization, role="member")
        self.login_as(member)

        self.get_error_response(
            self.organization.slug, qs_params=self.params(projectId=project.id), status_code=403
        )

    def test_requires_feature(self) -> None:
        with self.feature({"organizations:anomaly-detector": False}):
            self.get_error_response(
                self.organization.slug, qs_params=self.params(), status_code=404
            )
