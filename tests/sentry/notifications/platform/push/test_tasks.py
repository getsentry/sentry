from datetime import timedelta
from unittest import mock

from django.utils import timezone

from sentry.notifications.models.pushdevice import PushDevice
from sentry.notifications.platform.push.apns import ApnsDeadToken, ApnsFailure, ApnsSuccess
from sentry.notifications.platform.push.tasks import (
    MAX_INBOX_ITEM_IDS_PER_PUSH,
    queue_inbox_read_push,
    send_inbox_read_push,
    send_inbox_read_pushes,
)
from sentry.silo.base import SiloMode
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.silo import assume_test_silo_mode

TASKS = "sentry.notifications.platform.push.tasks"


class QueueInboxReadPushTest(TestCase):
    @with_feature("organizations:inbox-push-notifications")
    @mock.patch(f"{TASKS}.send_inbox_read_pushes.delay")
    def test_queues_at_most_one_push_of_ids(self, mock_delay: mock.MagicMock) -> None:
        ids = list(range(MAX_INBOX_ITEM_IDS_PER_PUSH + 5))

        queue_inbox_read_push(
            organization=self.organization, user_id=self.user.id, inbox_item_ids=ids
        )

        mock_delay.assert_called_once_with(
            user_id=self.user.id,
            organization_slug=self.organization.slug,
            inbox_item_ids=ids[:MAX_INBOX_ITEM_IDS_PER_PUSH],
        )

    @mock.patch(f"{TASKS}.send_inbox_read_pushes.delay")
    def test_requires_the_push_feature(self, mock_delay: mock.MagicMock) -> None:
        queue_inbox_read_push(
            organization=self.organization, user_id=self.user.id, inbox_item_ids=[1]
        )

        assert not mock_delay.called


class SendInboxReadPushesTest(TestCase):
    @mock.patch(f"{TASKS}.get_apns_client")
    @mock.patch(f"{TASKS}.send_inbox_read_push.delay")
    def test_queues_one_push_per_device(
        self, mock_delay: mock.MagicMock, mock_get_client: mock.MagicMock
    ) -> None:
        first = self.create_push_device(token="aa")
        second = self.create_push_device(token="bb")
        self.create_push_device(user=self.create_user(), token="cc")

        send_inbox_read_pushes(user_id=self.user.id, organization_slug="acme", inbox_item_ids=[1])

        assert sorted(call.kwargs["device_id"] for call in mock_delay.call_args_list) == sorted(
            [first.id, second.id]
        )

    @mock.patch(f"{TASKS}.get_apns_client", return_value=None)
    @mock.patch(f"{TASKS}.send_inbox_read_push.delay")
    def test_without_apns_credentials(
        self, mock_delay: mock.MagicMock, mock_get_client: mock.MagicMock
    ) -> None:
        self.create_push_device(token="aa")

        send_inbox_read_pushes(user_id=self.user.id, organization_slug="acme", inbox_item_ids=[1])

        assert not mock_delay.called


class SendInboxReadPushTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.device = self.create_push_device(token="abc123")
        client_patcher = mock.patch(f"{TASKS}.get_apns_client")
        self.mock_send = client_patcher.start().return_value.send
        self.addCleanup(client_patcher.stop)
        self.mock_send.return_value = ApnsSuccess(apns_id="apns-id-1")

    def _send(self) -> None:
        send_inbox_read_push(
            device_id=self.device.id,
            user_id=self.user.id,
            organization_slug="acme",
            inbox_item_ids=[5, 16],
        )

    def _device_exists(self) -> bool:
        with assume_test_silo_mode(SiloMode.CONTROL):
            return PushDevice.objects.filter(id=self.device.id).exists()

    def test_sends_a_background_push(self) -> None:
        self._send()

        kwargs = self.mock_send.call_args.kwargs
        assert kwargs["device"].token == "abc123"
        assert kwargs["background"] is True
        assert kwargs["payload"] == {
            "aps": {"content-available": 1},
            "type": "inbox.read",
            "organizationSlug": "acme",
            "inboxItemIds": ["5", "16"],
        }

    def test_skips_a_device_that_changed_users(self) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.device.update(user=self.create_user())

        self._send()

        assert not self.mock_send.called

    def test_deletes_a_dead_device(self) -> None:
        self.mock_send.return_value = ApnsDeadToken(
            dead_since=timezone.now() + timedelta(minutes=1)
        )

        self._send()

        assert not self._device_exists()

    def test_keeps_the_device_on_other_failures(self) -> None:
        self.mock_send.return_value = ApnsFailure(reason="TooManyRequests", status_code=429)

        self._send()

        assert self._device_exists()
