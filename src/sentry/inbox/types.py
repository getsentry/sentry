from __future__ import annotations

import hashlib
from abc import ABC, abstractmethod
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from functools import partial
from random import random
from typing import TYPE_CHECKING, Literal

import meteorjson as orjson
from django.db import router, transaction
from django.utils import timezone

from sentry import features, options
from sentry.constants import ObjectStatus
from sentry.inbox.event_data import InboxEventData
from sentry.inbox.event_retention import cleanup_inbox_item_events
from sentry.inbox.item_retention import cleanup_inbox_items
from sentry.models.organization import Organization
from sentry.notifications.models.inboxitem import InboxItem
from sentry.notifications.models.inboxitemevent import InboxActorType, InboxItemEvent
from sentry.notifications.types import NotificationSettingEnum
from sentry.utils import metrics
from sentry.utils.safe import safe_execute

if TYPE_CHECKING:
    from django.db.models import Model, QuerySet
    from rest_framework.request import Request

    from sentry.inbox.response_types import InboxSubjectResponse
    from sentry.models.project import Project
    from sentry.notifications.platform.threading import ThreadKey
    from sentry.notifications.platform.types import NotificationData, NotificationTarget


@dataclass(frozen=True, kw_only=True)
class InboxActor:
    type: InboxActorType
    id: int | None

    @classmethod
    def user(cls, user_id: int) -> InboxActor:
        return cls(type=InboxActorType.USER, id=user_id)


SYSTEM_ACTOR = InboxActor(type=InboxActorType.SYSTEM, id=None)


def _schedule_item_retention(items: Sequence[InboxItem]) -> None:
    if not options.get("cleanup.inbox-items.enabled"):
        return

    rate = options.get("cleanup.inbox-items.sample-rate")
    for item in items:
        if random() < rate:
            safe_execute(
                cleanup_inbox_items.delay,
                organization_id=item.organization_id,
                user_id=item.user_id,
            )


def _schedule_event_retention(items: Sequence[InboxItem]) -> None:
    if not options.get("cleanup.inbox-events.enabled"):
        return

    rate = options.get("cleanup.inbox-events.sample-rate")
    for item in items:
        if random() < rate:
            safe_execute(cleanup_inbox_item_events.delay, item_id=item.id)


@dataclass(frozen=True, kw_only=True)
class InboxSubject(ABC):
    """Details about a subject, fetched from its source each time inbox items are serialized."""

    id: int
    title: str

    @abstractmethod
    def serialize(self) -> InboxSubjectResponse: ...


class InboxItemType[SubjectT](ABC):
    """Groups activity for the same subject into one inbox item per recipient."""

    subject_type: str

    @abstractmethod
    def get_subject_id(self, subject: SubjectT) -> str:
        """Stable subject ID used to group events."""

    @abstractmethod
    def get_organization_id(self, subject: SubjectT) -> int: ...

    @abstractmethod
    def load_subject(self, *, organization: Organization, subject_id: str) -> SubjectT | None:
        """
        The subject an inbox item is about, by its stable ID, scoped to organization, or None if
        it no longer exists. Notifications are built from it; `get_subjects` is for display.
        """

    @abstractmethod
    def get_subjects(
        self, *, organization: Organization, subject_ids: Sequence[str]
    ) -> Mapping[str, InboxSubject]:
        """Subjects keyed by subject ID, scoped to organization. Omit missing subjects."""

    @abstractmethod
    def get_visible_subjects(
        self, *, request: Request, organization: Organization
    ) -> QuerySet[Model]:
        """Subjects the viewer can access, matched to inbox items by primary key."""

    @abstractmethod
    def get_url(self, *, organization: Organization, subject_id: str) -> str:
        """Subject's inbox URL, independent of recorded inbox items or events."""

    @abstractmethod
    def filter_recipients(self, *, subject: SubjectT, user_ids: Sequence[int]) -> list[int]:
        """The given users who are allowed to see the subject."""

    def get_project(self, subject: SubjectT) -> Project | None:
        """The subject's project, used to pick each recipient's project-specific email address."""
        return None

    @classmethod
    def get_thread_key(cls, *, subject: SubjectT) -> ThreadKey | None:
        """Threads each recipient's email and Slack notifications about the subject, unless None."""
        return None


class InboxNotifier[SubjectT, DataT: InboxEventData](ABC):
    """Builds the email and Slack notification a recipient gets for a new inbox event."""

    @abstractmethod
    def get_notification_data(
        self,
        *,
        subject: SubjectT,
        data: DataT,
        url: str,
        target: NotificationTarget,
    ) -> NotificationData | None:
        """
        `url` links to the event in the recipient's inbox. Return None to skip the recipient,
        such as when what the event points at was deleted after it was recorded.
        """


@dataclass(frozen=True, kw_only=True)
class InboxEventType[SubjectT, DataT: InboxEventData](ABC):
    """Keep event_type stable so retained events can be looked up."""

    event_type: str
    item_type: InboxItemType[SubjectT]
    data_class: type[DataT]
    # Personal notification setting category that controls email and Slack for this event.
    notification_setting: NotificationSettingEnum
    # Without a notifier, recipients see the event in their inbox but get no email or Slack message.
    notifier: InboxNotifier[SubjectT, DataT] | None = None
    recipient: Literal["team", "user"] = "user"

    @abstractmethod
    def get_summary(self, *, data: DataT, actor_name: str | None) -> str:
        """Summary for an event. `actor_name` is None when Sentry is the actor."""

    def get_idempotency_key(self, *, data: DataT) -> str:
        return hashlib.sha256(orjson.dumps(asdict(data), option=orjson.OPT_SORT_KEYS)).hexdigest()

    def get_url(self, *, organization: Organization, subject_id: str, data: DataT) -> str:
        """URL for an event of this type."""
        subject_url = self.item_type.get_url(organization=organization, subject_id=subject_id)
        return data.get_url(subject_url)

    def get_event_url(self, *, organization: Organization, event: InboxItemEvent) -> str:
        """URL for a recorded event, or the subject URL if its payload lacks required fields."""
        subject_id = event.inbox_item.subject_id
        try:
            data = self.data_class.from_payload(event.data)
        except TypeError:
            return self.item_type.get_url(organization=organization, subject_id=subject_id)
        return self.get_url(organization=organization, subject_id=subject_id, data=data)

    def record(
        self,
        *,
        subject: SubjectT,
        data: DataT,
        recipient_user_ids: Iterable[int],
        actor: InboxActor,
    ) -> list[InboxItemEvent]:
        """Return newly created events, with their inbox items attached."""
        recipients = set(recipient_user_ids)
        if actor.type == InboxActorType.USER:
            recipients -= {actor.id}
        if not recipients:
            return []

        organization = Organization.objects.get_from_cache(
            id=self.item_type.get_organization_id(subject)
        )
        if not features.has("organizations:universal-inbox-recording", organization):
            return []

        subject_id = self.item_type.get_subject_id(subject)
        idempotency_key = self.get_idempotency_key(data=data)
        payload = asdict(data)
        tags = {"event_type": self.event_type}
        using = router.db_for_write(InboxItem)
        activity_at = timezone.now()

        with (
            metrics.timer("inbox.record.duration", tags=tags),
            transaction.atomic(using=using),
        ):
            items = InboxItem.objects.bulk_create(
                [
                    InboxItem(
                        organization=organization,
                        user_id=user_id,
                        subject_type=self.item_type.subject_type,
                        subject_id=subject_id,
                        last_activity_at=activity_at,
                        status=ObjectStatus.ACTIVE,
                    )
                    for user_id in sorted(recipients)
                ],
                update_conflicts=True,
                unique_fields=["user_id", "organization", "subject_type", "subject_id"],
                update_fields=["status", "date_updated"],
            )

            # We need to check which events already exist because we update is_archived
            # and last_activity_at if the events are actually new.
            existing_item_ids = set(
                InboxItemEvent.objects.using(using)
                .filter(
                    inbox_item_id__in=[item.id for item in items],
                    type=self.event_type,
                    idempotency_key=idempotency_key,
                )
                .values_list("inbox_item_id", flat=True)
            )
            events = InboxItemEvent.objects.bulk_create(
                [
                    InboxItemEvent(
                        inbox_item=item,
                        type=self.event_type,
                        idempotency_key=idempotency_key,
                        actor_type=actor.type,
                        actor_id=actor.id,
                        data=payload,
                    )
                    for item in items
                    if item.id not in existing_item_ids
                ]
            )
            for event in events:
                event.inbox_item.is_archived = False

            if events:
                # Newly inserted items already have this activity timestamp and archive state.
                InboxItem.objects.filter(
                    organization=organization, id__in=[event.inbox_item_id for event in events]
                ).exclude(last_activity_at=activity_at, is_archived=False).update(
                    last_activity_at=activity_at, is_archived=False
                )

            transaction.on_commit(partial(_schedule_item_retention, items), using=using)
            transaction.on_commit(partial(_schedule_event_retention, items), using=using)
            transaction.on_commit(
                lambda: metrics.incr("inbox.events.processed", amount=len(recipients), tags=tags),
                using=using,
            )
            transaction.on_commit(
                partial(
                    metrics.distribution, "inbox.record.events_created", len(events), tags=tags
                ),
                using=using,
            )
        return events
