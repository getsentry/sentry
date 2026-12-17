from sentry.constants import ObjectStatus
from sentry.monitors.logic.resolve_issue import resolve_incident_group
from sentry.monitors.models import Monitor, MonitorIncident, get_detector_for_monitor


def update_monitor_status(monitor: Monitor, status: int) -> None:
    monitor.update(status=status)
    sync_cron_detector_enabled(monitor)


def sync_cron_detector_enabled(monitor: Monitor) -> None:
    detector = get_detector_for_monitor(monitor)
    enabled = monitor.status == ObjectStatus.ACTIVE
    if detector and detector.enabled != enabled:
        detector.update(enabled=enabled)
    if monitor.status == ObjectStatus.DISABLED:
        resolve_open_incident_groups(monitor)


def resolve_open_incident_groups(monitor: Monitor) -> None:
    """
    Resolve the issues of a monitor that won't get the check-in that would resolve them.
    """
    # The incidents stay open. If the monitor is enabled again and still fails, its next failure
    # reopens the issue.
    for incident in MonitorIncident.objects.filter(monitor=monitor, resolving_checkin__isnull=True):
        resolve_incident_group(incident, monitor.project_id)
