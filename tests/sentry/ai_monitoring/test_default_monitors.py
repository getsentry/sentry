from contextlib import AbstractContextManager, ExitStack
from dataclasses import replace
from unittest import mock

import pytest

from sentry.ai_monitoring.default_monitors import (
    DEFAULT_AGENT_MONITORS,
    _create_span_anomaly_monitor,
    ensure_default_agent_detectors,
)
from sentry.snuba.dataset import Dataset
from sentry.snuba.models import QuerySubscription
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.features import with_feature
from sentry.viewer_context import Actor, ActorType, ViewerContext, get_viewer_context
from sentry.workflow_engine.models import DataSource, Detector
from sentry.workflow_engine.models.data_condition import Condition, DataCondition
from sentry.workflow_engine.types import DetectorPriorityLevel, DetectorType

SEND_TO_SEER = "sentry.ai_monitoring.default_monitors.send_new_detector_data"
COST, TOOLS, _ = DEFAULT_AGENT_MONITORS
NAMES = [monitor.name for monitor in DEFAULT_AGENT_MONITORS]


@mock.patch(SEND_TO_SEER)
@with_feature(["organizations:visibility-explore-view", "organizations:anomaly-detection-alerts"])
class EnsureDefaultAgentDetectorsTest(TestCase):
    def monitor_names(self) -> list[str]:
        return sorted(
            Detector.objects.filter(
                project=self.project, type=DetectorType.METRIC_ISSUE
            ).values_list("name", flat=True)
        )

    def test_creates_monitors(self, mock_send: mock.MagicMock) -> None:
        viewer_contexts = []
        mock_send.side_effect = lambda _: viewer_contexts.append(get_viewer_context())

        ensure_default_agent_detectors(self.project)

        assert self.monitor_names() == sorted(NAMES)
        # Seer is called once per monitor, as the system.
        assert viewer_contexts == 3 * [
            ViewerContext(
                actor=Actor(type=ActorType.SYSTEM),
                organization_id=self.organization.id,
                project_id=self.project.id,
            )
        ]
        detector = Detector.objects.get(project=self.project, name=COST.name)
        assert detector.owner is None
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
        assert (snuba_query.query, snuba_query.aggregate) == COST.key
        assert snuba_query.dataset == Dataset.EventsAnalyticsPlatform.value
        assert snuba_query.time_window == snuba_query.resolution == 15 * 60

    def test_skips_monitor_a_user_already_has(self, mock_send: mock.MagicMock) -> None:
        _create_span_anomaly_monitor(self.project, replace(COST, name="Mine"))
        # The same query in another project doesn't count.
        other = self.create_project(organization=self.organization)
        _create_span_anomaly_monitor(other, replace(TOOLS, name="Mine"))

        ensure_default_agent_detectors(self.project)

        assert self.monitor_names() == sorted(["Mine", *NAMES[1:]])

    def test_skips_orgs_that_cant_have_the_monitors(self, mock_send: mock.MagicMock) -> None:
        cases: dict[str, list[AbstractContextManager[object]]] = {
            "no span monitors": [self.feature({"organizations:visibility-explore-view": False})],
            "no anomaly detection": [
                self.feature({"organizations:anomaly-detection-alerts": False})
            ],
        }
        for case, contexts in cases.items():
            with self.subTest(case), ExitStack() as stack:
                for context in contexts:
                    stack.enter_context(context)
                ensure_default_agent_detectors(self.project)
                assert self.monitor_names() == []

    def test_creates_other_monitors_then_raises_on_failure(self, mock_send: mock.MagicMock) -> None:
        mock_send.side_effect = [None, Exception("Seer unavailable"), None]

        with pytest.raises(Exception, match="Failed to create some default agent monitors"):
            ensure_default_agent_detectors(self.project)

        assert self.monitor_names() == sorted([NAMES[0], NAMES[2]])
        assert not QuerySubscription.objects.filter(
            project=self.project,
            snuba_query__query=TOOLS.query,
            snuba_query__aggregate=TOOLS.aggregate,
        ).exists()

        mock_send.side_effect = None
        ensure_default_agent_detectors(self.project)
        assert self.monitor_names() == sorted(NAMES)
