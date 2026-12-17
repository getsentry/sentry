import logging
from functools import partial

from django.db import router, transaction

from sentry.integrations.slack.service import SlackService
from sentry.models.activity import Activity
from sentry.models.organization import Organization
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import integrations_tasks
from sentry.types.activity import ActivityType
from sentry.utils import metrics
from sentry.utils.safe import safe_execute

_default_logger = logging.getLogger(__name__)
_SUCCESS_METRIC = "sentry.integrations.slack.tasks.send_notifications_on_activity.send_activity_notifications.success"
_FAILURE_METRIC = "sentry.integrations.slack.tasks.send_notifications_on_activity.send_activity_notifications.failure"
_TASK_QUEUED_METRIC = (
    "sentry.integrations.slack.tasks.send_notifications_on_activity.activity_created_receiver"
)


@instrumented_task(
    name="sentry.integrations.slack.tasks.send_activity_notifications_to_slack_threads",
    namespace=integrations_tasks,
    processing_deadline_duration=30,
    silo_mode=SiloMode.CELL,
)
def send_activity_notifications_to_slack_threads(activity_id: int) -> None:
    log_params = {"activity_id": activity_id}

    try:
        activity = Activity.objects.select_related("project", "group").get(pk=activity_id)
    except Activity.DoesNotExist:
        _default_logger.info("activity does not exist", extra=log_params)
        return

    organization = Organization.objects.get_from_cache(id=activity.project.organization_id)
    log_params["organization_id"] = organization.id

    slack_service = SlackService.default()
    try:
        slack_service.notify_all_threads_for_activity(activity=activity)
        metrics.incr(
            _SUCCESS_METRIC,
            sample_rate=1.0,
        )
    except Exception as err:
        _default_logger.info(
            "Failed to send notifications for activity",
            exc_info=err,
            extra=log_params,
        )
        metrics.incr(
            _FAILURE_METRIC,
            sample_rate=1.0,
        )


def activity_created_receiver(instance: Activity, created: bool, **kwargs: object) -> None:
    """
    If an activity is created for an issue, this will trigger, and we can kick off an async process
    """
    log_params = {"activity_id": instance.id, "activity_object_created": created}

    if not created:
        _default_logger.info("instance is not created, skipping post processing", extra=log_params)
        return

    def enqueue() -> None:
        send_activity_notifications_to_slack_threads.apply_async(
            kwargs={"activity_id": instance.id}
        )

    # A Slack dispatch failure must not cancel resolution callbacks for a committed issue.
    transaction.on_commit(
        partial(safe_execute, enqueue)
        if instance.type == ActivityType.SET_RESOLVED_BY_AGE.value
        else enqueue,
        using=router.db_for_read(Activity),
    )

    metrics.incr(
        _TASK_QUEUED_METRIC,
        sample_rate=1.0,
    )
