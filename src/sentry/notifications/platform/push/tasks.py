"""
Background pushes that keep a phone's notifications in step with the inbox: when inbox items are
read or archived elsewhere, the app removes their notifications.
"""

import logging
from collections.abc import Sequence

from sentry import features
from sentry.models.organization import Organization
from sentry.notifications.models.pushdevice import PushPlatform
from sentry.notifications.platform.push.apns import ApnsDeadToken, ApnsFailure, get_apns_client
from sentry.notifications.services.service import notifications_service
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import notifications_tasks

logger = logging.getLogger(__name__)

INBOX_READ_PUSH_TYPE = "inbox.read"

# Keeps the payload well under APNs' 4 KB limit. Callers send the most recent items, which are the
# ones most likely to still be on the phone; the app checks the rest when it's next opened.
MAX_INBOX_ITEM_IDS_PER_PUSH = 100


def queue_inbox_read_push(
    *, organization: Organization, user_id: int, inbox_item_ids: Sequence[int]
) -> None:
    """Tells the user's phones that these inbox items were read or archived."""
    if not inbox_item_ids or not features.has(
        "organizations:inbox-push-notifications", organization
    ):
        return
    send_inbox_read_pushes.delay(
        user_id=user_id,
        organization_slug=organization.slug,
        inbox_item_ids=list(inbox_item_ids[:MAX_INBOX_ITEM_IDS_PER_PUSH]),
    )


@instrumented_task(
    name="sentry.notifications.platform.push.tasks.send_inbox_read_pushes",
    namespace=notifications_tasks,
    processing_deadline_duration=30,
    silo_mode=SiloMode.CELL,
)
def send_inbox_read_pushes(
    *, user_id: int, organization_slug: str, inbox_item_ids: list[int]
) -> None:
    """
    Queues one push for each of the user's devices, so a slow device can't use up the others'
    deadline.
    """
    if get_apns_client() is None:
        return
    for device in notifications_service.get_push_devices(user_ids=[user_id]):
        if device.platform != PushPlatform.IOS:
            continue
        send_inbox_read_push.delay(
            device_id=device.id,
            user_id=user_id,
            organization_slug=organization_slug,
            inbox_item_ids=inbox_item_ids,
        )


@instrumented_task(
    name="sentry.notifications.platform.push.tasks.send_inbox_read_push",
    namespace=notifications_tasks,
    processing_deadline_duration=30,
    silo_mode=SiloMode.CELL,
)
def send_inbox_read_push(
    *, device_id: int, user_id: int, organization_slug: str, inbox_item_ids: list[int]
) -> None:
    client = get_apns_client()
    if client is None:
        return
    # The token may have moved to another user since this was queued.
    device = notifications_service.get_push_device(device_id=device_id, user_id=user_id)
    if device is None:
        return
    payload = {
        "aps": {"content-available": 1},
        "type": INBOX_READ_PUSH_TYPE,
        "organizationSlug": organization_slug,
        "inboxItemIds": [str(item_id) for item_id in inbox_item_ids],
    }
    match client.send(device=device, payload=payload, background=True):
        case ApnsDeadToken(dead_since=dead_since):
            notifications_service.delete_dead_push_device(
                device_id=device_id, user_id=user_id, dead_since=dead_since
            )
        case ApnsFailure(reason=reason, status_code=status_code):
            # A missed update only leaves notifications on the phone until the app is next opened.
            logger.warning(
                "notifications.push.inbox_read.failed",
                extra={"reason": reason, "status_code": status_code},
            )
