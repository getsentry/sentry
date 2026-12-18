from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.db import router, transaction
from django.db.models import Q
from django.utils import timezone

from sentry import analytics
from sentry.analytics.events.cron_monitor_broken_status_recovery import (
    CronMonitorBrokenStatusRecovery,
)
from sentry.monitors.logic.incident_occurrence import dispatch_incident_occurrence
from sentry.monitors.logic.resolve_issue import resolve_incident_group
from sentry.monitors.models import CheckInStatus, MonitorCheckIn, MonitorIncident, MonitorStatus
from sentry.monitors.tasks.detect_broken_monitor_envs import NUM_DAYS_BROKEN_PERIOD
from sentry.utils import metrics

logger = logging.getLogger(__name__)

# Covers the longest check-in retention and stops the lookup scanning an env's whole history.
LAST_SUCCESSFUL_LOOKBACK = timedelta(days=90)


@dataclass
class SimpleCheckIn:
    """
    A stripped down check in object
    """

    id: int
    date_added: datetime
    status: int

    @classmethod
    def from_checkin(cls, checkin: MonitorCheckIn) -> SimpleCheckIn:
        return cls(checkin.id, checkin.date_added, checkin.status)


def try_incident_threshold(
    failed_checkin: MonitorCheckIn,
    received: datetime,
    clock_tick: datetime | None = None,
) -> bool:
    """
    Determine if a monitor environment has reached it's incident threshold
    given the most recent failed check-in. When the threshold is reached a
    MonitorIncident will be created and an incident occurrence will be
    dispatched, which will later produce an issue occurrence.

    If an incident already exists additional occurrences will be dispatched.

    Returns True if we produce an incident occurrence.
    """
    from sentry.signals import monitor_environment_failed

    monitor_env = failed_checkin.monitor_environment

    failure_issue_threshold = monitor_env.monitor.config.get("failure_issue_threshold", 1)
    if not failure_issue_threshold:
        failure_issue_threshold = 1

    resolved_checkins: list[MonitorCheckIn] | None = None

    # check to see if we need to update the status
    if monitor_env.status in [MonitorStatus.OK, MonitorStatus.ACTIVE]:
        if failure_issue_threshold == 1:
            previous_checkins: list[SimpleCheckIn] = [SimpleCheckIn.from_checkin(failed_checkin)]
            resolved_checkins = [failed_checkin]
        else:
            previous_checkins = [
                SimpleCheckIn(**row)
                for row in
                # Using .values for performance reasons
                MonitorCheckIn.objects.filter(
                    monitor_environment=monitor_env, date_added__lte=failed_checkin.date_added
                )
                .order_by("-date_added")
                .values("id", "date_added", "status")[:failure_issue_threshold]
            ]

            # reverse the list after slicing in order to start with oldest check-in
            previous_checkins = list(reversed(previous_checkins))

            # If we have fewer check-ins than the threshold or any successful
            # check-ins within it, we have NOT reached an incident state.
            if len(previous_checkins) < failure_issue_threshold or any(
                checkin.status == CheckInStatus.OK for checkin in previous_checkins
            ):
                return False

        starting_checkin = previous_checkins[0]

        def last_successful_timestamp() -> datetime | None:
            return (
                MonitorCheckIn.objects.filter(
                    monitor_environment=monitor_env,
                    status=CheckInStatus.OK,
                    date_added__lte=starting_checkin.date_added,
                    date_added__gte=starting_checkin.date_added - LAST_SUCCESSFUL_LOOKBACK,
                )
                .order_by("-date_added")
                .values_list("date_added", flat=True)
                .first()
            )

        incident: MonitorIncident | None
        # Other processes must not see the failed status without its incident.
        with transaction.atomic(router.db_for_write(MonitorIncident)):
            monitor_env.status = MonitorStatus.ERROR
            monitor_env.save(update_fields=("status",))

            # get_or_create only calls the callable default when it creates the incident.
            incident, created = MonitorIncident.objects.get_or_create(
                monitor_environment=monitor_env,
                resolving_checkin=None,
                defaults={
                    "monitor": monitor_env.monitor,
                    "starting_checkin_id": starting_checkin.id,
                    "starting_timestamp": starting_checkin.date_added,
                    "last_successful_timestamp": last_successful_timestamp,
                    "grouphash": monitor_env.build_occurrence_fingerprint(),
                },
            )

            # An open incident already existed: the env went back to OK without
            # resolving it, or another process created it first.
            if not created:
                metrics.incr("monitors.incidents.reused_open_incident")
                last_successful = last_successful_timestamp()
                if last_successful is not None:
                    # A concurrent OK check-in can have stored a newer time.
                    updated = MonitorIncident.objects.filter(
                        Q(last_successful_timestamp__isnull=True)
                        | Q(last_successful_timestamp__lt=last_successful),
                        id=incident.id,
                    ).update(last_successful_timestamp=last_successful)
                    if updated:
                        incident.last_successful_timestamp = last_successful

    elif monitor_env.status == MonitorStatus.ERROR:
        # If the monitor was already in an incident there are no previous
        # check-ins to pass long when creating the occurrence
        previous_checkins = [SimpleCheckIn.from_checkin(failed_checkin)]
        resolved_checkins = [failed_checkin]

        # get the active incident from the monitor environment
        incident = monitor_env.active_incident
    else:
        # don't send occurrence for other statuses
        return False

    # Only create an occurrence if:
    # - We have an active incident and fingerprint
    # - The environment is not muted
    if not monitor_env.is_muted and incident:
        checkins = (
            resolved_checkins
            if resolved_checkins is not None
            else list(MonitorCheckIn.objects.filter(id__in=[c.id for c in previous_checkins]))
        )
        for checkin in checkins:
            dispatch_incident_occurrence(checkin, checkins, incident, received, clock_tick)

    monitor_environment_failed.send(monitor_environment=monitor_env, sender=type(monitor_env))

    return True


def try_incident_resolution(ok_checkin: MonitorCheckIn) -> bool:
    """
    Attempt to resolve any open incidents for a monitor given he most recent
    successful check-in.

    Returns True if the incident was resolved.
    """
    monitor_env = ok_checkin.monitor_environment

    if monitor_env.status == MonitorStatus.OK or ok_checkin.status != CheckInStatus.OK:
        return False

    recovery_threshold = monitor_env.monitor.config.get("recovery_threshold", 1)
    if not recovery_threshold:
        recovery_threshold = 1

    # Run incident logic if recovery threshold is set
    if recovery_threshold > 1:
        # Check if our incident is recovering
        previous_checkins = (
            MonitorCheckIn.objects.filter(monitor_environment=monitor_env)
            .values("id", "date_added", "status")
            .order_by("-date_added")[:recovery_threshold]
        )

        # Incident recovers when we have successive threshold check-ins
        incident_recovering = all(
            previous_checkin["status"] == CheckInStatus.OK for previous_checkin in previous_checkins
        )
    else:
        # Mark any open incidents as recovering by default
        incident_recovering = True

    if not incident_recovering:
        # Out-of-order OK check-ins must not move the timestamp back.
        MonitorIncident.objects.filter(
            Q(last_successful_timestamp__isnull=True)
            | Q(last_successful_timestamp__lt=ok_checkin.date_added),
            monitor_environment=monitor_env,
            resolving_checkin=None,
        ).update(last_successful_timestamp=ok_checkin.date_added)
        return False

    incident = monitor_env.active_incident
    if incident:
        incident.update(
            resolving_checkin=ok_checkin,
            resolving_timestamp=ok_checkin.date_added,
        )
        resolve_incident_group(incident, monitor_env.monitor.project_id)
        logger.info(
            "monitors.logic.mark_ok.resolving_incident",
            extra={
                "monitor_env_id": monitor_env.id,
                "incident_id": incident.id,
                "grouphash": incident.grouphash,
            },
        )
        # if incident was longer than the broken env time, check if there was a
        # broken detection that is also now resolved
        if (
            incident.starting_timestamp is not None
            and incident.starting_timestamp
            <= timezone.now() - timedelta(days=NUM_DAYS_BROKEN_PERIOD)
        ):
            if incident.monitorenvbrokendetection_set.exists():
                analytics.record(
                    CronMonitorBrokenStatusRecovery(
                        organization_id=monitor_env.monitor.organization_id,
                        project_id=monitor_env.monitor.project_id,
                        monitor_id=monitor_env.monitor.id,
                        monitor_env_id=monitor_env.id,
                    )
                )

    return True
