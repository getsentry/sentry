from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from django.db.models import Exists, OuterRef

from sentry.constants import ObjectStatus
from sentry.notifications.models.inboxitem import InboxItem

if TYPE_CHECKING:
    from sentry.models.group import Group


def merge_issue_inbox_items(source: Group, destination: Group) -> None:
    """Consolidate inbox items by recipient inside the issue merge transaction."""
    source_id, destination_id = str(source.id), str(destination.id)
    issue_items = InboxItem.objects.filter(
        organization_id=source.project.organization_id, subject_type="issue"
    )
    source_rows = issue_items.filter(subject_id=source_id)
    destination_rows = issue_items.filter(
        subject_id=destination_id, user_id__in=source_rows.values("user_id")
    )
    locked_items = list((source_rows | destination_rows).select_for_update().order_by("id"))
    source_items = [item for item in locked_items if item.subject_id == source_id]
    destination_by_user = {
        item.user_id: item for item in locked_items if item.subject_id == destination_id
    }

    discarded_ids = []
    merged_items = []
    for source_item in source_items:
        destination_item = destination_by_user.get(source_item.user_id)
        if destination_item is None:
            continue

        kept_item, discarded_item = destination_item, source_item
        if (
            source_item.status == ObjectStatus.ACTIVE
            and destination_item.status != ObjectStatus.ACTIVE
        ):
            kept_item, discarded_item = source_item, destination_item

        duplicate_events = kept_item.events.filter(
            type=OuterRef("type"), idempotency_key=OuterRef("idempotency_key")
        )
        discarded_item.events.exclude(Exists(duplicate_events)).update(inbox_item=kept_item)

        kept_item.last_read_at = _merged_read_at(kept_item, discarded_item)
        kept_item.last_activity_at = max(
            kept_item.last_activity_at, discarded_item.last_activity_at
        )
        merged_items.append(kept_item)
        discarded_ids.append(discarded_item.id)

    # Each recipient can have only one item for the destination issue.
    issue_items.filter(id__in=discarded_ids).delete()
    InboxItem.objects.bulk_update(merged_items, ["last_read_at", "last_activity_at"])
    source_rows.filter(id__in=[item.id for item in source_items]).update(subject_id=destination_id)


def _merged_read_at(kept_item: InboxItem, discarded_item: InboxItem) -> datetime | None:
    kept_read_at = kept_item.last_read_at
    if kept_read_at is None:
        return None

    kept_item_is_read = kept_read_at >= kept_item.last_activity_at
    if kept_item.status == ObjectStatus.ACTIVE and discarded_item.status != ObjectStatus.ACTIVE:
        if not kept_item_is_read:
            return kept_read_at
        # Events can be newer than the item timestamp used for its unread badge.
        latest_event_at = (
            kept_item.events.order_by("-date_added").values_list("date_added", flat=True).first()
        )
        return max(kept_read_at, discarded_item.last_activity_at, latest_event_at or kept_read_at)

    discarded_read_at = discarded_item.last_read_at
    if discarded_read_at is None:
        return None
    if kept_item_is_read and discarded_read_at >= discarded_item.last_activity_at:
        return max(kept_read_at, discarded_read_at)
    # Both histories share one cutoff. Use the earlier one to preserve unread activity.
    return min(kept_read_at, discarded_read_at)
