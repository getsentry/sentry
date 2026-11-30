from sentry.notifications.notification_action.registry import metric_alert_handler_registry
from sentry.notifications.notification_action.types import BaseMetricAlertHandler
from sentry.workflow_engine.models import Action


@metric_alert_handler_registry.register(Action.Type.SLACK)
class SlackMetricAlertHandler(BaseMetricAlertHandler):
    pass


@metric_alert_handler_registry.register(Action.Type.SLACK_STAGING)
class SlackStagingMetricAlertHandler(SlackMetricAlertHandler):
    pass
