from contextlib import AbstractContextManager, ExitStack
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
COST, TOOLS, AI_CALLS = DEFAULT_AGENT_MONITORS
NAMES = [name for _, _, _, name, _ in DEFAULT_AGENT_MONITORS]


def _monitor_names(project: Project) -> list[str]:
    return list(
        Detector.objects.filter(project=project, type=DetectorType.METRIC_ISSUE)
        .order_by("id")
        .values_list("name", flat=True)
    )


@mock.patch(SEND_TO_SEER)
@with_feature(["organizations:visibility-explore-view", "organizations:anomaly-detection-alerts"])
class EnsureDefaultAgentDetectorsTest(TestCase):
    def create_span_monitor(self, project: Project, query: str, aggregate: str) -> None:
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
        data_source = self.create_data_source(
            organization=project.organization,
            source_id=str(subscription.id),
            type=DATA_SOURCE_SNUBA_QUERY_SUBSCRIPTION,
        )
        detector = self.create_detector(project=project, type=MetricIssue.slug)
        self.create_data_source_detector(data_source=data_source, detector=detector)

    def test_creates_monitors(self, mock_send: mock.MagicMock) -> None:
        created = ensure_default_agent_detectors(self.project)

        assert [d.name for d in created] == NAMES
        assert mock_send.call_count == 3

        detector = created[0]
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
        assert (snuba_query.query, snuba_query.aggregate) == COST[:2]
        assert snuba_query.dataset == Dataset.EventsAnalyticsPlatform.value
        assert snuba_query.time_window == snuba_query.resolution == 15 * 60

    def test_skips_monitor_a_user_already_has(self, mock_send: mock.MagicMock) -> None:
        self.create_span_monitor(self.project, *COST[:2])
        # The same query in another project doesn't count.
        other = self.create_project(organization=self.organization)
        self.create_span_monitor(other, *TOOLS[:2])

        created = ensure_default_agent_detectors(self.project)

        assert [d.name for d in created] == NAMES[1:]
        assert ensure_default_agent_detectors(self.project) == []

    def test_skips_orgs_that_cant_have_the_monitors(self, mock_send: mock.MagicMock) -> None:
        cases: dict[str, list[AbstractContextManager[object]]] = {
            "no span monitors": [self.feature({"organizations:visibility-explore-view": False})],
            "no anomaly detection": [
                self.feature({"organizations:anomaly-detection-alerts": False})
            ],
            "monitor limit": [
                self.feature("organizations:workflow-engine-metric-detector-limit"),
                mock.patch("sentry.quotas.backend.get_metric_detector_limit", return_value=2),
            ],
            "subscription limit": [self.settings(MAX_QUERY_SUBSCRIPTIONS_PER_ORG=2)],
        }
        for case, contexts in cases.items():
            with self.subTest(case), ExitStack() as stack:
                for context in contexts:
                    stack.enter_context(context)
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

    def test_creates_other_monitors_then_raises_on_failure(self, mock_send: mock.MagicMock) -> None:
        mock_send.side_effect = [None, Exception("Seer unavailable"), None]

        with pytest.raises(AgentMonitorCreationError):
            ensure_default_agent_detectors(self.project)

        assert _monitor_names(self.project) == [NAMES[0], NAMES[2]]
        query, aggregate = TOOLS[:2]
        assert not QuerySubscription.objects.filter(
            project=self.project, snuba_query__query=query, snuba_query__aggregate=aggregate
        ).exists()

        mock_send.side_effect = None
        assert [d.name for d in ensure_default_agent_detectors(self.project)] == [NAMES[1]]

    def test_calls_seer_as_the_system(self, mock_send: mock.MagicMock) -> None:
        viewer_contexts = []
        mock_send.side_effect = lambda _: viewer_contexts.append(get_viewer_context())

        ensure_default_agent_detectors(self.project)

        assert viewer_contexts == 3 * [
            ViewerContext(
                actor=Actor(type=ActorType.SYSTEM),
                organization_id=self.organization.id,
                project_id=self.project.id,
            )
        ]
