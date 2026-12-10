from typing import Any

from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import performance_tasks

# Keep these task names registered while older schedulers and workers drain queued tasks.


@instrumented_task(
    name="sentry.tasks.on_demand_metrics.schedule_on_demand_check",
    namespace=performance_tasks,
    expires=180,
    processing_deadline_duration=120,
)
def schedule_on_demand_check() -> None:
    """Acknowledge a scheduler message for the retired widget spec checks."""


@instrumented_task(
    name="sentry.tasks.on_demand_metrics.process_widget_specs",
    namespace=performance_tasks,
    expires=180,
    processing_deadline_duration=120,
)
def process_widget_specs(widget_query_ids: list[int], **kwargs: Any) -> None:
    """Acknowledge a batch of retired widget spec checks."""
