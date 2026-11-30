from sentry.notifications.notification_action.registry import metric_alert_handler_registry
from sentry.notifications.notification_action.types import BaseMetricAlertHandler
from sentry.workflow_engine.models import Action


@metric_alert_handler_registry.register(Action.Type.MSTEAMS)
class MSTeamsMetricAlertHandler(BaseMetricAlertHandler):
    pass
