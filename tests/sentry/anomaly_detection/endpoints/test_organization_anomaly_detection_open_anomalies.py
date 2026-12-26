from datetime import UTC, datetime
from unittest.mock import patch

from sentry.anomaly_detection.contracts import (
    AnomalyKey,
    ChangeType,
    Metric,
    Signal,
    Urgency,
    as_minute,
)
from sentry.anomaly_detection.evaluation.organization import AnomalyDecision, AnomalyEvidence
from sentry.anomaly_detection.state import AnomalyDetectionState
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers import parse_link_header
from sentry.testutils.helpers.features import with_feature


def _decision(
    project_id: int,
    *,
    resolved: bool = False,
    group_key: str = "endpoints/p95_duration//api/checkout/production",
    started_at: str = "2024-01-01T11:57:00+00:00",
) -> AnomalyDecision:
    return AnomalyDecision(
        group_key=AnomalyKey(group_key),
        project_id=project_id,
        timestamp=as_minute(datetime(2024, 1, 1, 12, 0, tzinfo=UTC)),
        urgency=Urgency.HIGH,
        is_resolved=resolved,
        title="p95 slowdown on /api/checkout",
        evidence=AnomalyEvidence(
            signal=Signal.ENDPOINTS,
            change_type=ChangeType.SLOWDOWN,
            started_at=started_at,
            actual=1200.5,
            expected=400.0,
            confidence=4.8,
            metric=Metric.P95_DURATION,
            dimension_value="/api/checkout",
            series={"dataset": "spans", "aggregate": "p95(span.duration)", "query": ""},
        ),
        env="production",
    )


@with_feature("organizations:anomaly-detector")
class OrganizationAnomalyDetectionOpenAnomaliesTest(APITestCase):
    endpoint = "sentry-api-0-organization-anomaly-detection-open-anomalies"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)

    def test_returns_open_anomalies(self) -> None:
        decision = _decision(self.project.id)
        resolved = _decision(self.project.id, resolved=True)
        next_minute = as_minute(datetime(2024, 1, 1, 12, 1, tzinfo=UTC))

        with (
            patch(
                "sentry.anomaly_detection.endpoints.organization_anomaly_detection_open_anomalies.get_state"
            ) as mock_get_state,
            patch(
                "sentry.anomaly_detection.endpoints.organization_anomaly_detection_open_anomalies.decode"
            ) as mock_decode,
        ):
            mock_get_state.return_value = AnomalyDetectionState(
                next_minute=next_minute, checkpoint=b""
            )
            checkpoint = mock_decode.return_value
            checkpoint.state.published = {
                decision.group_key: decision,
                "resolved_key": resolved,
            }

            response = self.get_success_response(self.organization.slug)

        assert response.data["evaluatedTo"] == next_minute.isoformat()
        anomalies = response.data["anomalies"]
        assert len(anomalies) == 1
        a = anomalies[0]
        assert a["groupKey"] == "endpoints/p95_duration//api/checkout/production"
        assert a["projectId"] == str(self.project.id)
        assert a["environment"] == "production"
        assert a["urgency"] == "high"
        assert a["title"] == "p95 slowdown on /api/checkout"
        assert a["evidence"]["signal"] == "endpoints"
        assert a["evidence"]["actual"] == 1200.5
        assert a["evidence"]["expected"] == 400.0

    def test_paginates_newest_first(self) -> None:
        older = _decision(
            self.project.id, group_key="older", started_at="2024-01-01T11:30:00+00:00"
        )
        newer = _decision(
            self.project.id, group_key="newer", started_at="2024-01-01T11:50:00+00:00"
        )
        next_minute = as_minute(datetime(2024, 1, 1, 12, 1, tzinfo=UTC))

        with (
            patch(
                "sentry.anomaly_detection.endpoints.organization_anomaly_detection_open_anomalies.get_state"
            ) as mock_get_state,
            patch(
                "sentry.anomaly_detection.endpoints.organization_anomaly_detection_open_anomalies.decode"
            ) as mock_decode,
        ):
            mock_get_state.return_value = AnomalyDetectionState(
                next_minute=next_minute, checkpoint=b""
            )
            mock_decode.return_value.state.published = {"older": older, "newer": newer}

            first = self.get_success_response(self.organization.slug, qs_params={"per_page": 1})
            links = {
                link["rel"]: link for link in parse_link_header(first.headers["Link"]).values()
            }
            second = self.get_success_response(
                self.organization.slug,
                qs_params={"per_page": 1, "cursor": links["next"]["cursor"]},
            )

        assert first.data["evaluatedTo"] == next_minute.isoformat()
        assert [a["groupKey"] for a in first.data["anomalies"]] == ["newer"]
        assert links["next"]["results"] == "true"
        assert [a["groupKey"] for a in second.data["anomalies"]] == ["older"]

    def test_empty_when_no_state(self) -> None:
        with patch(
            "sentry.anomaly_detection.endpoints.organization_anomaly_detection_open_anomalies.get_state",
            return_value=None,
        ):
            response = self.get_success_response(self.organization.slug)

        assert response.data["evaluatedTo"] is None
        assert response.data["anomalies"] == []

    def test_filters_by_project_access(self) -> None:
        self.organization.update(flags=0)
        inaccessible_project = self.create_project(organization=self.organization, teams=[])
        decision = _decision(inaccessible_project.id)
        member = self.create_user()
        self.create_member(user=member, organization=self.organization, role="member")
        self.login_as(member)

        with (
            patch(
                "sentry.anomaly_detection.endpoints.organization_anomaly_detection_open_anomalies.get_state"
            ) as mock_get_state,
            patch(
                "sentry.anomaly_detection.endpoints.organization_anomaly_detection_open_anomalies.decode"
            ) as mock_decode,
        ):
            mock_get_state.return_value = AnomalyDetectionState(
                next_minute=as_minute(datetime(2024, 1, 1, 12, 1, tzinfo=UTC)), checkpoint=b""
            )
            checkpoint = mock_decode.return_value
            checkpoint.state.published = {decision.group_key: decision}

            response = self.get_success_response(self.organization.slug)

        assert response.data["anomalies"] == []

    def test_includes_accessible_projects_without_membership(self) -> None:
        project = self.create_project(organization=self.organization, teams=[self.create_team()])
        decision = _decision(project.id)
        member = self.create_user()
        self.create_member(user=member, organization=self.organization, role="member", teams=[])
        self.login_as(member)

        with (
            patch(
                "sentry.anomaly_detection.endpoints.organization_anomaly_detection_open_anomalies.get_state"
            ) as mock_get_state,
            patch(
                "sentry.anomaly_detection.endpoints.organization_anomaly_detection_open_anomalies.decode"
            ) as mock_decode,
        ):
            mock_get_state.return_value = AnomalyDetectionState(
                next_minute=as_minute(datetime(2024, 1, 1, 12, 1, tzinfo=UTC)), checkpoint=b""
            )
            mock_decode.return_value.state.published = {decision.group_key: decision}

            response = self.get_success_response(self.organization.slug)

        assert [a["groupKey"] for a in response.data["anomalies"]] == [decision.group_key]

    def test_requires_feature(self) -> None:
        with self.feature({"organizations:anomaly-detector": False}):
            self.get_error_response(self.organization.slug, status_code=404)
