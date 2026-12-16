from datetime import timedelta
from unittest import mock

from django.utils import timezone

from sentry.constants import ObjectStatus
from sentry.issues.producer import PayloadType
from sentry.models.group import Group, GroupStatus
from sentry.monitors.clock_tasks.check_timeout import mark_checkin_timeout
from sentry.monitors.grouptype import MonitorIncidentType
from sentry.monitors.logic.mark_failed import mark_failed
from sentry.monitors.logic.monitor_status import update_monitor_status
from sentry.monitors.models import CheckInStatus, MonitorIncident, MonitorStatus
from sentry.monitors.utils import ensure_cron_detector
from sentry.testutils.cases import TestCase


@mock.patch("sentry.monitors.logic.resolve_issue.produce_occurrence_to_kafka")
class UpdateMonitorStatusTest(TestCase):
    def setUp(self) -> None:
        self.monitor = self.create_monitor()
        self.monitor_environment = self.create_monitor_environment(
            monitor=self.monitor,
            environment_id=self.environment.id,
            status=MonitorStatus.ERROR,
        )
        self.incident = self.create_monitor_incident(
            monitor=self.monitor,
            monitor_environment=self.monitor_environment,
            grouphash=self.monitor_environment.build_occurrence_fingerprint(),
        )

    def test_disable_resolves_open_incident_issue(self, mock_produce: mock.MagicMock) -> None:
        update_monitor_status(self.monitor, ObjectStatus.DISABLED)

        mock_produce.assert_called_once()
        kwargs = mock_produce.call_args.kwargs
        assert kwargs["payload_type"] == PayloadType.STATUS_CHANGE
        assert kwargs["status_change"].fingerprint == [self.incident.grouphash]
        assert kwargs["status_change"].project_id == self.project.id
        assert kwargs["status_change"].new_status == GroupStatus.RESOLVED

    def test_disable_skips_resolved_incident(self, mock_produce: mock.MagicMock) -> None:
        self.incident.update(
            resolving_checkin=self.create_monitor_checkin(
                monitor_environment=self.monitor_environment, status=CheckInStatus.OK
            )
        )
        update_monitor_status(self.monitor, ObjectStatus.DISABLED)

        mock_produce.assert_not_called()

    def test_enable_does_not_resolve(self, mock_produce: mock.MagicMock) -> None:
        self.monitor.update(status=ObjectStatus.DISABLED)
        update_monitor_status(self.monitor, ObjectStatus.ACTIVE)

        mock_produce.assert_not_called()


class DisableMonitorIssueTest(TestCase):
    def setUp(self) -> None:
        self.now = timezone.now().replace(second=0, microsecond=0)
        self.monitor = self.create_monitor()
        self.monitor_environment = self.create_monitor_environment(
            monitor=self.monitor,
            environment_id=self.environment.id,
            status=MonitorStatus.OK,
        )
        ensure_cron_detector(self.monitor)

    def test_disable_resolves_issue_and_timeout_does_not_reopen_it(self) -> None:
        failed_checkin = self.create_monitor_checkin(
            monitor_environment=self.monitor_environment,
            status=CheckInStatus.ERROR,
            date_added=self.now - timedelta(minutes=40),
        )
        mark_failed(failed_checkin, failed_at=failed_checkin.date_added)
        group = Group.objects.get(project=self.project, type=MonitorIncidentType.type_id)
        assert group.status == GroupStatus.UNRESOLVED

        in_progress_checkin = self.create_monitor_checkin(
            monitor_environment=self.monitor_environment,
            status=CheckInStatus.IN_PROGRESS,
            date_added=self.now - timedelta(minutes=30),
        )
        update_monitor_status(self.monitor, ObjectStatus.DISABLED)
        group.refresh_from_db()
        assert group.status == GroupStatus.RESOLVED

        mark_checkin_timeout(in_progress_checkin.id, self.now)
        in_progress_checkin.refresh_from_db()
        assert in_progress_checkin.status == CheckInStatus.TIMEOUT
        group.refresh_from_db()
        assert group.status == GroupStatus.RESOLVED

    def test_timeout_on_disabled_monitor_does_not_create_issue(self) -> None:
        in_progress_checkin = self.create_monitor_checkin(
            monitor_environment=self.monitor_environment,
            status=CheckInStatus.IN_PROGRESS,
            date_added=self.now - timedelta(minutes=30),
        )
        update_monitor_status(self.monitor, ObjectStatus.DISABLED)

        mark_checkin_timeout(in_progress_checkin.id, self.now)

        assert not MonitorIncident.objects.filter(monitor=self.monitor).exists()
        assert not Group.objects.filter(type=MonitorIncidentType.type_id).exists()
