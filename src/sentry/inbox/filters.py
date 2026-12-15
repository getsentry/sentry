from collections.abc import Collection
from typing import Literal, TypedDict

from django.db.models import Exists, F, OuterRef, Q, QuerySet
from rest_framework import serializers

from sentry.inbox.registry import inbox_item_event_type_registry, inbox_item_type_registry
from sentry.notifications.models.inboxitem import InboxItem
from sentry.notifications.models.inboxitemevent import InboxItemEvent

UNREAD_ITEMS = Q(last_read_at__isnull=True) | Q(last_read_at__lt=F("last_activity_at"))


class InboxFilters(TypedDict, total=False):
    subject_type: list[str]
    exclude_subject_type: list[str]
    subject_id: str
    event_type: list[str]
    exclude_event_type: list[str]
    recipient: list[Literal["team", "user"]]
    exclude_recipient: list[Literal["team", "user"]]
    id: list[int]
    is_read: Literal["true", "false"]
    is_archived: Literal["true", "false"]


class InboxFilterSerializer(serializers.Serializer[InboxFilters]):
    subject_type = serializers.ListField(
        child=serializers.ChoiceField(choices=tuple(inbox_item_type_registry.registrations)),
        required=False,
        help_text="Filter by subject type. Investigations use `notebook`.",
    )
    exclude_subject_type = serializers.ListField(
        child=serializers.ChoiceField(choices=tuple(inbox_item_type_registry.registrations)),
        required=False,
        help_text="Exclude items with any of these subject types.",
    )
    subject_id = serializers.CharField(
        required=False,
        allow_blank=True,
        trim_whitespace=False,
        help_text="Filter by subject ID. Requires exactly one `subject_type`.",
    )
    event_type = serializers.ListField(
        child=serializers.ChoiceField(choices=tuple(inbox_item_event_type_registry.registrations)),
        required=False,
        help_text="Filter by event type.",
    )
    exclude_event_type = serializers.ListField(
        child=serializers.ChoiceField(choices=tuple(inbox_item_event_type_registry.registrations)),
        required=False,
        help_text="Exclude items containing any event of these types.",
    )
    id = serializers.ListField(
        child=serializers.IntegerField(),
        required=False,
        help_text="Filter by inbox item IDs.",
    )
    recipient = serializers.ListField(
        child=serializers.ChoiceField(choices=("team", "user")),
        required=False,
        help_text=(
            "Filter by events addressed to a team (`team`) or the authenticated user (`user`). "
            "When combined with `event_type`, both filters must match the same event."
        ),
    )
    exclude_recipient = serializers.ListField(
        child=serializers.ChoiceField(choices=("team", "user")),
        required=False,
        help_text="Exclude items containing any event addressed to these recipients.",
    )
    is_read = serializers.ChoiceField(
        choices=("true", "false"),
        required=False,
        help_text="Filter by whether inbox items have been read.",
    )
    is_archived = serializers.ChoiceField(
        choices=("true", "false"),
        required=False,
        help_text=(
            "Select archived items (`true`) or active items (`false`). "
            "Defaults to active items, or archived items when unarchiving."
        ),
    )

    def validate(self, attrs: InboxFilters) -> InboxFilters:
        if "subject_id" in attrs and len(attrs.get("subject_type", [])) != 1:
            raise serializers.ValidationError("subject_id requires exactly one subject_type.")
        return attrs


def _has_event(event_types: Collection[str]) -> Exists:
    return Exists(InboxItemEvent.objects.filter(inbox_item_id=OuterRef("pk"), type__in=event_types))


def filter_inbox_items(items: QuerySet[InboxItem], filters: InboxFilters) -> QuerySet[InboxItem]:
    items = items.filter(is_archived=filters.get("is_archived") == "true")
    subject_types = filters.get("subject_type")
    event_types = filters.get("event_type")
    recipients = filters.get("recipient")

    if subject_types:
        items = items.filter(subject_type__in=subject_types)
    if excluded_subjects := filters.get("exclude_subject_type"):
        items = items.exclude(subject_type__in=excluded_subjects)
    if "subject_id" in filters:
        items = items.filter(subject_id=filters["subject_id"])
    if event_types or recipients:
        matching_event_types = event_types or inbox_item_event_type_registry.registrations.keys()
        if recipients:
            matching_event_types = [
                event_type
                for event_type in matching_event_types
                if inbox_item_event_type_registry.get(event_type).recipient in recipients
            ]
        items = items.filter(_has_event(matching_event_types))
    excluded_types = set(filters.get("exclude_event_type", []))
    if excluded_recipients := filters.get("exclude_recipient"):
        excluded_types.update(
            key
            for key, event_type in inbox_item_event_type_registry.registrations.items()
            if event_type.recipient in excluded_recipients
        )
    if excluded_types:
        items = items.exclude(_has_event(excluded_types))
    if "id" in filters:
        items = items.filter(id__in=filters["id"])
    is_read = filters.get("is_read")
    if is_read == "true":
        items = items.exclude(UNREAD_ITEMS)
    elif is_read == "false":
        items = items.filter(UNREAD_ITEMS)
    return items
