from taskbroker_client.retry import Retry

from sentry.ai_monitoring.default_monitors.detectors import (
    AgentMonitorCreationError,
    ensure_default_agent_detectors,
)
from sentry.models.project import Project
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import ai_agent_monitoring_tasks


@instrumented_task(
    name="sentry.ai_monitoring.default_monitors.tasks.create_default_agent_monitors",
    namespace=ai_agent_monitoring_tasks,
    silo_mode=SiloMode.CELL,
    processing_deadline_duration=150,
    # Creating monitors is idempotent, so a retry only creates the ones that failed.
    # The signal fires once per project, so retry long enough to ride out a Seer outage.
    retry=Retry(times=5, delay=300, on=(Exception,)),
    # Each failed monitor is already reported with its cause.
    silenced_exceptions=(AgentMonitorCreationError,),
)
def create_default_agent_monitors(project_id: int) -> None:
    try:
        project = Project.objects.get_from_cache(id=project_id)
    except Project.DoesNotExist:
        return

    ensure_default_agent_detectors(project)
