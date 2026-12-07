from collections.abc import Collection
from typing import Literal, TypedDict

from django.db.models import F, OuterRef, Q, QuerySet, Subquery, Value
from django.db.models.functions import Coalesce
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
        help_text="Filter by the type of the item's latest event.",
    )
    exclude_event_type = serializers.ListField(
        child=serializers.ChoiceField(choices=tuple(inbox_item_event_type_registry.registrations)),
        required=False,
        help_text="Exclude items whose latest event has one of these types.",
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
            "Filter by whether the item's latest event was addressed to a team (`team`) "
            "or the authenticated user (`user`)."
        ),
    )
    exclude_recipient = serializers.ListField(
        child=serializers.ChoiceField(choices=("team", "user")),
        required=False,
        help_text="Exclude items whose latest event was addressed to one of these recipients.",
    )
    is_read = serializers.ChoiceField(
        choices=("true", "false"),
        required=False,
        help_text="Filter by whether inbox items have been read.",
    )

    def validate(self, attrs: InboxFilters) -> InboxFilters:
        if "subject_id" in attrs and len(attrs.get("subject_type", [])) != 1:
            raise serializers.ValidationError("subject_id requires exactly one subject_type.")
        return attrs


def _types_for_recipients(recipients: Collection[str]) -> set[str]:
    return {
        key
        for key, event_type in inbox_item_event_type_registry.registrations.items()
        if event_type.recipient in recipients
    }


def _filter_by_latest_event(
    items: QuerySet[InboxItem], filters: InboxFilters
) -> QuerySet[InboxItem]:
    event_types = filters.get("event_type")
    recipients = filters.get("recipient")
    excluded_types = set(filters.get("exclude_event_type", []))
    if excluded_recipients := filters.get("exclude_recipient"):
        excluded_types.update(_types_for_recipients(excluded_recipients))
    if not (event_types or recipients or excluded_types):
        return items

    latest_type = Subquery(
        InboxItemEvent.objects.filter(inbox_item_id=OuterRef("pk"))
        .order_by(*InboxItemEvent.LATEST_EVENT_ORDERING)
        .values("type")[:1]
    )
    if event_types or recipients:
        matching_types = set(event_types or inbox_item_event_type_registry.registrations)
        if recipients:
            matching_types.intersection_update(_types_for_recipients(recipients))
        return items.alias(latest_event_type=latest_type).filter(
            latest_event_type__in=matching_types - excluded_types
        )

    # Items without events still pass an exclusion-only filter.
    return items.alias(latest_event_type=Coalesce(latest_type, Value(""))).exclude(
        latest_event_type__in=excluded_types
    )


def filter_inbox_items(items: QuerySet[InboxItem], filters: InboxFilters) -> QuerySet[InboxItem]:
    items = _filter_by_latest_event(items, filters)
    if subject_types := filters.get("subject_type"):
        items = items.filter(subject_type__in=subject_types)
    if excluded_subjects := filters.get("exclude_subject_type"):
        items = items.exclude(subject_type__in=excluded_subjects)
    if "subject_id" in filters:
        items = items.filter(subject_id=filters["subject_id"])
    if "id" in filters:
        items = items.filter(id__in=filters["id"])
    is_read = filters.get("is_read")
    if is_read == "true":
        items = items.exclude(UNREAD_ITEMS)
    elif is_read == "false":
        items = items.filter(UNREAD_ITEMS)
    return items
