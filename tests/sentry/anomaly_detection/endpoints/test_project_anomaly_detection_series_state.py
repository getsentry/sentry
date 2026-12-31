from collections import deque
from datetime import UTC, datetime
from unittest.mock import patch

from sentry.anomaly_detection.contracts import (
    ChangeType,
    Episode,
    Metric,
    Minute,
    SeriesKey,
    Signal,
    as_minute,
)
from sentry.anomaly_detection.evaluation.deviations import MinuteCheck, SeriesState, WatchRule
from sentry.anomaly_detection.state import AnomalyDetectionState
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.features import with_feature


def _key(project_id: int) -> SeriesKey:
    return SeriesKey(
        project_id, "production", Signal.ENDPOINTS, Metric.P95_DURATION, "/api/checkout"
    )


def _params() -> dict[str, str]:
    return {
        "environment": "production",
        "signal": Signal.ENDPOINTS.value,
        "metric": Metric.P95_DURATION.value,
        "dimensionValue": "/api/checkout",
    }


@with_feature("organizations:anomaly-detector")
class ProjectAnomalyDetectionSeriesStateTest(APITestCase):
    endpoint = "sentry-api-0-project-anomaly-detection-series-state"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)
        self.next_minute = as_minute(datetime(2024, 1, 1, 12, 5, tzinfo=UTC))

    def _mock_checkpoint(
        self,
        key: SeriesKey,
        *,
        series_points: dict[Minute, float] | None = None,
        watch_rule: WatchRule | None = None,
        series_state: SeriesState | None = None,
    ) -> None:
        get_state = patch(
            "sentry.anomaly_detection.endpoints.project_anomaly_detection_series_state.get_state"
        )
        decode = patch(
            "sentry.anomaly_detection.endpoints.project_anomaly_detection_series_state.decode"
        )
        mock_get_state = get_state.start()
        mock_decode = decode.start()

        mock_get_state.return_value = AnomalyDetectionState(
            next_minute=self.next_minute, checkpoint=b""
        )
        cp = mock_decode.return_value
        cp.series = {key: series_points} if series_points is not None else {}
        cp.state.deviations.watched_rules = {key: watch_rule} if watch_rule else {}
        cp.state.deviations.series_states = {key: series_state} if series_state else {}

        self.addCleanup(get_state.stop)
        self.addCleanup(decode.stop)

    def test_returns_series_data(self) -> None:
        key = _key(self.project.id)
        m1 = as_minute(datetime(2024, 1, 1, 12, 0, tzinfo=UTC))
        m2 = as_minute(datetime(2024, 1, 1, 12, 1, tzinfo=UTC))
        rule = WatchRule(Signal.ENDPOINTS, Metric.P95_DURATION, "up", ChangeType.SLOWDOWN)

        self._mock_checkpoint(
            key,
            series_points={m1: 400.0, m2: 1200.0},
            watch_rule=rule,
            series_state=SeriesState(
                recent_minutes=deque(
                    [
                        MinuteCheck(m1, False, 400.0),
                        MinuteCheck(m2, True, 1200.0),
                    ],
                    maxlen=5,
                ),
            ),
        )

        response = self.get_success_response(
            self.organization.slug, self.project.slug, qs_params=_params()
        )

        data = response.data
        assert data["evaluatedTo"] == self.next_minute.isoformat()
        assert data["watched"] is True
        assert data["changeType"] == "slowdown"
        assert data["direction"] == "up"
        assert data["flaggedCount"] == 1
        assert data["episodeOpen"] is False
        assert len(data["minutes"]) == 2
        assert data["minutes"][0]["actual"] == 400.0
        assert data["minutes"][1]["actual"] == 1200.0

    def test_includes_active_episode(self) -> None:
        key = _key(self.project.id)
        m1 = as_minute(datetime(2024, 1, 1, 12, 0, tzinfo=UTC))
        rule = WatchRule(Signal.ENDPOINTS, Metric.P95_DURATION, "up", ChangeType.SLOWDOWN)
        episode = Episode(
            series_key=key,
            change_type=ChangeType.SLOWDOWN,
            start=m1,
            actual=1200.0,
            expected=400.0,
            confidence=4.8,
            detected_at=m1,
            peak_ratio=3.0,
        )

        self._mock_checkpoint(
            key,
            series_points={m1: 1200.0},
            watch_rule=rule,
            series_state=SeriesState(active_episode=episode),
        )

        response = self.get_success_response(
            self.organization.slug, self.project.slug, qs_params=_params()
        )

        assert response.data["episodeOpen"] is True
        ep = response.data["episode"]
        assert ep["changeType"] == "slowdown"
        assert ep["actual"] == 1200.0
        assert ep["expected"] == 400.0
        assert ep["confidence"] == 4.8
        assert ep["peakRatio"] == 3.0

    def test_matches_dimension_value_with_outer_whitespace(self) -> None:
        key = _key(self.project.id)._replace(dim_value=" /api/checkout ")
        self._mock_checkpoint(
            key, series_points={as_minute(datetime(2024, 1, 1, 12, 0, tzinfo=UTC)): 400.0}
        )

        response = self.get_success_response(
            self.organization.slug,
            self.project.slug,
            qs_params={**_params(), "dimensionValue": " /api/checkout "},
        )

        assert response.data["series"]["dimensionValue"] == " /api/checkout "

    def test_unknown_series_not_found(self) -> None:
        key = _key(self.project.id)
        self._mock_checkpoint(key)

        self.get_error_response(
            self.organization.slug, self.project.slug, qs_params=_params(), status_code=404
        )

    def test_no_state_not_found(self) -> None:
        with patch(
            "sentry.anomaly_detection.endpoints.project_anomaly_detection_series_state.get_state",
            return_value=None,
        ):
            self.get_error_response(
                self.organization.slug, self.project.slug, qs_params=_params(), status_code=404
            )

    def test_project_access_required(self) -> None:
        self.organization.update(flags=0)
        project = self.create_project(organization=self.organization, teams=[])
        member = self.create_user()
        self.create_member(user=member, organization=self.organization, role="member")
        self.login_as(member)

        key = _key(project.id)
        self._mock_checkpoint(
            key, series_points={as_minute(datetime(2024, 1, 1, 12, 0, tzinfo=UTC)): 100.0}
        )

        self.get_error_response(
            self.organization.slug, project.slug, qs_params=_params(), status_code=403
        )

    def test_requires_feature(self) -> None:
        with self.feature({"organizations:anomaly-detector": False}):
            self.get_error_response(
                self.organization.slug,
                self.project.slug,
                qs_params=_params(),
                status_code=404,
            )
