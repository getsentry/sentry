from unittest import mock

from sentry.constants import InsightModules
from sentry.models.project import Project
from sentry.signals import first_insight_span_received
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.features import with_feature


@mock.patch("sentry.ai_monitoring.receivers.create_default_agent_monitors.delay")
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
