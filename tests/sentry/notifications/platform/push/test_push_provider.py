from datetime import timedelta
from typing import Any
from unittest import mock
from urllib.parse import parse_qs, urlsplit

import meteorjson as orjson
import pytest

from sentry.notifications.models.pushdevice import PushDevice
from sentry.notifications.platform.provider import (
    NotificationProviderError,
    SendFailure,
    SendFailureStatus,
    SendSuccessResult,
)
from sentry.notifications.platform.push.apns import (
    APNS_MAX_PAYLOAD_BYTES,
    ApnsDeadToken,
    ApnsFailure,
    ApnsResult,
    ApnsSuccess,
)
from sentry.notifications.platform.push.provider import (
    PushNotificationProvider,
    PushRenderable,
    PushRenderer,
    _build_payload,
)
from sentry.notifications.platform.registry import template_registry
from sentry.notifications.platform.service import NotificationService
from sentry.notifications.platform.target import GenericNotificationTarget
from sentry.notifications.platform.threading import ThreadContext, ThreadKey
from sentry.notifications.platform.tracking import NotificationLink, NotificationLinkDecorator
from sentry.notifications.platform.types import (
    BoldTextBlock,
    NotificationProviderKey,
    NotificationRenderedPush,
    NotificationRenderedTemplate,
    NotificationSource,
    NotificationTargetResourceType,
    ParagraphSection,
    PlainTextBlock,
)
from sentry.silo.base import SiloMode
from sentry.testutils.cases import TestCase
from sentry.testutils.notifications.platform import MockNotification
from sentry.testutils.silo import assume_test_silo_mode


def _render(**template_kwargs: Any) -> PushRenderable:
    data = MockNotification(message="", notification_uuid="uuid-1")
    return PushRenderer.render(
        data=data,
        rendered_template=NotificationRenderedTemplate(
            **{"subject": "Subject", "body": [], **template_kwargs}
        ),
        link_decorator=NotificationLinkDecorator(data=data, provider=NotificationProviderKey.PUSH),
    )


class PushRendererTest(TestCase):
    def test_uses_the_templates_push_text(self) -> None:
        push = NotificationRenderedPush(title="Title", body="Body", url="https://example.com/1")

        assert _render(push=push) == PushRenderable(
            title="Title", body="Body", url="https://example.com/1", collapse_id="uuid-1"
        )

    def test_template_without_push_text_only_has_its_subject(self) -> None:
        renderable = _render(
            subject=[PlainTextBlock(text="New comment on"), BoldTextBlock(text="ISSUE-1")],
            body=[ParagraphSection(blocks=[PlainTextBlock(text="look")])],
        )

        assert renderable == PushRenderable(
            title="New comment on ISSUE-1", body="", url=None, collapse_id="uuid-1"
        )

    def test_long_text_fits_in_the_payload(self) -> None:
        # Four bytes per character.
        push = NotificationRenderedPush(
            title="🐛" * 5000, body="🐛" * 5000, url=f"https://example.com/{'a' * 1000}"
        )

        renderable = _render(push=push)

        assert renderable.title.endswith("🐛…")
        assert renderable.body.endswith("🐛…")
        assert len(orjson.dumps(_build_payload(renderable))) <= APNS_MAX_PAYLOAD_BYTES

    def test_tracks_only_the_link_it_contains(self) -> None:
        source = NotificationSource.ACTIVITY_NOTE
        template_cls = template_registry.get(source)
        data = template_cls.example_data

        with self.options({"system.url-prefix": "https://sentry.io"}):
            renderable, links = NotificationService.render_template(
                data=data, template=template_cls(), provider=PushNotificationProvider
            )

        assert renderable.url is not None
        assert parse_qs(urlsplit(renderable.url).query) == {
            "referrer": [f"{source}-push"],
            "notification_uuid": [data.notification_uuid],
        }
        assert links == {NotificationLink.ISSUE}

    def test_renders_every_template(self) -> None:
        for source, template_cls in template_registry.registrations.items():
            with self.subTest(source=str(source)):
                renderable, _ = NotificationService.render_template(
                    data=template_cls.example_data,
                    template=template_cls(),
                    provider=PushNotificationProvider,
                )
                if not template_cls.hide_from_debugger:
                    assert renderable.title


class PushNotificationProviderTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.device = self.create_push_device(token="abc123")
        self.renderable = PushRenderable(
            title="Title", body="Body", url="https://example.com", collapse_id="uuid-1"
        )
        client_patcher = mock.patch("sentry.notifications.platform.push.provider.get_apns_client")
        self.mock_get_client = client_patcher.start()
        self.addCleanup(client_patcher.stop)
        self.mock_send = self.mock_get_client.return_value.send
        self.mock_send.return_value = ApnsSuccess(apns_id="apns-id-1")

    def _target(self, device: PushDevice | None = None, **kwargs: Any) -> GenericNotificationTarget:
        return GenericNotificationTarget(
            **{
                "provider_key": NotificationProviderKey.PUSH,
                "resource_type": NotificationTargetResourceType.DEVICE,
                "resource_id": str((device or self.device).id),
                "specific_data": {"user_id": self.user.id},
                **kwargs,
            }
        )

    def _send(self, **kwargs: Any) -> SendSuccessResult | SendFailure:
        return PushNotificationProvider.send(
            **{"target": self._target(), "renderable": self.renderable, **kwargs}
        )

    def _device_exists(self, device: PushDevice) -> bool:
        with assume_test_silo_mode(SiloMode.CONTROL):
            return PushDevice.objects.filter(id=device.id).exists()

    def test_validates_target(self) -> None:
        PushNotificationProvider.validate_target(target=self._target())
        invalid: list[dict[str, Any]] = [
            {"resource_id": "a-token"},
            {"specific_data": None},
            {"specific_data": {}},
            {"resource_type": NotificationTargetResourceType.EMAIL},
        ]
        for kwargs in invalid:
            with pytest.raises(NotificationProviderError):
                PushNotificationProvider.validate_target(target=self._target(**kwargs))

    def test_success(self) -> None:
        assert self._send() == SendSuccessResult(provider_message_id="apns-id-1")

        assert self.mock_send.call_count == 1
        kwargs = self.mock_send.call_args.kwargs
        assert kwargs["device"].token == "abc123"
        assert kwargs["collapse_id"] == "uuid-1"
        assert kwargs["payload"] == {
            "aps": {"alert": {"title": "Title", "body": "Body"}, "sound": "default"},
            "url": "https://example.com",
        }

    def test_does_not_start_a_thread(self) -> None:
        thread_context = ThreadContext(
            thread_key=ThreadKey(
                key_type=NotificationSource.ACTIVITY_NOTE, key_data={"group_id": 1}
            ),
            thread=None,
            reply_broadcast=False,
        )

        assert self._send(thread_context=thread_context) == SendSuccessResult()

    def test_device_that_changed_users_since_the_target_was_created(self) -> None:
        target = self._target()
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.device.update(user=self.create_user())

        result = self._send(target=target)

        assert isinstance(result, SendFailure)
        assert result.status == SendFailureStatus.HALT
        assert not self.mock_send.called
        assert self._device_exists(self.device)

    def test_unregistered_device(self) -> None:
        target = self._target()
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.device.delete()

        result = self._send(target=target)

        assert isinstance(result, SendFailure)
        assert result.status == SendFailureStatus.HALT
        assert not self.mock_send.called

    def test_missing_credentials(self) -> None:
        assert PushNotificationProvider.is_available()
        self.mock_get_client.return_value = None

        assert not PushNotificationProvider.is_available()
        result = self._send()

        assert isinstance(result, SendFailure)
        assert result.status == SendFailureStatus.HALT

    def test_deletes_dead_device(self) -> None:
        self.mock_send.return_value = ApnsDeadToken(dead_since=self.device.date_updated)

        result = self._send()

        assert isinstance(result, SendFailure)
        assert result.status == SendFailureStatus.HALT
        assert not self._device_exists(self.device)

    def test_keeps_device_that_registered_after_its_token_died(self) -> None:
        self.mock_send.return_value = ApnsDeadToken(
            dead_since=self.device.date_updated - timedelta(seconds=1)
        )

        self._send()

        assert self._device_exists(self.device)

    def test_other_failures_keep_the_device(self) -> None:
        self.mock_send.return_value = ApnsFailure(reason="BadDeviceToken", status_code=400)

        result = self._send()

        assert isinstance(result, SendFailure)
        assert result.status == SendFailureStatus.FAILURE
        assert result.error_code == 400
        assert str(result.exception) == "APNs request failed: BadDeviceToken"
        assert self._device_exists(self.device)

    def test_one_device_failing_does_not_stop_the_others(self) -> None:
        dead_device = self.create_push_device()
        failing_device = self.create_push_device()

        def send(*, device: Any, **kwargs: Any) -> ApnsResult:
            if device.id == dead_device.id:
                return ApnsDeadToken(dead_since=dead_device.date_updated)
            if device.id == failing_device.id:
                return ApnsFailure(reason="InternalServerError", status_code=500)
            return ApnsSuccess(apns_id=None)

        self.mock_send.side_effect = send
        devices = [dead_device, failing_device, self.device]
        with self.tasks():
            NotificationService(data=MockNotification(message="hello")).notify_async(
                targets=[self._target(device) for device in devices]
            )

        sent_to = [call.kwargs["device"].id for call in self.mock_send.call_args_list]
        assert sent_to == [device.id for device in devices]
        assert [self._device_exists(device) for device in devices] == [False, True, True]
