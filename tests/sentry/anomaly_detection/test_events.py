from datetime import UTC, datetime

from sentry.anomaly_detection.contracts import (
    AnomalyKey,
    ChangeType,
    Metric,
    Signal,
    Urgency,
    as_minute,
)
from sentry.anomaly_detection.evaluation.organization import (
    AnomalyDecision,
    AnomalyEvidence,
    Rejection,
)
from sentry.anomaly_detection.events import MAX_REJECTIONS_PER_RUN, record_events
from sentry.testutils.cases import TestCase
from sentry.workflow_engine.models import AnomalyDetectionEvent
from sentry.workflow_engine.models.anomaly_detection_event import AnomalyEventStatus


def _minute(minute: int):
    return as_minute(datetime(2024, 1, 1, 12, minute, tzinfo=UTC))


class RecordEventsTest(TestCase):
    def _decision(self, *, resolved: bool, minute: int, urgency: Urgency = Urgency.HIGH):
        return AnomalyDecision(
            group_key=AnomalyKey("anomaly-1"),
            project_id=self.project.id,
            timestamp=_minute(minute),
            urgency=urgency,
            is_resolved=resolved,
            title="Endpoint latency increased",
            evidence=AnomalyEvidence(
                signal=Signal.ENDPOINTS,
                change_type=ChangeType.SLOWDOWN,
                started_at=_minute(0).isoformat(),
                actual=900.0,
                expected=300.0,
                metric=Metric.P95_DURATION,
                dimension_value="/api/checkout",
                series={"dataset": "spans", "aggregate": "p95(span.duration)", "query": ""},
            ),
            env="production",
        )

    def _rejection(self, key: str = "rejected-1") -> Rejection:
        return Rejection(
            key=key,
            reason="routine",
            project_id=self.project.id,
            env="production",
            signal=Signal.OUTBOUND_DB,
            metric=Metric.P95_DURATION,
            dim_value="catalog-db",
            change_type=ChangeType.SLOWDOWN,
            started_at=_minute(1),
            ended_at=_minute(9),
            actual=800.0,
            expected=100.0,
            title="Database latency increased",
        )

    def test_open_anomaly_then_resolved(self) -> None:
        record_events(self.organization, [self._decision(resolved=False, minute=3)], [])
        event = AnomalyDetectionEvent.objects.get(organization=self.organization)
        assert event.status == AnomalyEventStatus.OPEN
        assert event.resolved_at is None
        assert event.detected_at == _minute(3)
        assert event.dimension_value == "/api/checkout"
        assert event.started_at == _minute(0)

        record_events(self.organization, [self._decision(resolved=True, minute=20)], [])
        event.refresh_from_db()
        assert AnomalyDetectionEvent.objects.count() == 1
        assert event.status == AnomalyEventStatus.RESOLVED
        assert event.resolved_at == _minute(20)
        # The original detection time survives the update.
        assert event.detected_at == _minute(3)

    def test_last_decision_in_a_run_wins(self) -> None:
        record_events(
            self.organization,
            [
                self._decision(resolved=False, minute=3),
                self._decision(resolved=True, minute=5),
                self._decision(resolved=False, minute=7, urgency=Urgency.MEDIUM),
            ],
            [],
        )
        event = AnomalyDetectionEvent.objects.get(organization=self.organization)
        assert event.status == AnomalyEventStatus.OPEN
        assert event.urgency == Urgency.MEDIUM
        assert event.resolved_at is None

    def test_rejections_are_stored_once_when_a_run_replays(self) -> None:
        for _ in range(2):
            record_events(self.organization, [], [self._rejection()])
        event = AnomalyDetectionEvent.objects.get(organization=self.organization)
        assert event.status == AnomalyEventStatus.RULED_OUT
        assert event.reason == "routine"
        assert event.title == "Database latency increased"
        assert event.started_at == _minute(1)
        assert event.resolved_at == _minute(9)

    def test_rejections_are_capped_per_run(self) -> None:
        rejections = [self._rejection(f"rejected-{i}") for i in range(MAX_REJECTIONS_PER_RUN + 5)]
        record_events(self.organization, [], rejections)
        assert AnomalyDetectionEvent.objects.count() == MAX_REJECTIONS_PER_RUN
