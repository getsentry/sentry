from sentry.issues.producer import PayloadType, produce_occurrence_to_kafka
from sentry.issues.status_change_message import StatusChangeMessage
from sentry.models.group import GroupStatus
from sentry.monitors.models import MonitorEnvironment, MonitorIncident


def resolve_monitor_environment_group(monitor_environment: MonitorEnvironment) -> None:
    status_change = StatusChangeMessage(
        fingerprint=[monitor_environment.build_occurrence_fingerprint()],
        project_id=monitor_environment.monitor.project_id,
        new_status=GroupStatus.RESOLVED,
        new_substatus=None,
    )
    produce_occurrence_to_kafka(
        payload_type=PayloadType.STATUS_CHANGE,
        status_change=status_change,
    )


def resolve_incident_group(incident: MonitorIncident, project_id: int) -> None:
    status_change = StatusChangeMessage(
        fingerprint=[incident.grouphash],
        project_id=project_id,
        new_status=GroupStatus.RESOLVED,
        new_substatus=None,
        update_date=incident.resolving_timestamp,
    )
    produce_occurrence_to_kafka(
        payload_type=PayloadType.STATUS_CHANGE,
        status_change=status_change,
    )
