from datetime import timedelta

from sentry.hybridcloud.rpc.service import dispatch_to_local_service
from sentry.notifications.models.pushdevice import PushDevice
from sentry.notifications.services import notifications_service
from sentry.silo.base import SiloMode
from sentry.testutils.cases import TestCase
from sentry.testutils.silo import all_silo_test, assume_test_silo_mode


@all_silo_test
class PushDeviceServiceTest(TestCase):
    def _device_ids(self) -> set[int]:
        with assume_test_silo_mode(SiloMode.CONTROL):
            return set(PushDevice.objects.values_list("id", flat=True))

    def test_get_push_devices(self) -> None:
        other_user = self.create_user()
        devices = [
            self.create_push_device(),
            self.create_push_device(environment="sandbox"),
            self.create_push_device(user=other_user),
        ]
        self.create_push_device(user=self.create_user())

        result = notifications_service.get_push_devices(user_ids=[self.user.id, other_user.id])

        assert [device.dict() for device in result] == [
            {
                "id": device.id,
                "user_id": device.user_id,
                "platform": device.platform,
                "bundle_id": device.bundle_id,
                "environment": device.environment,
            }
            for device in devices
        ]

    def test_get_push_device(self) -> None:
        device = self.create_push_device(token="abc123")

        result = notifications_service.get_push_device(device_id=device.id, user_id=self.user.id)

        assert result is not None
        assert result.id == device.id
        assert result.user_id == self.user.id
        assert result.token == "abc123"
        assert "abc123" not in repr(result)

    def test_get_push_device_of_another_user(self) -> None:
        device = self.create_push_device(user=self.create_user())

        assert (
            notifications_service.get_push_device(device_id=device.id, user_id=self.user.id) is None
        )

    def test_delete_dead_push_device(self) -> None:
        device = self.create_push_device()
        other_device = self.create_push_device()

        assert notifications_service.delete_dead_push_device(
            device_id=device.id, user_id=self.user.id, dead_since=device.date_updated
        )
        assert self._device_ids() == {other_device.id}

    def test_delete_keeps_device_registered_since(self) -> None:
        device = self.create_push_device()

        assert not notifications_service.delete_dead_push_device(
            device_id=device.id,
            user_id=self.user.id,
            dead_since=device.date_updated - timedelta(milliseconds=1),
        )
        assert self._device_ids() == {device.id}

    def test_delete_keeps_device_that_changed_users(self) -> None:
        device = self.create_push_device(user=self.create_user())

        assert not notifications_service.delete_dead_push_device(
            device_id=device.id, user_id=self.user.id, dead_since=device.date_updated
        )
        assert self._device_ids() == {device.id}

    def test_serialization_round_trip(self) -> None:
        device = self.create_push_device()
        with assume_test_silo_mode(SiloMode.CONTROL):
            result = dispatch_to_local_service(
                "notifications",
                "delete_dead_push_device",
                {
                    "device_id": device.id,
                    "user_id": self.user.id,
                    "dead_since": device.date_updated.isoformat(),
                },
            )

        assert result["value"] is True
