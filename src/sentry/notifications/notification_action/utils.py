import logging

from django.db import router, transaction

from sentry import features
from sentry.incidents.grouptype import MetricIssue
from sentry.incidents.models.incident import IncidentStatus
from sentry.incidents.typings.metric_detector import (
    AlertContext,
    MetricIssueContext,
    NotificationContext,
    OpenPeriodContext,
)
from sentry.integrations.metric_alerts import build_workflow_link, incident_attachment_info
from sentry.investigations.services import agentic_breached_metric_source_key
from sentry.models.activity import Activity
from sentry.models.organization import Organization
from sentry.notebooks.access import has_notebooks_access
from sentry.notebooks.models import Notebook, NotebookStatus
from sentry.notifications.notification_action.registry import (
    activity_handler_registry,
    group_type_notification_registry,
    issue_alert_handler_registry,
    metric_alert_handler_registry,
)
from sentry.notifications.notification_action.types import (
    ActivityHandlerValidationError,
    BaseMetricAlertHandler,
)
from sentry.notifications.platform.templates.issue import (
    IssueNotificationData,
    SerializableRuleProxy,
)
from sentry.notifications.platform.templates.metric_alert import MetricAlertNotificationData
from sentry.services.eventstore.models import GroupEvent
from sentry.utils import metrics
from sentry.utils.registry import NoRegistrationExistsError
from sentry.workflow_engine.models import Action
from sentry.workflow_engine.registry import action_handler_registry
from sentry.workflow_engine.types import ActionHandler, ActionInvocation

logger = logging.getLogger(__name__)


def execute_via_group_type_registry(invocation: ActionInvocation) -> None:
    """
    Generic "notification action handler" this method will lookup which registry
    to send the notification to, based on the type of detector that created it.

    This currently only supports the following detector types: 'error', 'metric_issue'

    If an `Activity` model for a `Group` is provided in the event data
    it will send an activity notification instead.
    """
    if isinstance(invocation.event_data.event, Activity):
        # TODO - this is a workaround to ensure a notification is sent about the issue.
        # We'll need to update this in the future to read the notification configuration
        # from the Action, then get the template for the activity, and send it to that
        # integration.
        # If it is a metric issue resolution, we need to execute the metric alert handler
        # Else we can use the activity.send_notification() method to send the notification.
        if (
            invocation.event_data.event.type in BaseMetricAlertHandler.ACTIVITIES_TO_INVOKE_ON
            and invocation.event_data.require_group().type == MetricIssue.type_id
        ):
            if _is_ticket_creation_action(invocation.action):
                # Ticketing actions create a ticket when the metric issue opens; there is
                # nothing to do when it resolves, and there is no metric alert handler for them.
                logger.info(
                    "Skipping ticket creation action for metric issue resolution",
                    extra={
                        "action_id": invocation.action.id,
                        "action_type": invocation.action.type,
                        "detector_id": invocation.detector.id,
                    },
                )
                metrics.incr(
                    "notification_action.metric_resolution.ticketing_action_skipped",
                    tags={"action_type": invocation.action.type},
                    sample_rate=1.0,
                )
                return None
            return execute_via_metric_alert_handler(invocation)

        try:
            return execute_via_activity_type_registry(invocation=invocation)
        except (NoRegistrationExistsError, ActivityHandlerValidationError):
            logger.exception(
                "Error executing via activity type registry",
                extra={
                    "action_id": invocation.action.id,
                    "detector_id": invocation.detector.id,
                    "organization_id": invocation.detector.linked_project.organization_id,
                },
            )
        return invocation.event_data.event.send_notification()

    try:
        handler = group_type_notification_registry.get(invocation.detector.type)
        handler.handle_workflow_action(invocation)
    except NoRegistrationExistsError:
        # If the grouptype is not registered, we can just use the issue alert handler
        # This is so that notifications will still be sent for that group type if we forget to register a handler
        # Most grouptypes are sent to issue alert handlers
        logger.warning(
            "group_type_notification_registry.get.NoRegistrationExistsError",
            extra={"detector_id": invocation.detector.id, "action_id": invocation.action.id},
        )
        return execute_via_issue_alert_handler(invocation)
    except Exception:
        logger.exception(
            "Error executing via group type registry",
            extra={"detector_id": invocation.detector.id, "action_id": invocation.action.id},
        )
        raise


def _is_ticket_creation_action(action: Action) -> bool:
    try:
        handler = action_handler_registry.get(action.type)
    except NoRegistrationExistsError:
        return False
    return handler.group == ActionHandler.Group.TICKET_CREATION


def execute_via_issue_alert_handler(invocation: ActionInvocation) -> None:
    """
    This exists so that all ticketing actions can use the same handler as issue alerts since that's the only way we can
    ensure that the same thread is used for the notification action.
    """
    try:
        handler = issue_alert_handler_registry.get(invocation.action.type)
        handler.invoke_legacy_registry(invocation)
    except NoRegistrationExistsError:
        logger.exception(
            "No notification handler found for action type: %s",
            invocation.action.type,
            extra={"action_id": invocation.action.id, "detector_id": invocation.detector.id},
        )
        raise
    except Exception:
        logger.exception(
            "Error executing via issue alert handler",
            extra={"action_id": invocation.action.id, "detector_id": invocation.detector.id},
        )
        raise


def execute_via_metric_alert_handler(invocation: ActionInvocation) -> None:
    """
    This exists so that all metric alert resolution actions can use the same handler as metric alerts
    """
    try:
        handler = metric_alert_handler_registry.get(invocation.action.type)
        handler.invoke_legacy_registry(invocation)
    except NoRegistrationExistsError:
        logger.exception(
            "No notification handler found for action type: %s",
            invocation.action.type,
            extra={"action_id": invocation.action.id, "detector_id": invocation.detector.id},
        )
        raise
    except Exception:
        logger.exception(
            "Error executing via metric alert handler in legacy registry",
            extra={"action_id": invocation.action.id, "detector_id": invocation.detector.id},
        )
        raise


def issue_notification_data_factory(invocation: ActionInvocation) -> IssueNotificationData:
    action = invocation.action
    detector = invocation.detector
    event_data = invocation.event_data

    handler = issue_alert_handler_registry.get(action.type)
    context = handler.create_action_context(
        action, detector, event_data, workflow_id=invocation.workflow_id
    )
    rule_data = handler.build_rule_data_from_action(action, detector, context.origin)
    rule = SerializableRuleProxy.from_action_context(
        context,
        data=dict(rule_data),
    )
    tags = action.data.get("tags", None)
    tag_list = [tag.strip() for tag in tags.split(",")] if tags else None
    notes = action.data.get("notes", None)

    event_id = getattr(event_data.event, "event_id", None) if event_data.event else None
    occurrence_id = (
        event_data.event.occurrence_id if isinstance(event_data.event, GroupEvent) else None
    )

    return IssueNotificationData(
        organization_id=event_data.require_group().project.organization_id,
        tags=tag_list,
        notes=notes,
        event_id=event_id,
        occurrence_id=occurrence_id,
        group_id=event_data.require_group().id,
        integration_id=action.integration_id,
        notification_uuid=invocation.notification_uuid,
        rule=rule,
    )


def _get_metric_alert_investigation_url(
    *, organization: Organization, group_id: int, open_period_id: int
) -> str | None:
    try:
        # Roll back lookup errors before continuing the notification's database work.
        database = router.db_for_read(Notebook)
        with transaction.atomic(using=database):
            investigation = (
                Notebook.objects.using(database)
                .filter(
                    organization=organization,
                    source_key="v2:"
                    + agentic_breached_metric_source_key(
                        {"ref": {"groupId": group_id, "openPeriodId": open_period_id}}
                    ),
                    status=NotebookStatus.ACTIVE,
                )
                .select_related("organization")
                .first()  # noqa: S035
            )
            return investigation.get_absolute_url() if investigation is not None else None
    except Exception:
        logger.exception(
            "notifications.metric_alert.investigation_lookup_failed",
            extra={
                "organization_id": organization.id,
                "group_id": group_id,
                "open_period_id": open_period_id,
            },
        )
        return None


def metric_alert_notification_data_factory(
    *,
    action_type: str,
    notification_context: NotificationContext,
    alert_context: AlertContext,
    metric_issue_context: MetricIssueContext,
    open_period_context: OpenPeriodContext,
    organization: Organization,
    notification_uuid: str,
    chart_url: str | None,
) -> MetricAlertNotificationData:
    if notification_context.integration_id is None:
        raise ValueError("Integration ID is None")

    if notification_context.target_identifier is None:
        raise ValueError("Target identifier is None")

    if action_type == Action.Type.SLACK_STAGING:
        action_type = Action.Type.SLACK
    attachment_info = incident_attachment_info(
        organization=organization,
        alert_context=alert_context,
        metric_issue_context=metric_issue_context,
        notification_uuid=notification_uuid,
        referrer=f"metric_alert_{action_type}",
    )
    show_investigation_button = (
        action_type == Action.Type.SLACK
        and metric_issue_context.group is not None
        and metric_issue_context.new_status != IncidentStatus.CLOSED
        and has_notebooks_access(organization)
        and features.has("organizations:investigations-slack", organization)
    )
    investigation_url = None
    if show_investigation_button:
        investigation_url = _get_metric_alert_investigation_url(
            organization=organization,
            group_id=metric_issue_context.id,
            open_period_id=open_period_context.id,
        )

    workflow_link = None
    if notification_context.workflow_id is not None:
        workflow_link = build_workflow_link(organization, notification_context.workflow_id)

    return MetricAlertNotificationData(
        group_id=metric_issue_context.id,
        organization_id=organization.id,
        notification_uuid=notification_uuid,
        action_id=notification_context.id,
        open_period_context=open_period_context,
        new_status=metric_issue_context.new_status.value,
        title=attachment_info["title"],
        title_link=attachment_info["title_link"],
        text=attachment_info["text"],
        chart_url=chart_url,
        notes=notification_context.notes,
        workflow_name=notification_context.workflow_name,
        workflow_link=workflow_link,
        show_investigation_button=show_investigation_button,
        investigation_url=investigation_url,
    )


def execute_via_activity_type_registry(invocation: ActionInvocation) -> None:
    logging_ctx = {
        "action_id": invocation.action.id,
        "detector_id": invocation.detector.id,
        "action_type": invocation.action.type,
    }
    try:
        handler = activity_handler_registry.get(invocation.action.type)
    except NoRegistrationExistsError:
        logger.exception("No activity handler found for action type", extra=logging_ctx)
        raise

    try:
        activity = handler.validate_activity(invocation=invocation)
    except (Exception, ActivityHandlerValidationError):
        logger.exception("Error validating activity for activity handler", extra=logging_ctx)
        raise

    try:
        handler.invoke_action(invocation=invocation, activity=activity)
    except Exception:
        logger.exception("Error invoking action via activity handler", extra=logging_ctx)
        raise
    logger.info("Invoked action via activity handler", extra=logging_ctx)
