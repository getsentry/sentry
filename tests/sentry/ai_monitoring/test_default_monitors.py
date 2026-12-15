from unittest import mock

from rest_framework.exceptions import ValidationError

from sentry.ai_monitoring.default_monitors import (
    DEFAULT_AGENT_MONITORS,
    AgentMonitorConfig,
    ensure_default_agent_detectors,
)
from sentry.ai_monitoring.tasks import create_default_agent_monitors
from sentry.constants import InsightModules, ObjectStatus
from sentry.incidents.models.alert_rule import AlertRuleDetectionType
from sentry.models.project import Project
from sentry.signals import first_insight_span_received
from sentry.snuba.dataset import Dataset
from sentry.snuba.models import QuerySubscription, SnubaQueryEventType
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.features import with_feature
from sentry.viewer_context import ActorType, ViewerContext, get_viewer_context
from sentry.workflow_engine.models import DataSource, Detector
from sentry.workflow_engine.models.data_condition import Condition, DataCondition
from sentry.workflow_engine.types import DetectorPriorityLevel, DetectorType

SEND_TO_SEER = "sentry.ai_monitoring.default_monitors.send_new_detector_data"


def _agent_detectors(project: Project) -> list[Detector]:
    return list(
        Detector.objects.filter(project=project, type=DetectorType.METRIC_ISSUE).order_by("id")
    )


class EnsureDefaultAgentDetectorsTest(TestCase):
    @with_feature("organizations:anomaly-detection-alerts")
    def test_creates_all_monitors(self) -> None:
        project = self.create_project(teams=[self.team])

        with mock.patch(SEND_TO_SEER) as mock_send:
            created = ensure_default_agent_detectors(project)

        assert len(created) == len(DEFAULT_AGENT_MONITORS)
        assert mock_send.call_count == len(DEFAULT_AGENT_MONITORS)
        assert [d.id for d in created] == [d.id for d in _agent_detectors(project)]

        for detector, monitor in zip(created, DEFAULT_AGENT_MONITORS):
            assert detector.name == monitor.name
            assert detector.description == monitor.description
            assert detector.enabled
            assert detector.owner_team_id == self.team.id
            assert detector.config == {"detection_type": AlertRuleDetectionType.DYNAMIC.value}

            condition = DataCondition.objects.get(condition_group=detector.workflow_condition_group)
            assert condition.type == Condition.ANOMALY_DETECTION
            assert condition.condition_result == DetectorPriorityLevel.HIGH
            assert condition.comparison == {
                "sensitivity": "medium",
                "seasonality": "auto",
                "threshold_type": 0,
            }

            data_source = DataSource.objects.get(detectors=detector)
            subscription = QuerySubscription.objects.get(id=int(data_source.source_id))
            snuba_query = subscription.snuba_query
            assert subscription.project_id == project.id
            assert snuba_query.dataset == Dataset.EventsAnalyticsPlatform.value
            assert snuba_query.query == monitor.query
            assert snuba_query.aggregate == monitor.aggregate
            assert snuba_query.time_window == 15 * 60
            assert snuba_query.resolution == 15 * 60
            assert snuba_query.environment is None
            assert snuba_query.event_types == [SnubaQueryEventType.EventType.TRACE_ITEM_SPAN]

    def test_creates_disabled_monitors_without_anomaly_detection_plan(self) -> None:
        project = self.create_project(organization=self.organization, teams=[])

        with mock.patch(SEND_TO_SEER):
            created = ensure_default_agent_detectors(project)

        assert len(created) == len(DEFAULT_AGENT_MONITORS)
        assert not any(d.enabled for d in created)
        assert all(d.owner_team_id is None for d in created)

    def test_skips_monitors_that_exist(self) -> None:
        project = self.create_project()

        with mock.patch(SEND_TO_SEER):
            first = ensure_default_agent_detectors(project, DEFAULT_AGENT_MONITORS[:1])
            second = ensure_default_agent_detectors(project)
            third = ensure_default_agent_detectors(project)

        assert len(first) == 1
        assert len(second) == len(DEFAULT_AGENT_MONITORS) - 1
        assert third == []
        assert len(_agent_detectors(project)) == len(DEFAULT_AGENT_MONITORS)

    def test_skips_monitor_with_same_query_and_aggregate(self) -> None:
        project = self.create_project()
        cost = DEFAULT_AGENT_MONITORS[0]
        user_monitor = AgentMonitorConfig(
            name="My cost monitor", description="", query=cost.query, aggregate=cost.aggregate
        )

        with mock.patch(SEND_TO_SEER):
            ensure_default_agent_detectors(project, [user_monitor])
            created = ensure_default_agent_detectors(project)

        assert cost.name not in {d.name for d in created}
        assert len(_agent_detectors(project)) == len(DEFAULT_AGENT_MONITORS)

    def test_recreates_monitor_after_deletion(self) -> None:
        project = self.create_project()

        with mock.patch(SEND_TO_SEER):
            [detector] = ensure_default_agent_detectors(project, DEFAULT_AGENT_MONITORS[:1])
            detector.update(status=ObjectStatus.PENDING_DELETION)
            created = ensure_default_agent_detectors(project, DEFAULT_AGENT_MONITORS[:1])

        assert len(created) == 1

    def test_seer_failure_skips_only_that_monitor(self) -> None:
        project = self.create_project()

        with mock.patch(
            SEND_TO_SEER,
            side_effect=[None, ValidationError("Couldn't send data to Seer"), None],
        ):
            created = ensure_default_agent_detectors(project)

        assert [d.name for d in created] == [
            DEFAULT_AGENT_MONITORS[0].name,
            DEFAULT_AGENT_MONITORS[2].name,
        ]
        assert len(_agent_detectors(project)) == 2
        assert DataSource.objects.filter(detectors__project=project).count() == 2

    def test_sends_to_seer_as_system_without_viewer_context(self) -> None:
        project = self.create_project()
        seen: list[ViewerContext | None] = []

        with mock.patch(SEND_TO_SEER, side_effect=lambda _: seen.append(get_viewer_context())):
            ensure_default_agent_detectors(project, DEFAULT_AGENT_MONITORS[:1])

        [viewer_context] = seen
        assert viewer_context is not None
        assert viewer_context.actor is not None
        assert viewer_context.actor.type == ActorType.SYSTEM
        assert viewer_context.organization_id == project.organization_id


class CreateDefaultAgentMonitorsTaskTest(TestCase):
    def test_creates_monitors(self) -> None:
        project = self.create_project()

        with mock.patch(SEND_TO_SEER):
            create_default_agent_monitors(project_id=project.id)

        assert len(_agent_detectors(project)) == len(DEFAULT_AGENT_MONITORS)

    def test_missing_project(self) -> None:
        create_default_agent_monitors(project_id=0)


class FirstAgentSpanReceiverTest(TestCase):
    TASK = "sentry.ai_monitoring.tasks.create_default_agent_monitors.delay"

    @with_feature("organizations:default-agent-monitors")
    def test_queues_task_on_first_agent_span(self) -> None:
        with mock.patch(self.TASK) as mock_delay:
            first_insight_span_received.send_robust(
                project=self.project, module=InsightModules.AGENTS, sender=Project
            )

        mock_delay.assert_called_once_with(project_id=self.project.id)

    @with_feature("organizations:default-agent-monitors")
    def test_ignores_other_modules(self) -> None:
        with mock.patch(self.TASK) as mock_delay:
            first_insight_span_received.send_robust(
                project=self.project, module=InsightModules.MCP, sender=Project
            )

        mock_delay.assert_not_called()

    def test_ignores_orgs_without_flag(self) -> None:
        with mock.patch(self.TASK) as mock_delay:
            first_insight_span_received.send_robust(
                project=self.project, module=InsightModules.AGENTS, sender=Project
            )

        mock_delay.assert_not_called()
