from django.apps import AppConfig


class AiMonitoringConfig(AppConfig):
    name = "sentry.ai_monitoring"

    def ready(self) -> None:
        import sentry.ai_monitoring.default_monitors.receivers  # NOQA
