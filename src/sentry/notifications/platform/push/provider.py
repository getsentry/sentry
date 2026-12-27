from dataclasses import dataclass
from typing import Any

from sentry.notifications.models.pushdevice import PushPlatform
from sentry.notifications.platform.provider import (
    NotificationProvider,
    NotificationProviderError,
    SendFailure,
    SendFailureStatus,
    SendResult,
    SendSuccessResult,
)
from sentry.notifications.platform.push.apns import (
    ApnsDeadToken,
    ApnsFailure,
    ApnsSuccess,
    get_apns_client,
)
from sentry.notifications.platform.registry import provider_registry
from sentry.notifications.platform.renderer import NotificationRenderer
from sentry.notifications.platform.target import GenericNotificationTarget
from sentry.notifications.platform.threading import ThreadContext
from sentry.notifications.platform.tracking import NotificationLinkDecorator
from sentry.notifications.platform.types import (
    NotificationData,
    NotificationProviderKey,
    NotificationRenderedTemplate,
    NotificationTarget,
    NotificationTargetResourceType,
)
from sentry.notifications.services import notifications_service
from sentry.organizations.services.organization.model import RpcOrganizationSummary
from sentry.utils.strings import truncatechars

# Phones show less than this. With characters of up to four bytes, it also leaves room for the rest
# of the payload within Apple's limit of 4096 bytes.
MAX_TITLE_LENGTH = 150
MAX_BODY_LENGTH = 500


class PushNotificationError(Exception):
    pass


@dataclass(frozen=True)
class PushRenderable:
    title: str
    body: str
    url: str | None
    """The page the app opens when the notification is tapped."""
    collapse_id: str
    """Makes a repeated send replace the notification on the device rather than show it twice."""


class PushRenderer(NotificationRenderer[PushRenderable]):
    decorates_links = True

    @classmethod
    def render[DataT: NotificationData](
        cls,
        *,
        data: DataT,
        rendered_template: NotificationRenderedTemplate,
        link_decorator: NotificationLinkDecorator,
    ) -> PushRenderable:
        push = rendered_template.push
        return PushRenderable(
            title=truncatechars(
                push.title if push else rendered_template.subject_text, MAX_TITLE_LENGTH, "…"
            ),
            body=truncatechars(push.body if push else "", MAX_BODY_LENGTH, "…"),
            url=link_decorator.decorate_url(push.url) if push else None,
            collapse_id=data.notification_uuid,
        )


def _build_payload(renderable: PushRenderable) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "aps": {
            "alert": {"title": renderable.title, "body": renderable.body},
            "sound": "default",
        }
    }
    if renderable.url is not None:
        payload["url"] = renderable.url
    return payload


def _get_inbox_data(target: NotificationTarget) -> dict[str, str]:
    """Lets the app mark the recipient's inbox item as read."""
    specific_data = target.specific_data or {}
    if "inbox_item_id" not in specific_data:
        return {}
    return {
        "inboxItemId": str(specific_data["inbox_item_id"]),
        "organizationSlug": specific_data["organization_slug"],
    }


@provider_registry.register(NotificationProviderKey.PUSH)
class PushNotificationProvider(NotificationProvider[PushRenderable]):
    """
    Sends push notifications to the mobile app. A target is one device: `resource_id` is the ID of
    its PushDevice, never its token, and `specific_data["user_id"]` is the user to notify.
    Inbox notifications also set `inbox_item_id` and `organization_slug` there.
    """

    key = NotificationProviderKey.PUSH
    default_renderer = PushRenderer
    target_class = GenericNotificationTarget
    target_resource_types = [NotificationTargetResourceType.DEVICE]

    @classmethod
    def validate_target(cls, *, target: NotificationTarget) -> None:
        super().validate_target(target=target)
        if not target.resource_id.isdecimal():
            raise NotificationProviderError("A push target's resource_id must be a device ID")
        if not isinstance((target.specific_data or {}).get("user_id"), int):
            raise NotificationProviderError("A push target needs a user_id in its specific_data")

    @classmethod
    def is_available(cls, *, organization: RpcOrganizationSummary | None = None) -> bool:
        return get_apns_client() is not None

    @classmethod
    def send(
        cls,
        *,
        target: NotificationTarget,
        renderable: PushRenderable,
        thread_context: ThreadContext | None = None,
    ) -> SendResult:
        client = get_apns_client()
        if client is None:
            return _halt("APNs credentials aren't configured")

        payload = {**_build_payload(renderable), **_get_inbox_data(target)}

        # The token may have moved to another user since the target was created, so only load it if
        # the device still belongs to the user this notification is for.
        assert target.specific_data is not None
        device_id = int(target.resource_id)
        user_id = target.specific_data["user_id"]
        device = notifications_service.get_push_device(device_id=device_id, user_id=user_id)
        if device is None:
            return _halt("The device was unregistered or belongs to another user")
        if device.platform != PushPlatform.IOS:
            return _halt("The device's platform isn't supported")

        match client.send(device=device, payload=payload, collapse_id=renderable.collapse_id):
            case ApnsSuccess(apns_id=apns_id):
                return SendSuccessResult(
                    # With an ID, the platform would store a thread for later notifications to
                    # reply to, which pushes can't do.
                    provider_message_id=apns_id if thread_context is None else None
                )
            case ApnsDeadToken(dead_since=dead_since):
                notifications_service.delete_dead_push_device(
                    device_id=device_id, user_id=user_id, dead_since=dead_since
                )
                return _halt("The device's token is no longer valid", error_code=410)
            case ApnsFailure(reason=reason, status_code=status_code):
                return SendFailure(
                    status=SendFailureStatus.FAILURE,
                    exception=PushNotificationError(f"APNs request failed: {reason}"),
                    error_code=status_code,
                )


def _halt(message: str, *, error_code: int | None = None) -> SendFailure:
    return SendFailure(
        status=SendFailureStatus.HALT,
        exception=PushNotificationError(message),
        error_code=error_code,
    )
