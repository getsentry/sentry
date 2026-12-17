from datetime import timedelta
from unittest import mock

import pytest

from sentry.ai_monitoring.default_monitors import (
    DEFAULT_AGENT_MONITORS,
    LOCK_DURATION_SECONDS,
    AgentMonitorCreationError,
    ensure_default_agent_detectors,
)
from sentry.incidents.grouptype import MetricIssue
from sentry.incidents.utils.constants import INCIDENTS_SNUBA_SUBSCRIPTION_TYPE
from sentry.incidents.utils.types import DATA_SOURCE_SNUBA_QUERY_SUBSCRIPTION
from sentry.locks import locks
from sentry.models.project import Project
from sentry.seer.anomaly_detection.types import (
    AnomalyDetectionSeasonality,
    AnomalyDetectionSensitivity,
    AnomalyDetectionThresholdType,
)
from sentry.snuba.dataset import Dataset
from sentry.snuba.models import QuerySubscription, SnubaQuery, SnubaQueryEventType
from sentry.snuba.subscriptions import create_snuba_query, create_snuba_subscription
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.features import with_feature
from sentry.utils.locking import UnableToAcquireLock
from sentry.viewer_context import Actor, ActorType, ViewerContext, get_viewer_context
from sentry.workflow_engine.models import DataSource, Detector
from sentry.workflow_engine.models.data_condition import Condition, DataCondition
from sentry.workflow_engine.types import DetectorPriorityLevel, DetectorType

SEND_TO_SEER = "sentry.ai_monitoring.default_monitors.send_new_detector_data"
ALL_NAMES = [m.name for m in DEFAULT_AGENT_MONITORS]


def _monitor_names(project: Project) -> list[str]:
    return list(
        Detector.objects.filter(project=project, type=DetectorType.METRIC_ISSUE)
        .order_by("id")
        .values_list("name", flat=True)
    )


@mock.patch(SEND_TO_SEER)
@with_feature(["organizations:visibility-explore-view", "organizations:anomaly-detection-alerts"])
class EnsureDefaultAgentDetectorsTest(TestCase):
    def create_span_monitor(self, project: Project, query: str, aggregate: str) -> Detector:
        snuba_query = create_snuba_query(
            query_type=SnubaQuery.Type.PERFORMANCE,
            dataset=Dataset.EventsAnalyticsPlatform,
            query=query,
            aggregate=aggregate,
            time_window=timedelta(minutes=15),
            resolution=timedelta(minutes=15),
            environment=None,
            event_types=[SnubaQueryEventType.EventType.TRACE_ITEM_SPAN],
        )
        subscription = create_snuba_subscription(
            project=project,
            subscription_type=INCIDENTS_SNUBA_SUBSCRIPTION_TYPE,
            snuba_query=snuba_query,
        )
        detector = self.create_detector(project=project, type=MetricIssue.slug)
        data_source = self.create_data_source(
            organization=project.organization,
            source_id=str(subscription.id),
            type=DATA_SOURCE_SNUBA_QUERY_SUBSCRIPTION,
        )
        self.create_data_source_detector(data_source=data_source, detector=detector)
        return detector

    def test_creates_monitors(self, mock_send: mock.MagicMock) -> None:
        created = ensure_default_agent_detectors(self.project)

        assert [d.name for d in created] == ALL_NAMES
        assert mock_send.call_count == len(DEFAULT_AGENT_MONITORS)

        detector, monitor = created[0], DEFAULT_AGENT_MONITORS[0]
        assert detector.enabled
        assert detector.owner_team_id == self.team.id
        assert detector.config == {"detection_type": "dynamic"}

        condition = DataCondition.objects.get(condition_group=detector.workflow_condition_group)
        assert condition.type == Condition.ANOMALY_DETECTION
        assert condition.condition_result == DetectorPriorityLevel.HIGH
        assert condition.comparison == {
            "sensitivity": AnomalyDetectionSensitivity.MEDIUM,
            "seasonality": AnomalyDetectionSeasonality.AUTO,
            "threshold_type": AnomalyDetectionThresholdType.ABOVE,
        }

        data_source = DataSource.objects.get(detectors=detector)
        snuba_query = QuerySubscription.objects.get(id=int(data_source.source_id)).snuba_query
        assert snuba_query.dataset == Dataset.EventsAnalyticsPlatform.value
        assert snuba_query.query == monitor.query
        assert snuba_query.aggregate == monitor.aggregate
        assert snuba_query.time_window == snuba_query.resolution == 15 * 60
        assert snuba_query.event_types == [SnubaQueryEventType.EventType.TRACE_ITEM_SPAN]

    def test_project_without_team(self, mock_send: mock.MagicMock) -> None:
        project = self.create_project(organization=self.organization, teams=[])

        created = ensure_default_agent_detectors(project)

        assert [d.owner_team_id for d in created] == [None, None, None]

    def test_skips_monitor_a_user_already_has(self, mock_send: mock.MagicMock) -> None:
        cost, tools = DEFAULT_AGENT_MONITORS[0], DEFAULT_AGENT_MONITORS[1]
        self.create_span_monitor(self.project, cost.query, cost.aggregate)
        # The same query in another project doesn't count.
        other = self.create_project(organization=self.organization)
        self.create_span_monitor(other, tools.query, tools.aggregate)

        created = ensure_default_agent_detectors(self.project)

        assert [d.name for d in created] == ALL_NAMES[1:]
        assert ensure_default_agent_detectors(self.project) == []

    @with_feature({"organizations:visibility-explore-view": False})
    def test_skips_orgs_without_span_monitors(self, mock_send: mock.MagicMock) -> None:
        assert ensure_default_agent_detectors(self.project) == []
        assert _monitor_names(self.project) == []

    @with_feature({"organizations:anomaly-detection-alerts": False})
    def test_skips_orgs_without_anomaly_detection(self, mock_send: mock.MagicMock) -> None:
        assert ensure_default_agent_detectors(self.project) == []
        assert _monitor_names(self.project) == []

    @with_feature("organizations:workflow-engine-metric-detector-limit")
    @mock.patch("sentry.quotas.backend.get_metric_detector_limit", return_value=2)
    def test_skips_when_monitors_exceed_the_limit(
        self, mock_limit: mock.MagicMock, mock_send: mock.MagicMock
    ) -> None:
        assert ensure_default_agent_detectors(self.project) == []
        assert _monitor_names(self.project) == []

    def test_skips_when_subscriptions_exceed_the_limit(self, mock_send: mock.MagicMock) -> None:
        with self.settings(MAX_QUERY_SUBSCRIPTIONS_PER_ORG=2):
            assert ensure_default_agent_detectors(self.project) == []
        assert _monitor_names(self.project) == []

    def test_raises_while_another_run_holds_the_lock(self, mock_send: mock.MagicMock) -> None:
        lock = locks.get(
            f"ai-monitoring-default-agent-monitors:{self.organization.id}",
            duration=LOCK_DURATION_SECONDS,
            name="test",
        )
        with lock.acquire(), pytest.raises(UnableToAcquireLock):
            ensure_default_agent_detectors(self.project)
        assert _monitor_names(self.project) == []

    def test_creates_other_monitors_then_raises_on_failure(self, mock_send: mock.MagicMock) -> None:
        mock_send.side_effect = [None, Exception("Seer unavailable"), None]

        with pytest.raises(AgentMonitorCreationError):
            ensure_default_agent_detectors(self.project)

        failed = DEFAULT_AGENT_MONITORS[1]
        assert _monitor_names(self.project) == [ALL_NAMES[0], ALL_NAMES[2]]
        assert not QuerySubscription.objects.filter(
            project=self.project,
            snuba_query__query=failed.query,
            snuba_query__aggregate=failed.aggregate,
        ).exists()

        mock_send.side_effect = None
        assert [d.name for d in ensure_default_agent_detectors(self.project)] == [failed.name]

    def test_calls_seer_as_the_system(self, mock_send: mock.MagicMock) -> None:
        viewer_contexts = []
        mock_send.side_effect = lambda _: viewer_contexts.append(get_viewer_context())

        ensure_default_agent_detectors(self.project)

        assert viewer_contexts == [
            ViewerContext(
                actor=Actor(type=ActorType.SYSTEM),
                organization_id=self.organization.id,
                project_id=self.project.id,
            )
        ] * len(DEFAULT_AGENT_MONITORS)
