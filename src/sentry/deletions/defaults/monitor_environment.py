from sentry.constants import ObjectStatus
from sentry.deletions.base import (
    BaseRelation,
    ModelDeletionTask,
    ModelRelation,
)
from sentry.models.project import Project
from sentry.monitors.logic.resolve_issue import resolve_monitor_environment_group
from sentry.monitors.models import MonitorEnvironment


class MonitorEnvironmentDeletionTask(ModelDeletionTask[MonitorEnvironment]):
    def get_child_relations(self, instance: MonitorEnvironment) -> list[BaseRelation]:
        from sentry.monitors import models

        return [
            ModelRelation(
                models.MonitorIncident,
                {"monitor_environment_id": instance.id},
            ),
            ModelRelation(
                models.MonitorCheckIn,
                {"monitor_environment_id": instance.id},
                ModelDeletionTask,
                # Skip marking as in progress for deletion since this can be a high volume delete
                mark_in_progress=False,
                # Rate limit check-in deletions so a large delete doesn't spike DB load
                rate_limit_option="deletions.monitor-check-in.rate-limit",
            ),
        ]

    def delete_instance(self, instance: MonitorEnvironment) -> None:
        # When the whole project is being deleted, its issues go with it.
        if Project.objects.filter(
            id=instance.monitor.project_id, status=ObjectStatus.ACTIVE
        ).exists():
            resolve_monitor_environment_group(instance)

        super().delete_instance(instance)
