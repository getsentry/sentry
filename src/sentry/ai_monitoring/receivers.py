import time

from sentry.ai_monitoring.default_monitors import PENDING_AGENT_MONITORS_OPTION
from sentry.constants import InsightModules
from sentry.models.project import Project
from sentry.signals import first_insight_span_received


@first_insight_span_received.connect(
    weak=False, dispatch_uid="ai_monitoring.mark_default_agent_monitors_pending"
)
def mark_default_agent_monitors_pending(
    project: Project, module: InsightModules, **kwargs: object
) -> None:
    if module == InsightModules.AGENTS:
        # `schedule_default_agent_monitors` creates the monitors later.
        project.update_option(PENDING_AGENT_MONITORS_OPTION, int(time.time()))
