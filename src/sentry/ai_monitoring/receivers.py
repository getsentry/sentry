import time

from sentry.ai_monitoring.default_monitors import PENDING_AGENT_MONITORS_OPTION
from sentry.constants import InsightModules
from sentry.models.options.project_option import ProjectOption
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
        # The signal can fire more than once, so keep the first time.
        ProjectOption.objects.get_or_create(
            project=project,
            key=PENDING_AGENT_MONITORS_OPTION,
            defaults={"value": int(time.time())},
        )
