from sentry.ai_monitoring.default_monitors import PENDING_AGENT_MONITORS_OPTION
from sentry.constants import InsightModules
from sentry.models.project import Project
from sentry.signals import first_insight_span_received
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.datetime import freeze_time


class FirstAgentSpanReceiverTest(TestCase):
    def send(self, module: InsightModules) -> None:
        first_insight_span_received.send(project=self.project, module=module, sender=Project)

    @freeze_time("2026-01-01T00:00:00Z")
    def test_marks_project_as_pending(self) -> None:
        self.send(InsightModules.AGENTS)
        assert self.project.get_option(PENDING_AGENT_MONITORS_OPTION) == 1767225600

    def test_ignores_other_modules(self) -> None:
        self.send(InsightModules.MCP)
        assert self.project.get_option(PENDING_AGENT_MONITORS_OPTION) is None
