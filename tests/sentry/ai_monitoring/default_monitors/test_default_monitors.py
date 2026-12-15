from unittest import mock

import pytest

from sentry.ai_monitoring.default_monitors.detectors import (
    DEFAULT_AGENT_MONITORS,
    AgentMonitorConfig,
    AgentMonitorCreationError,
    ensure_default_agent_detectors,
)
from sentry.ai_monitoring.default_monitors.tasks import create_default_agent_monitors
from sentry.constants import InsightModules
from sentry.models.project import Project
from sentry.signals import first_insight_span_received
from sentry.snuba.dataset import Dataset
from sentry.snuba.models import QuerySubscription, SnubaQueryEventType
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.features import with_feature
from sentry.viewer_context import ActorType, get_viewer_context
from sentry.workflow_engine.models import DataSource, Detector
from sentry.workflow_engine.models.data_condition import Condition, DataCondition
from sentry.workflow_engine.types import DetectorPriorityLevel, DetectorType

SEND_TO_SEER = "sentry.ai_monitoring.default_monitors.detectors.send_new_detector_data"


def _monitor_names(project: Project) -> list[str]:
    return list(
        Detector.objects.filter(project=project, type=DetectorType.METRIC_ISSUE)
        .order_by("id")
        .values_list("name", flat=True)
    )


@mock.patch(SEND_TO_SEER)
@with_feature("organizations:visibility-explore-view")
class EnsureDefaultAgentDetectorsTest(TestCase):
    @with_feature("organizations:anomaly-detection-alerts")
    def test_creates_monitors(self, mock_send: mock.MagicMock) -> None:
        created = ensure_default_agent_detectors(self.project)

        assert [d.name for d in created] == [m.name for m in DEFAULT_AGENT_MONITORS]
        assert mock_send.call_count == len(DEFAULT_AGENT_MONITORS)

        detector, monitor = created[0], DEFAULT_AGENT_MONITORS[0]
        assert detector.enabled
        assert detector.owner_team_id == self.team.id
        assert detector.config == {"detection_type": "dynamic"}

        condition = DataCondition.objects.get(condition_group=detector.workflow_condition_group)
        assert condition.type == Condition.ANOMALY_DETECTION
        assert condition.condition_result == DetectorPriorityLevel.HIGH
        assert condition.comparison == {
            "sensitivity": "medium",
            "seasonality": "auto",
            "threshold_type": 0,
        }

        data_source = DataSource.objects.get(detectors=detector)
        snuba_query = QuerySubscription.objects.get(id=int(data_source.source_id)).snuba_query
        assert snuba_query.dataset == Dataset.EventsAnalyticsPlatform.value
        assert snuba_query.query == monitor.query
        assert snuba_query.aggregate == monitor.aggregate
        assert snuba_query.time_window == snuba_query.resolution == 15 * 60
        assert snuba_query.event_types == [SnubaQueryEventType.EventType.TRACE_ITEM_SPAN]

    def test_disabled_without_anomaly_detection_plan(self, mock_send: mock.MagicMock) -> None:
        created = ensure_default_agent_detectors(self.project)

        assert [d.enabled for d in created] == [False, False, False]

    @with_feature(
        [
            "organizations:anomaly-detection-alerts",
            "organizations:workflow-engine-metric-detector-limit",
        ]
    )
    @mock.patch("sentry.quotas.backend.get_metric_detector_limit", return_value=1)
    def test_disabled_over_monitor_limit(
        self, mock_limit: mock.MagicMock, mock_send: mock.MagicMock
    ) -> None:
        created = ensure_default_agent_detectors(self.project)

        assert [d.enabled for d in created] == [True, False, False]

    @with_feature({"organizations:visibility-explore-view": False})
    def test_skips_orgs_without_span_monitors(self, mock_send: mock.MagicMock) -> None:
        assert ensure_default_agent_detectors(self.project) == []
        assert _monitor_names(self.project) == []

    def test_skips_existing_monitors(self, mock_send: mock.MagicMock) -> None:
        cost = DEFAULT_AGENT_MONITORS[0]
        user_monitor = AgentMonitorConfig(
            name="My cost monitor", description="", query=cost.query, aggregate=cost.aggregate
        )
        ensure_default_agent_detectors(self.project, [user_monitor])

        created = ensure_default_agent_detectors(self.project)

        assert [d.name for d in created] == [m.name for m in DEFAULT_AGENT_MONITORS[1:]]
        assert ensure_default_agent_detectors(self.project) == []

    def test_creates_other_monitors_then_raises_on_failure(self, mock_send: mock.MagicMock) -> None:
        error = Exception("Seer unavailable")
        mock_send.side_effect = [None, error, None]

        with (
            mock.patch("sentry_sdk.capture_exception") as mock_capture,
            pytest.raises(AgentMonitorCreationError),
        ):
            ensure_default_agent_detectors(self.project)

        mock_capture.assert_called_once_with(error)

        failed = DEFAULT_AGENT_MONITORS[1]
        assert failed.name not in _monitor_names(self.project)
        assert not QuerySubscription.objects.filter(
            project=self.project,
            snuba_query__query=failed.query,
            snuba_query__aggregate=failed.aggregate,
        ).exists()

        mock_send.side_effect = None
        assert [d.name for d in ensure_default_agent_detectors(self.project)] == [failed.name]

    def test_calls_seer_as_system(self, mock_send: mock.MagicMock) -> None:
        viewer_contexts = []
        mock_send.side_effect = lambda _: viewer_contexts.append(get_viewer_context())

        ensure_default_agent_detectors(self.project, DEFAULT_AGENT_MONITORS[:1])

        [viewer_context] = viewer_contexts
        assert viewer_context is not None
        assert viewer_context.actor is not None
        assert viewer_context.actor.type == ActorType.SYSTEM
        assert viewer_context.organization_id == self.organization.id


class CreateDefaultAgentMonitorsTaskTest(TestCase):
    @mock.patch(SEND_TO_SEER)
    @with_feature("organizations:visibility-explore-view")
    def test_creates_monitors(self, mock_send: mock.MagicMock) -> None:
        create_default_agent_monitors(project_id=self.project.id)

        assert _monitor_names(self.project) == [m.name for m in DEFAULT_AGENT_MONITORS]


@mock.patch("sentry.ai_monitoring.default_monitors.tasks.create_default_agent_monitors.delay")
class FirstAgentSpanReceiverTest(TestCase):
    def send(self, module: InsightModules) -> None:
        first_insight_span_received.send(project=self.project, module=module, sender=Project)

    @with_feature("organizations:default-agent-monitors")
    def test_queues_task(self, mock_delay: mock.MagicMock) -> None:
        self.send(InsightModules.AGENTS)
        mock_delay.assert_called_once_with(project_id=self.project.id)

    @with_feature("organizations:default-agent-monitors")
    def test_ignores_other_modules(self, mock_delay: mock.MagicMock) -> None:
        self.send(InsightModules.MCP)
        mock_delay.assert_not_called()

    def test_ignores_orgs_without_flag(self, mock_delay: mock.MagicMock) -> None:
        self.send(InsightModules.AGENTS)
        mock_delay.assert_not_called()
