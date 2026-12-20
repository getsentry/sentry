import logging

from sentry.constants import ObjectStatus
from sentry.deletions.base import BaseRelation, ModelDeletionTask, ModelRelation
from sentry.models.project import Project
from sentry.uptime.subscriptions.subscriptions import resolve_uptime_issue
from sentry.workflow_engine.models.detector import Detector

logger = logging.getLogger(__name__)


class DetectorDeletionTask(ModelDeletionTask[Detector]):
    manager_name = "objects_for_deletion"

    def get_child_relations(self, instance: Detector) -> list[BaseRelation]:
        from sentry.incidents.models.alert_rule import AlertRule
        from sentry.workflow_engine.models import (
            AlertRuleDetector,
            DataConditionGroup,
            DataSource,
        )

        model_relations: list[BaseRelation] = []

        # If this detector was dual-written from an AlertRule, cascade deletion
        # to the AlertRule. AlertRuleDeletionTask will handle cleaning up
        # AlertRuleDetector and AlertRuleWorkflow.
        # NOTE: AlertRule must be deleted before DataSource so that
        # QuerySubscriptionDeletionTask sees no remaining AlertRule referencing
        # the SnubaQuery and can safely delete it.
        alert_rule_ids = list(
            AlertRuleDetector.objects_for_deletion.filter(detector_id=instance.id).values_list(
                "alert_rule_id", flat=True
            )
        )
        if alert_rule_ids:
            model_relations.append(ModelRelation(AlertRule, {"id__in": alert_rule_ids}))

        # check that no other rows are related to the data source
        data_source_ids = DataSource.objects.filter(detector=instance.id).values_list(
            "id", flat=True
        )
        if data_source_ids:
            # this ensures we're not deleting a data source that's connected to another detector
            if (
                Detector.objects_for_deletion.filter(data_sources__in=[data_source_ids[0]]).count()
                == 1
            ):
                model_relations.append(ModelRelation(DataSource, {"detector": instance.id}))

        if instance.workflow_condition_group_id:
            model_relations.append(
                ModelRelation(DataConditionGroup, {"id": instance.workflow_condition_group_id})
            )

        return model_relations

    def delete_instance(self, instance: Detector) -> None:
        from sentry.incidents.grouptype import MetricIssue
        from sentry.uptime.subscriptions.subscriptions import remove_uptime_seat
        from sentry.uptime.types import GROUP_TYPE_UPTIME_DOMAIN_CHECK_FAILURE
        from sentry.workflow_engine.processors.detector import resolve_open_detector_issues

        if instance.type == GROUP_TYPE_UPTIME_DOMAIN_CHECK_FAILURE:
            try:
                remove_uptime_seat(instance)
            except Exception:
                logger.warning(
                    "detector.deletion.remove_uptime_seat_failed",
                    extra={"detector_id": instance.id},
                    exc_info=True,
                )

            # When the whole project is being deleted, its issues go with it.
            if (
                instance.detectorstate_set.filter(is_triggered=True).exists()
                and Project.objects.filter(
                    id=instance.project_id, status=ObjectStatus.ACTIVE
                ).exists()
            ):
                resolve_uptime_issue(instance)

        elif instance.type == MetricIssue.slug:
            # Nothing evaluates this detector after it is gone, so resolve its open issues
            # now. When the whole project is being deleted, its issues go with it.
            if Project.objects.filter(id=instance.project_id, status=ObjectStatus.ACTIVE).exists():
                resolve_open_detector_issues(instance)

        super().delete_instance(instance)
