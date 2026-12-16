from unittest import mock

from sentry.constants import ObjectStatus
from sentry.issues.producer import PayloadType
from sentry.models.group import GroupStatus
from sentry.monitors.logic.monitor_status import update_monitor_status
from sentry.monitors.models import CheckInStatus, MonitorStatus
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
