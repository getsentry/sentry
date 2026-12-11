from django.db import connections, router
from django.test.utils import CaptureQueriesContext

from sentry.api.serializers import serialize
from sentry.monitors.logic.checkin_config import get_checkin_config_id
from sentry.monitors.models import (
    CheckInStatus,
    Monitor,
    MonitorEnvironment,
    ScheduleType,
)
from sentry.monitors.serializers import (
    MonitorCheckInSerializer,
    MonitorEnvironmentSerializer,
    MonitorSerializer,
)
from sentry.monitors.utils import ensure_cron_detector
from sentry.testutils.cases import TestCase
from sentry.workflow_engine.models import DataSourceDetector


class MonitorEnvironmentSerializerTest(TestCase):
    def test_serialize_with_deleted_environment(self) -> None:
        """
        Test that MonitorEnvironmentSerializer handles missing environments gracefully.
        This can happen when an environment is deleted but MonitorEnvironment records still reference it.

        Regression test for https://sentry.sentry.io/issues/SENTRY-5CTA/
        """
        monitor = self.create_monitor()
        # Create a monitor environment with a non-existent environment_id
        monitor_env = MonitorEnvironment.objects.create(
            monitor=monitor,
            environment_id=999999,  # Non-existent environment ID
        )

        # This should not raise a KeyError
        result = serialize([monitor_env], self.user, MonitorEnvironmentSerializer())

        assert len(result) == 1
        # When environment is missing, the serialization should still work
        # The name will be "[removed]" since the environment doesn't exist
        assert result[0]["name"] == "[removed]"


class MonitorSerializerOwnerTest(TestCase):
    def test_serialize_with_user_owner(self) -> None:
        monitor = self.create_monitor(owner_user_id=self.user.id)

        result = serialize(monitor, self.user, MonitorSerializer())

        assert result["owner"] == {
            "type": "user",
            "id": str(self.user.id),
            "name": self.user.get_display_name(),
            "email": self.user.email,
        }

    def test_serialize_with_team_owner(self) -> None:
        team = self.create_team(organization=self.organization)
        monitor = self.create_monitor(owner_user_id=None, owner_team_id=team.id)

        result = serialize(monitor, self.user, MonitorSerializer())

        assert result["owner"] == {
            "type": "team",
            "id": str(team.id),
            "name": team.slug,
        }

    def test_serialize_with_no_owner(self) -> None:
        monitor = self.create_monitor(owner_user_id=None, owner_team_id=None)

        result = serialize(monitor, self.user, MonitorSerializer())

        assert result["owner"] is None

    def test_serialize_with_unresolved_owner(self) -> None:
        """
        Tests a case where an invalid user ID is provided. While contrived
        in this test, it can happen if a user is deleted in control, but
        awaiting tombstone cleanup in cell.
        """
        monitor = self.create_monitor(owner_user_id=123456789)

        result = serialize(monitor, self.user, MonitorSerializer())

        assert result["owner"] is None

    def test_serialize_mixed_resolved_and_unresolved_owners(self) -> None:
        """
        Regression test for a case where a monitor has an unresolvable actor,
        which can cause misalignment in serialized actor data.
        """
        team = self.create_team(organization=self.organization)
        user_owned = self.create_monitor(owner_user_id=self.user.id)
        unresolved_owned = self.create_monitor(owner_user_id=123456789)
        team_owned = self.create_monitor(owner_user_id=None, owner_team_id=team.id)

        result = serialize(
            [user_owned, unresolved_owned, team_owned], self.user, MonitorSerializer()
        )

        by_slug = {item["slug"]: item for item in result}
        assert by_slug[user_owned.slug]["owner"] == {
            "type": "user",
            "id": str(self.user.id),
            "name": self.user.get_display_name(),
            "email": self.user.email,
        }
        assert by_slug[team_owned.slug]["owner"] == {
            "type": "team",
            "id": str(team.id),
            "name": team.slug,
        }
        assert by_slug[unresolved_owned.slug]["owner"] is None


class MonitorCheckInSerializerTest(TestCase):
    def test_serialize_with_deleted_environment(self) -> None:
        """
        Test that MonitorCheckInSerializer handles missing environments gracefully.
        This can happen when an environment is deleted but check-ins still reference it.

        Regression test for https://sentry.sentry.io/issues/SENTRY-5CTA/
        """
        monitor = self.create_monitor()
        # Create a monitor environment with a non-existent environment_id
        monitor_env = MonitorEnvironment.objects.create(
            monitor=monitor,
            environment_id=999999,  # Non-existent environment ID
        )

        checkin = self.create_monitor_checkin(
            monitor_environment=monitor_env,
            status=CheckInStatus.OK,
        )

        # This should not raise a KeyError
        result = serialize([checkin], self.user, MonitorCheckInSerializer())

        assert len(result) == 1
        # When environment is missing, environment should be "[removed]"
        assert result[0]["environment"] == "[removed]"

    def test_serialize_checkin_config(self) -> None:
        monitor = self.create_monitor()
        monitor_env = self.create_monitor_environment(
            monitor=monitor, environment_id=self.environment.id
        )
        config = {
            "schedule": "0 0 * * *",
            "schedule_type": ScheduleType.CRONTAB,
            "timezone": "US/Arizona",
            "max_runtime": 30,
            "checkin_margin": 5,
        }
        snapshot = self.create_monitor_checkin(
            monitor_environment=monitor_env,
            status=CheckInStatus.OK,
            checkin_config_id=get_checkin_config_id(config),
        )

        result = serialize([snapshot], self.user, MonitorCheckInSerializer())

        assert result[0]["monitorConfig"] == {**config, "schedule_type": "crontab"}

    def test_serialize_with_missing_checkin_config(self) -> None:
        monitor = self.create_monitor()
        monitor_env = self.create_monitor_environment(
            monitor=monitor, environment_id=self.environment.id
        )
        checkin = self.create_monitor_checkin(
            monitor_environment=monitor_env,
            status=CheckInStatus.OK,
            checkin_config_id=999999,
        )

        result = serialize([checkin], self.user, MonitorCheckInSerializer())

        assert dict(result[0]["monitorConfig"]) == {}


class MonitorSerializerDetectorIdTest(TestCase):
    def test_serialize_with_detector(self) -> None:
        monitor = self.create_monitor()
        detector = ensure_cron_detector(monitor)
        assert detector is not None

        result = serialize(monitor, self.user, MonitorSerializer())

        assert result["detectorId"] == str(detector.id)

    def test_serialize_without_detector(self) -> None:
        monitor = self.create_monitor()

        result = serialize(monitor, self.user, MonitorSerializer())

        assert result["detectorId"] is None

    def test_serialize_many_resolves_detectors_in_one_query(self) -> None:
        def count_detector_queries(monitors: list[Monitor]) -> int:
            connection = connections[router.db_for_read(DataSourceDetector)]
            with CaptureQueriesContext(connection) as ctx:
                serialize(monitors, self.user, MonitorSerializer())
            return sum(
                1
                for query in ctx.captured_queries
                if DataSourceDetector._meta.db_table in query["sql"]
            )

        one = [self.create_monitor()]
        many = [self.create_monitor() for _ in range(3)]
        ensure_cron_detector(one[0])
        detectors = [ensure_cron_detector(monitor) for monitor in many[:2]]

        assert count_detector_queries(one) == 1
        assert count_detector_queries(many) == 1

        result = serialize(many, self.user, MonitorSerializer())
        assert [item["detectorId"] for item in result] == [
            *(str(detector.id) for detector in detectors if detector),
            None,
        ]
