from sentry.notifications.notification_action.registry import metric_alert_handler_registry
from sentry.notifications.notification_action.types import BaseMetricAlertHandler
from sentry.notifications.platform.types import ALERT_ACTION_PROVIDERS

# BaseMetricAlertHandler sends these through the notification platform, so they need no subclass.
for action_type in ALERT_ACTION_PROVIDERS:
    metric_alert_handler_registry.register(action_type)(BaseMetricAlertHandler)
