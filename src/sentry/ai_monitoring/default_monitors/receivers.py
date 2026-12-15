from typing import Any

from sentry import features
from sentry.ai_monitoring.default_monitors.tasks import create_default_agent_monitors
from sentry.constants import InsightModules
from sentry.models.project import Project
from sentry.signals import first_insight_span_received


@first_insight_span_received.connect(
    weak=False, dispatch_uid="ai_monitoring.create_default_agent_monitors"
)
def create_default_agent_monitors_on_first_agent_span(
    project: Project, module: InsightModules, **kwargs: Any
) -> None:
    if module != InsightModules.AGENTS:
        return
    if not features.has("organizations:default-agent-monitors", project.organization):
        return

    create_default_agent_monitors.delay(project_id=project.id)
