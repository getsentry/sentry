from datetime import timedelta
from unittest.mock import patch

from django.utils import timezone

from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.features import with_feature
from sentry.workflow_engine.models import AnomalyDetectionEvent
from sentry.workflow_engine.models.anomaly_detection_event import AnomalyEventStatus
from sentry.workflow_engine.types import DetectorType


@with_feature("organizations:anomaly-detector")
class AnomalyDetectionEventDetailsTest(APITestCase):
    endpoint = "sentry-api-0-organization-anomaly-detection-event-details"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)
        self.detector = self.create_detector(
            project=self.project,
            type=DetectorType.ANOMALY_DETECTION.value,
            config={"service_account_id": 5},
        )
        started_at = timezone.now() - timedelta(hours=2)
        self.event = AnomalyDetectionEvent.objects.create(
            organization=self.organization,
            project=self.project,
            group_key="seed|1",
            status=AnomalyEventStatus.RULED_OUT,
            reason="routine",
            urgency="low",
            title="Endpoint latency increased",
            environment="production",
            signal="endpoints",
            metric="p95",
            dimension_value="/api/search",
            change_type="slowdown",
            actual=900.0,
            expected=300.0,
            started_at=started_at,
            detected_at=started_at,
            resolved_at=started_at + timedelta(minutes=10),
        )

    def test_returns_the_anomaly_for_a_ruled_out_event(self) -> None:
        response = self.get_success_response(self.organization.slug, self.event.id)
        assert response.data["status"] == "ruled_out"
        assert response.data["reason"] == "routine"
        assert response.data["investigationId"] is None
        assert response.data["detectorId"] == str(self.detector.id)
        assert response.data["isOpen"] is None
        assert response.data["evidence"]["dimensionValue"] == "/api/search"
        assert response.data["evidence"]["signal"] == "endpoints"

    def test_unknown_event_is_404(self) -> None:
        self.get_error_response(self.organization.slug, self.event.id + 100, status_code=404)

    def test_other_organizations_event_is_404(self) -> None:
        other = self.create_organization(owner=self.user)
        self.get_error_response(other.slug, self.event.id, status_code=404)


@with_feature("organizations:anomaly-detector")
class AnomalyDetectionEventInvestigateTest(AnomalyDetectionEventDetailsTest):
    endpoint = "sentry-api-0-organization-anomaly-detection-event-investigate"
    method = "post"

    def test_launches_an_investigation(self) -> None:
        with patch(
            "sentry.anomaly_detection.endpoints.organization_anomaly_detection_event_details"
            ".create_detector_investigation"
        ) as task:
            self.get_success_response(self.organization.slug, self.event.id, status_code=202)
        kwargs = task.delay.call_args.kwargs
        assert kwargs["detector_id"] == self.detector.id
        assert kwargs["service_account_id"] == 5
        assert kwargs["source"]["groupKey"] == "seed|1"
        assert kwargs["source"]["projectIds"] == [self.project.id]
        assert kwargs["source"]["evidence"]["dimension_value"] == "/api/search"

    def test_requires_a_service_account(self) -> None:
        self.detector.update(config={})
        self.get_error_response(self.organization.slug, self.event.id, status_code=400)

    # The inherited GET checks don't apply to this endpoint.
    test_returns_the_anomaly_for_a_ruled_out_event = None  # type: ignore[assignment]
    test_unknown_event_is_404 = None  # type: ignore[assignment]
    test_other_organizations_event_is_404 = None  # type: ignore[assignment]
