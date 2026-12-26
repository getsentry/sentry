from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from threading import Barrier
from typing import Any, Never, assert_type
from unittest.mock import patch
from urllib.parse import urlsplit

import pytest
from django.db import connections, router, transaction
from django.test.utils import CaptureQueriesContext
from openapi_schema_validator import OAS30Validator
from rest_framework.request import Request

from sentry.apidocs.spectacular_ports import resolve_type_hint
from sentry.constants import ObjectStatus
from sentry.inbox.event_data import (
    InboxEventData,
    InboxEventDataResponse,
    IssueMentionedDataResponse,
    NotebookParticipantAddedDataResponse,
)
from sentry.inbox.event_retention import cleanup_inbox_item_events
from sentry.inbox.issue import ISSUE_USER_MENTIONED, IssueMentionedData, IssueMentionedEventType
from sentry.inbox.item_retention import cleanup_inbox_items
from sentry.inbox.registry import inbox_item_event_type_registry, inbox_item_type_registry
from sentry.inbox.response_types import (
    InboxCountResponse,
    InboxItemEventResponse,
    InboxItemResponse,
    InboxSubjectResponse,
)
from sentry.inbox.types import (
    SYSTEM_ACTOR,
    InboxActor,
    InboxEventType,
    InboxItemType,
    InboxSubject,
)
from sentry.issues.comments import create_comment
from sentry.models.group import Group
from sentry.models.organization import Organization
from sentry.notifications.models.inboxitem import InboxItem
from sentry.notifications.models.inboxitemevent import InboxActorType, InboxItemEvent
from sentry.notifications.platform.inbox import create_inbox_items
from sentry.notifications.types import NotificationSettingEnum
from sentry.testutils.cases import TestCase, TransactionTestCase
from sentry.testutils.helpers.datetime import before_now, freeze_time
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.helpers.options import override_options
from sentry.testutils.helpers.task_runner import BurstTaskRunner
from sentry.utils.concurrent import ContextPropagatingThreadPoolExecutor
from sentry.utils.query import bulk_delete_objects


class StubItemType[SubjectT](InboxItemType[SubjectT]):
    def __init__(self, subject_type: str) -> None:
        self.subject_type = subject_type

    def get_subject_id(self, subject: SubjectT) -> str:
        raise NotImplementedError

    def get_organization_id(self, subject: SubjectT) -> int:
        raise NotImplementedError

    def load_subject(self, *, organization: Organization, subject_id: str) -> SubjectT | None:
        raise NotImplementedError

    def get_subjects(
        self, *, organization: Organization, subject_ids: Sequence[str]
    ) -> Mapping[str, InboxSubject]:
        raise NotImplementedError

    def get_visible_subjects(self, *, request: Request, organization: Organization) -> Never:
        raise NotImplementedError

    def get_url(self, *, organization: Organization, subject_id: str) -> str:
        raise NotImplementedError

    def filter_recipients(self, *, subject: SubjectT, user_ids: Sequence[int]) -> list[int]:
        return list(user_ids)


@dataclass(frozen=True, kw_only=True)
class StubEventType[SubjectT, DataT: InboxEventData](InboxEventType[SubjectT, DataT]):
    def get_summary(self, *, data: DataT, actor_name: str | None) -> str:
        return "Test event"


@dataclass(frozen=True, kw_only=True)
class SubjectReference:
    organization_id: int
    subject_id: str


class ReferenceItemType(StubItemType[SubjectReference]):
    def get_subject_id(self, subject: SubjectReference) -> str:
        return subject.subject_id

    def get_organization_id(self, subject: SubjectReference) -> int:
        return subject.organization_id


@dataclass(frozen=True, kw_only=True)
class MentionedData(InboxEventData):
    comment_id: int

    def serialize(self) -> IssueMentionedDataResponse:
        return {"commentId": str(self.comment_id)}


@dataclass(frozen=True, kw_only=True)
class StructuredData(InboxEventData):
    details: dict[str, Any]

    def serialize(self) -> InboxEventDataResponse:
        raise NotImplementedError


@dataclass(frozen=True, kw_only=True)
class EmptyData(InboxEventData):
    def serialize(self) -> NotebookParticipantAddedDataResponse:
        return {}


def test_data_from_payload_ignores_unknown_keys() -> None:
    assert MentionedData.from_payload({"comment_id": 123, "summary": "Old wording"}) == (
        MentionedData(comment_id=123)
    )


def test_data_from_payload_requires_fields() -> None:
    with pytest.raises(TypeError):
        MentionedData.from_payload({})


def test_idempotency_key_uses_only_event_data() -> None:
    data = IssueMentionedData(comment_id=123)
    key = ISSUE_USER_MENTIONED.get_idempotency_key(data=data)

    event_type = replace(ISSUE_USER_MENTIONED, recipient="team")
    assert key == event_type.get_idempotency_key(data=data)
    assert key != ISSUE_USER_MENTIONED.get_idempotency_key(data=replace(data, comment_id=456))


def test_idempotency_key_sorts_nested_data() -> None:
    event_type = StubEventType(
        event_type="test.structured",
        item_type=StubItemType[Group]("test.issue"),
        data_class=StructuredData,
        notification_setting=NotificationSettingEnum.INBOX_MENTIONS,
    )
    first = StructuredData(
        details={"a": 1, "b": {"c": 2, "d": 3}},
    )
    second = replace(first, details={"b": {"d": 3, "c": 2}, "a": 1})

    assert event_type.get_idempotency_key(data=first) == event_type.get_idempotency_key(data=second)


@dataclass(frozen=True, kw_only=True)
class LinkedMentionData(MentionedData):
    def get_url(self, subject_url: str) -> str:
        return urlsplit(subject_url)._replace(fragment=f"comment-{self.comment_id}").geturl()


class LinkedItemType(StubItemType[SubjectReference]):
    def get_url(self, *, organization: Organization, subject_id: str) -> str:
        return f"https://sentry.example/subjects/{subject_id}/"


def test_event_url() -> None:
    organization = Organization(id=1, slug="org-slug")
    item_type = LinkedItemType("test.reference")
    plain = StubEventType(
        event_type="test.reference.mentioned",
        item_type=item_type,
        data_class=MentionedData,
        notification_setting=NotificationSettingEnum.INBOX_MENTIONS,
    )
    linked = StubEventType(
        event_type="test.reference.linked",
        item_type=item_type,
        data_class=LinkedMentionData,
        notification_setting=NotificationSettingEnum.INBOX_MENTIONS,
    )

    assert (
        plain.get_url(organization=organization, subject_id="1", data=MentionedData(comment_id=123))
        == "https://sentry.example/subjects/1/"
    )
    assert (
        linked.get_url(
            organization=organization, subject_id="1", data=LinkedMentionData(comment_id=123)
        )
        == "https://sentry.example/subjects/1/#comment-123"
    )


@pytest.mark.parametrize(
    "response_type", [InboxItemResponse, InboxItemEventResponse, InboxCountResponse]
)
def test_response_types_support_openapi(response_type: type) -> None:
    OAS30Validator.check_schema(resolve_type_hint(response_type))


def test_subject_response_schema() -> None:
    schema = resolve_type_hint(InboxSubjectResponse)
    assert all(
        {"id", "type", "title", "metadata"} <= set(variant["required"])
        for variant in schema["anyOf"]
    )

    validator = OAS30Validator(schema)
    metadata = {
        "shortId": "WEB-1",
        "status": "unresolved",
        "project": {"id": "2", "slug": "web"},
    }
    issue = {
        "id": "1",
        "type": "issue",
        "title": "Issue",
        "metadata": metadata,
    }
    notebook = {"id": "1", "type": "notebook", "title": "Notebook", "metadata": {}}

    assert validator.is_valid(issue)
    assert validator.is_valid(notebook)
    assert not validator.is_valid({**issue, "metadata": {}})
    assert not validator.is_valid({**notebook, "type": "unknown"})
    assert not validator.is_valid({**issue, "title": None})
    assert not validator.is_valid({**issue, "metadata": {"shortId": "WEB-1", "status": "resolved"}})
    assert not validator.is_valid({**issue, "metadata": {**metadata, "shortId": None}})
    assert not validator.is_valid({**issue, "metadata": {**metadata, "status": "invalid"}})
    assert not validator.is_valid({**notebook, "metadata": issue["metadata"]})


@patch.dict(inbox_item_type_registry.registrations, clear=True)
@patch.dict(inbox_item_event_type_registry.registrations, clear=True)
def test_register_types() -> None:
    issue_type = StubItemType[Group]("test.issue")
    reference_type = StubItemType[SubjectReference]("test.reference")
    issue_event = StubEventType(
        event_type="test.issue.user_mentioned",
        item_type=issue_type,
        data_class=MentionedData,
        notification_setting=NotificationSettingEnum.INBOX_MENTIONS,
    )
    reference_event = StubEventType(
        event_type="test.reference.mentioned",
        item_type=reference_type,
        data_class=MentionedData,
        notification_setting=NotificationSettingEnum.INBOX_MENTIONS,
    )
    assert_type(issue_event, StubEventType[Group, MentionedData])
    assert_type(reference_event, StubEventType[SubjectReference, MentionedData])
    data = issue_event.data_class(comment_id=123)
    assert_type(data, MentionedData)

    inbox_item_type_registry.register(issue_type.subject_type)(issue_type)
    inbox_item_type_registry.register(reference_type.subject_type)(reference_type)
    inbox_item_event_type_registry.register(issue_event.event_type)(issue_event)
    inbox_item_event_type_registry.register(reference_event.event_type)(reference_event)

    assert inbox_item_type_registry.get(issue_type.subject_type) is issue_type
    assert inbox_item_type_registry.get(reference_type.subject_type) is reference_type
    assert inbox_item_event_type_registry.get(issue_event.event_type) is issue_event
    assert inbox_item_event_type_registry.get(reference_event.event_type) is reference_event


def test_registered_event_notification_settings() -> None:
    assert {
        event_type: registered.notification_setting
        for event_type, registered in inbox_item_event_type_registry.registrations.items()
    } == {
        "issue.user_assigned": NotificationSettingEnum.INBOX_ASSIGNMENTS,
        "issue.team_assigned": NotificationSettingEnum.INBOX_TEAM_ASSIGNMENTS,
        "issue.user_mentioned": NotificationSettingEnum.INBOX_MENTIONS,
        "issue.team_mentioned": NotificationSettingEnum.INBOX_MENTIONS,
        "issue.pr_ready_for_review": NotificationSettingEnum.INBOX_PULL_REQUESTS_READY,
        "issue.user_pr_ready_for_review": NotificationSettingEnum.INBOX_PULL_REQUESTS_READY,
        "issue.team_pr_ready_for_review": NotificationSettingEnum.INBOX_PULL_REQUESTS_READY,
        "notebook.completed": NotificationSettingEnum.INBOX_INVESTIGATIONS,
        "notebook.user_mentioned": NotificationSettingEnum.INBOX_MENTIONS,
        "notebook.team_mentioned": NotificationSettingEnum.INBOX_MENTIONS,
        "notebook.participant_added": NotificationSettingEnum.INBOX_INVESTIGATIONS,
    }


def test_actor() -> None:
    assert InboxActor.user(123) == InboxActor(type=InboxActorType.USER, id=123)
    assert SYSTEM_ACTOR == InboxActor(type=InboxActorType.SYSTEM, id=None)


class InboxEventRetentionTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(self.options({"cleanup.inbox-events.enabled": True}))

    def _cleanup(self, item: InboxItem) -> None:
        with BurstTaskRunner() as drain:
            cleanup_inbox_item_events(item_id=item.id)
            drain()

    def test_disabled_cleanup_preserves_events(self) -> None:
        item = self.create_inbox_item()
        for _ in range(3):
            self.create_inbox_item_event(item)
        with (
            self.options({"cleanup.inbox-events.enabled": False}),
            patch("sentry.inbox.event_retention.MAX_EVENTS_PER_ITEM", 1),
            patch.object(cleanup_inbox_item_events, "delay") as enqueue,
        ):
            cleanup_inbox_item_events(item_id=item.id)
        enqueue.assert_not_called()
        assert item.events.count() == 3

    def test_event_limits_and_timestamp_ties(self) -> None:
        timestamp = before_now(days=365)
        for event_count in [99, 100, 103]:
            item = self.create_inbox_item(subject_id=str(event_count), last_activity_at=timestamp)
            events = [self.create_inbox_item_event(item) for _ in range(event_count)]
            item.events.update(date_added=timestamp)
            self._cleanup(item)
            assert list(item.events.order_by("id").values_list("id", flat=True)) == [
                event.id for event in events[-100:]
            ]

    def test_under_limit_only_reads_events(self) -> None:
        item = self.create_inbox_item()
        self.create_inbox_item_event(item)
        with (
            patch.object(cleanup_inbox_item_events, "delay") as enqueue,
            self.assertNumQueries(1),
        ):
            cleanup_inbox_item_events(item_id=item.id)
        enqueue.assert_not_called()
        assert item.events.count() == 1

    def test_event_retention_uses_timestamp_before_id(self) -> None:
        item = self.create_inbox_item()
        recent = self.create_inbox_item_event(item)
        older = self.create_inbox_item_event(item)
        item.events.filter(id=older.id).update(date_added=before_now(days=1))

        with patch("sentry.inbox.event_retention.MAX_EVENTS_PER_ITEM", 1):
            self._cleanup(item)

        assert item.events.get().id == recent.id

    def test_missing_item_is_ignored(self) -> None:
        with patch.object(cleanup_inbox_item_events, "delay") as enqueue:
            cleanup_inbox_item_events(item_id=0)
        enqueue.assert_not_called()

    def test_cleanup_is_scoped_to_the_item(self) -> None:
        item = self.create_inbox_item()
        other_user = self.create_inbox_item(user=self.create_user())
        other_org = self.create_inbox_item(organization=self.create_organization())
        for inbox_item in [item, other_user, other_org]:
            for _ in range(3):
                self.create_inbox_item_event(inbox_item)
        with patch("sentry.inbox.event_retention.MAX_EVENTS_PER_ITEM", 1):
            self._cleanup(item)
        assert item.events.count() == 1
        assert other_user.events.count() == 3
        assert other_org.events.count() == 3
        assert InboxItem.objects.count() == 3

    def test_event_cleanup_continues_in_batches(self) -> None:
        item = self.create_inbox_item()
        events = [self.create_inbox_item_event(item) for _ in range(7)]
        with (
            patch("sentry.inbox.event_retention.MAX_EVENTS_PER_ITEM", 2),
            patch("sentry.inbox.event_retention.DELETE_BATCH_SIZE", 2),
            BurstTaskRunner() as drain,
        ):
            cleanup_inbox_item_events(item_id=item.id)
            assert item.events.count() == 5
            assert len(drain.queue) == 1
            drain()
        assert list(item.events.order_by("id").values_list("id", flat=True)) == [
            event.id for event in events[-2:]
        ]

    @with_feature(
        {"organizations:universal-inbox-recording": True, "organizations:universal-inbox": False}
    )
    @override_options({"cleanup.inbox-events.sample-rate": 1.0})
    def test_sampled_write_trims_events_with_ui_disabled(self) -> None:
        item = self.create_inbox_item(subject_id=str(self.group.id))
        self.create_inbox_item_event(item)
        with (
            patch("sentry.inbox.event_retention.MAX_EVENTS_PER_ITEM", 1),
            BurstTaskRunner() as drain,
        ):
            ISSUE_USER_MENTIONED.record(
                subject=self.group,
                data=IssueMentionedData(comment_id=123),
                recipient_user_ids=[self.user.id],
                actor=SYSTEM_ACTOR,
            )
            drain()
        assert item.events.get().data["comment_id"] == 123

    def test_concurrent_recording_can_leave_overflow_until_next_sweep(self) -> None:
        item = self.create_inbox_item()
        events = [self.create_inbox_item_event(item) for _ in range(3)]

        def record_before_delete(**kwargs: Any) -> bool:
            self.create_inbox_item_event(item)
            return bulk_delete_objects(**kwargs)

        with patch("sentry.inbox.event_retention.MAX_EVENTS_PER_ITEM", 1):
            with patch(
                "sentry.inbox.event_retention.bulk_delete_objects", side_effect=record_before_delete
            ):
                cleanup_inbox_item_events(item_id=item.id)
            assert item.events.count() == 2
            assert item.events.filter(id=events[-1].id).exists()
            self._cleanup(item)
        assert item.events.count() == 1
        assert not item.events.filter(id__in=[event.id for event in events]).exists()


class InboxItemRetentionTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(self.options({"cleanup.inbox-items.enabled": True}))

    def test_cleanup_trims_only_the_target_inbox_in_batches(self) -> None:
        timestamp = before_now(days=1)
        overflow = self.create_inbox_item(
            subject_id="overflow", last_activity_at=timestamp, is_archived=True
        )
        newest = self.create_inbox_item(subject_id="newest", last_activity_at=timestamp)
        oldest = self.create_inbox_item(subject_id="oldest", last_activity_at=before_now(days=2))
        event = self.create_inbox_item_event(overflow)
        other_user = self.create_inbox_item(user=self.create_user())
        other_org = self.create_inbox_item(organization=self.create_organization())
        pending = self.create_inbox_item(subject_id="pending", status=ObjectStatus.PENDING_DELETION)

        with (
            patch("sentry.inbox.item_retention.MAX_ITEMS_PER_INBOX", 1),
            patch("sentry.inbox.item_retention.ITEM_BATCH_SIZE", 1),
            BurstTaskRunner() as drain,
        ):
            cleanup_inbox_items(organization_id=self.organization.id, user_id=self.user.id)
            assert InboxItem.objects.filter(id=oldest.id).exists()
            drain()

        assert set(InboxItem.objects.values_list("id", flat=True)) == {
            newest.id,
            other_user.id,
            other_org.id,
            pending.id,
        }
        assert not InboxItemEvent.objects.filter(id=event.id).exists()

    @override_options({"cleanup.inbox-items.enabled": False})
    def test_disabled_cleanup_preserves_items(self) -> None:
        old = self.create_inbox_item(subject_id="old", last_activity_at=before_now(days=1))
        self.create_inbox_item(subject_id="recent")
        with patch("sentry.inbox.item_retention.MAX_ITEMS_PER_INBOX", 1):
            cleanup_inbox_items(organization_id=self.organization.id, user_id=self.user.id)
        assert InboxItem.objects.filter(id=old.id).exists()

    def test_candidate_with_new_activity_is_preserved(self) -> None:
        old = self.create_inbox_item(subject_id="old", last_activity_at=before_now(days=1))
        self.create_inbox_item(subject_id="recent")
        queryset_type = type(InboxItem.objects.all())
        select_for_update = queryset_type.select_for_update

        def record_new_activity(queryset: Any, **kwargs: Any) -> Any:
            old.update(last_activity_at=before_now(days=-1))
            return select_for_update(queryset, **kwargs)

        with (
            patch.object(
                queryset_type, "select_for_update", autospec=True, side_effect=record_new_activity
            ),
            patch("sentry.inbox.item_retention.MAX_ITEMS_PER_INBOX", 1),
        ):
            cleanup_inbox_items(organization_id=self.organization.id, user_id=self.user.id)

        assert InboxItem.objects.filter(id=old.id, status=ObjectStatus.ACTIVE).exists()


class InboxItemRetentionConcurrencyTest(TransactionTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(self.options({"cleanup.inbox-items.enabled": True}))

    def test_skips_locked_item(self) -> None:
        old = self.create_inbox_item(subject_id="old", last_activity_at=before_now(days=1))
        event = self.create_inbox_item_event(old)
        self.create_inbox_item(subject_id="recent")
        organization_id, user_id = self.organization.id, self.user.id

        def run_cleanup() -> None:
            try:
                cleanup_inbox_items(organization_id=organization_id, user_id=user_id)
            finally:
                connections.close_all()

        with (
            patch("sentry.inbox.item_retention.MAX_ITEMS_PER_INBOX", 1),
            transaction.atomic(using=router.db_for_write(InboxItem)),
            ContextPropagatingThreadPoolExecutor(max_workers=1) as executor,
        ):
            InboxItem.objects.select_for_update().get(id=old.id)
            executor.submit(run_cleanup).result(timeout=20)

        assert InboxItem.objects.filter(id=old.id).exists()
        assert InboxItemEvent.objects.filter(id=event.id).exists()


@with_feature("organizations:universal-inbox-recording")
class RecordTest(TestCase):
    @override_options(
        {"cleanup.inbox-events.enabled": True, "cleanup.inbox-events.sample-rate": 0.5}
    )
    def test_retention_samples_each_recipient_after_commit(self) -> None:
        group = self.group
        other = self.create_user()
        self.create_member(user=other, organization=self.organization)
        first, second = sorted([self.user.id, other.id])
        with (
            patch("sentry.inbox.types.random", side_effect=[0.1, 0.9]),
            patch.object(cleanup_inbox_item_events, "delay") as enqueue,
        ):
            with transaction.atomic(using=router.db_for_write(InboxItem)):
                ISSUE_USER_MENTIONED.record(
                    subject=group,
                    data=IssueMentionedData(comment_id=123),
                    recipient_user_ids=[first, second],
                    actor=SYSTEM_ACTOR,
                )
                enqueue.assert_not_called()

        enqueue.assert_called_once_with(item_id=InboxItem.objects.get(user_id=first).id)

    @override_options({"cleanup.inbox-items.enabled": True, "cleanup.inbox-items.sample-rate": 0.5})
    def test_item_retention_samples_each_recipient_after_commit(self) -> None:
        group = self.group
        other = self.create_user()
        self.create_member(user=other, organization=self.organization)
        actor = self.create_user()
        self.create_member(user=actor, organization=self.organization)
        with (
            patch("sentry.inbox.types.random", side_effect=[0.1, 0.9]),
            patch.object(cleanup_inbox_items, "delay") as enqueue,
        ):
            with transaction.atomic(using=router.db_for_write(InboxItem)):
                create_comment(
                    group=group,
                    user=actor,
                    data={
                        "text": "Please take a look",
                        "mentions": [
                            {"id": self.user.id, "actor_type": "User"},
                            {"id": other.id, "actor_type": "User"},
                        ],
                    },
                    source="web",
                )
                enqueue.assert_not_called()

        enqueue.assert_called_once_with(
            organization_id=self.organization.id, user_id=min(self.user.id, other.id)
        )

    @override_options(
        {
            "cleanup.inbox-items.enabled": True,
            "cleanup.inbox-items.sample-rate": 1.0,
            "cleanup.inbox-events.enabled": True,
            "cleanup.inbox-events.sample-rate": 1.0,
        }
    )
    def test_rolled_back_write_does_not_enqueue_cleanup(self) -> None:
        group, user = self.group, self.user
        with (
            patch.object(cleanup_inbox_items, "delay") as enqueue_items,
            patch.object(cleanup_inbox_item_events, "delay") as enqueue_events,
            pytest.raises(RuntimeError, match="rollback"),
            transaction.atomic(using=router.db_for_write(InboxItem)),
        ):
            ISSUE_USER_MENTIONED.record(
                subject=group,
                data=IssueMentionedData(comment_id=123),
                recipient_user_ids=[user.id],
                actor=SYSTEM_ACTOR,
            )
            raise RuntimeError("rollback")

        enqueue_items.assert_not_called()
        enqueue_events.assert_not_called()

    def test_user_actor_and_multiple_recipients(self) -> None:
        actor = self.create_user()
        other = self.create_user()

        with patch("sentry.inbox.types.metrics") as metrics_mock:
            recorded = ISSUE_USER_MENTIONED.record(
                subject=self.group,
                data=IssueMentionedData(comment_id=123),
                recipient_user_ids=iter([actor.id, self.user.id, other.id, self.user.id]),
                actor=InboxActor.user(actor.id),
            )

        items = list(InboxItem.objects.order_by("user_id"))
        assert [item.user_id for item in items] == sorted([self.user.id, other.id])
        assert items[0].last_activity_at == items[1].last_activity_at
        assert sorted((event.inbox_item_id, event.id) for event in recorded) == sorted(
            (item.id, item.events.get().id) for item in items
        )
        with self.assertNumQueries(0):
            assert {event.inbox_item.user_id for event in recorded} == {self.user.id, other.id}
        for item in items:
            event = item.events.get()
            assert item.subject_id == str(self.group.id)
            assert item.subject_type == "issue"
            assert item.organization_id == self.organization.id
            assert item.last_activity_at <= event.date_added
            assert item.last_read_at is None
            assert event.actor_type == InboxActorType.USER
            assert event.actor_id == actor.id
            assert event.type == "issue.user_mentioned"
            assert event.data == {"comment_id": 123}
        metrics_mock.incr.assert_any_call(
            "inbox.events.processed", amount=2, tags={"event_type": "issue.user_mentioned"}
        )

    def test_no_other_recipients(self) -> None:
        group = self.group
        for recipients in ([], [123, 123]):
            with self.assertNumQueries(0):
                recorded = ISSUE_USER_MENTIONED.record(
                    subject=group,
                    data=IssueMentionedData(comment_id=123),
                    recipient_user_ids=recipients,
                    actor=InboxActor.user(123),
                )
            assert recorded == []

    def test_recording_flag(self) -> None:
        for recording, ui in [(False, False), (False, True), (True, False), (True, True)]:
            group = self.create_group(project=self.project)
            with (
                self.subTest(recording=recording, ui=ui),
                self.feature(
                    {
                        "organizations:universal-inbox-recording": recording,
                        "organizations:universal-inbox": ui,
                    }
                ),
            ):
                ISSUE_USER_MENTIONED.record(
                    subject=group,
                    data=IssueMentionedData(comment_id=123),
                    recipient_user_ids=[self.user.id],
                    actor=SYSTEM_ACTOR,
                )

                assert InboxItem.objects.filter(subject_id=str(group.id)).count() == int(recording)
                assert InboxItemEvent.objects.filter(
                    inbox_item__subject_id=str(group.id)
                ).count() == int(recording)

    def test_record_after_ui_rollback(self) -> None:
        with self.feature("organizations:universal-inbox"):
            ISSUE_USER_MENTIONED.record(
                subject=self.group,
                data=IssueMentionedData(comment_id=123),
                recipient_user_ids=[self.user.id],
                actor=SYSTEM_ACTOR,
            )
        with self.feature({"organizations:universal-inbox": False}):
            ISSUE_USER_MENTIONED.record(
                subject=self.group,
                data=IssueMentionedData(comment_id=456),
                recipient_user_ids=[self.user.id],
                actor=SYSTEM_ACTOR,
            )

        assert InboxItem.objects.count() == 1
        assert list(InboxItemEvent.objects.order_by("id").values_list("data", flat=True)) == [
            {"comment_id": 123},
            {"comment_id": 456},
        ]

    def test_recording_disabled_preserves_existing_item(self) -> None:
        item = self.create_inbox_item(
            subject_id=str(self.group.id),
            last_activity_at=before_now(days=1),
            status=ObjectStatus.PENDING_DELETION,
        )
        activity_at, updated_at = item.last_activity_at, item.date_updated

        with self.feature({"organizations:universal-inbox-recording": False}):
            ISSUE_USER_MENTIONED.record(
                subject=self.group,
                data=IssueMentionedData(comment_id=123),
                recipient_user_ids=[self.user.id],
                actor=SYSTEM_ACTOR,
            )

        item.refresh_from_db()
        assert item.last_activity_at == activity_at
        assert item.date_updated == updated_at
        assert item.status == ObjectStatus.PENDING_DELETION
        assert not item.events.exists()

    def test_value_object_subject(self) -> None:
        item_type = ReferenceItemType("test.reference")
        event_type = StubEventType(
            event_type="test.reference.updated",
            item_type=item_type,
            data_class=EmptyData,
            notification_setting=NotificationSettingEnum.INBOX_MENTIONS,
        )

        event_type.record(
            subject=SubjectReference(organization_id=self.organization.id, subject_id="period-1"),
            data=EmptyData(),
            recipient_user_ids=[self.user.id],
            actor=SYSTEM_ACTOR,
        )

        item = InboxItem.objects.get()
        assert item.organization_id == self.organization.id
        assert item.subject_type == "test.reference"
        assert item.subject_id == "period-1"
        assert item.events.get().data == {}

    def test_existing_item_and_system_actor(self) -> None:
        read_at = before_now(days=1)
        item = self.create_inbox_item(
            subject_id=str(self.group.id),
            last_read_at=read_at,
            last_activity_at=before_now(days=2),
            status=ObjectStatus.PENDING_DELETION,
            is_archived=True,
        )
        previous = self.create_inbox_item_event(item, data={})
        foreign = self.create_inbox_item(
            organization=self.create_organization(), subject_id=str(self.group.id)
        )
        foreign_updated_at = foreign.date_updated

        with patch("sentry.inbox.types.metrics") as metrics_mock:
            [recorded] = ISSUE_USER_MENTIONED.record(
                subject=self.group,
                data=IssueMentionedData(comment_id=123),
                recipient_user_ids=[self.user.id],
                actor=SYSTEM_ACTOR,
            )

        item.refresh_from_db()
        foreign.refresh_from_db()
        event = item.events.exclude(id=previous.id).get()
        assert recorded.id == event.id
        assert recorded.date_added == event.date_added
        assert recorded.date_updated == event.date_updated
        assert not recorded.inbox_item.is_archived
        assert InboxItem.objects.count() == 2
        assert item.events.count() == 2
        assert item.last_read_at == read_at
        assert item.last_activity_at > read_at
        assert item.status == ObjectStatus.ACTIVE
        assert not item.is_archived
        assert foreign.date_updated == foreign_updated_at
        assert not foreign.events.exists()
        assert event.actor_type == InboxActorType.SYSTEM
        assert event.actor_id is None
        metrics_mock.incr.assert_any_call(
            "inbox.events.processed", amount=1, tags={"event_type": "issue.user_mentioned"}
        )

    def test_event_failure_rolls_back_item(self) -> None:
        with (
            patch(
                "sentry.inbox.types.InboxItemEvent.objects.bulk_create",
                side_effect=RuntimeError("write failed"),
            ),
            pytest.raises(RuntimeError, match="write failed"),
        ):
            ISSUE_USER_MENTIONED.record(
                subject=self.group,
                data=IssueMentionedData(comment_id=123),
                recipient_user_ids=[self.user.id],
                actor=SYSTEM_ACTOR,
            )

        assert not InboxItem.objects.exists()
        assert not InboxItemEvent.objects.exists()

    def test_event_failure_rolls_back_existing_item(self) -> None:
        read_at = before_now(days=1)
        item = self.create_inbox_item(
            subject_id=str(self.group.id),
            last_read_at=read_at,
            last_activity_at=before_now(days=2),
            status=ObjectStatus.PENDING_DELETION,
        )
        activity_at, updated_at = item.last_activity_at, item.date_updated

        with (
            patch(
                "sentry.inbox.types.InboxItemEvent.objects.bulk_create",
                side_effect=RuntimeError("write failed"),
            ),
            pytest.raises(RuntimeError, match="write failed"),
        ):
            ISSUE_USER_MENTIONED.record(
                subject=self.group,
                data=IssueMentionedData(comment_id=123),
                recipient_user_ids=[self.user.id],
                actor=SYSTEM_ACTOR,
            )

        item.refresh_from_db()
        assert InboxItem.objects.count() == 1
        assert item.status == ObjectStatus.PENDING_DELETION
        assert item.last_read_at == read_at
        assert item.last_activity_at == activity_at
        assert item.date_updated == updated_at
        assert not InboxItemEvent.objects.exists()

    @override_options({"cleanup.inbox-items.enabled": False, "cleanup.inbox-events.enabled": False})
    def test_record_query_count_is_constant(self) -> None:
        group = self.group
        connection = connections[router.db_for_write(InboxItem)]
        for count in (1, 100):
            with CaptureQueriesContext(connection) as queries:
                recorded = ISSUE_USER_MENTIONED.record(
                    subject=group,
                    data=IssueMentionedData(comment_id=count),
                    recipient_user_ids=range(1, count + 1),
                    actor=SYSTEM_ACTOR,
                )
            assert len(recorded) == count
            assert [
                query["sql"].split()[0]
                for query in queries
                if not query["sql"].startswith(("SAVEPOINT", "RELEASE SAVEPOINT"))
            ] == ["INSERT", "SELECT", "INSERT", "UPDATE"]

    def test_activity_timestamp_uses_recording_time(self) -> None:
        item = self.create_inbox_item(
            subject_id=str(self.group.id), last_activity_at=before_now(days=-1)
        )
        activity_at = before_now(seconds=1)
        with freeze_time(activity_at):
            ISSUE_USER_MENTIONED.record(
                subject=self.group,
                data=IssueMentionedData(comment_id=123),
                recipient_user_ids=[self.user.id],
                actor=SYSTEM_ACTOR,
            )

        item.refresh_from_db()
        assert item.last_activity_at == activity_at

    def test_duplicate_preserves_event_and_last_activity(self) -> None:
        data = IssueMentionedData(comment_id=123)
        with freeze_time(before_now(minutes=1)):
            ISSUE_USER_MENTIONED.record(
                subject=self.group,
                data=data,
                recipient_user_ids=[self.user.id],
                actor=SYSTEM_ACTOR,
            )
        item = InboxItem.objects.get()
        read_at = item.last_activity_at
        item.update(status=ObjectStatus.PENDING_DELETION, is_archived=True, last_read_at=read_at)
        before_event = InboxItemEvent.objects.values().get()
        other_actor = self.create_user()

        recorded = ISSUE_USER_MENTIONED.record(
            subject=self.group,
            data=data,
            recipient_user_ids=[self.user.id],
            actor=InboxActor.user(other_actor.id),
        )

        assert recorded == []
        item.refresh_from_db()
        assert item.status == ObjectStatus.ACTIVE
        assert item.is_archived
        assert item.last_read_at == read_at
        assert item.last_activity_at == read_at
        assert InboxItemEvent.objects.values().get() == before_event

    def test_custom_event_type_controls_idempotency(self) -> None:
        class CommentEventType(IssueMentionedEventType):
            def get_idempotency_key(self, *, data: IssueMentionedData) -> str:
                return str(data.comment_id)

        event_type = CommentEventType(
            event_type="test.comment",
            item_type=ISSUE_USER_MENTIONED.item_type,
            data_class=IssueMentionedData,
            notification_setting=NotificationSettingEnum.INBOX_MENTIONS,
        )
        event_type.record(
            subject=self.group,
            data=IssueMentionedData(comment_id=123),
            recipient_user_ids=[self.user.id],
            actor=SYSTEM_ACTOR,
        )

        assert InboxItemEvent.objects.get().idempotency_key == "123"

    def test_key_is_scoped_to_event_type_and_subject(self) -> None:
        other_event_type = replace(ISSUE_USER_MENTIONED, event_type="test.issue.mentioned")
        other_group = self.create_group(project=self.project)
        data = IssueMentionedData(comment_id=123)

        for group, event_type in (
            (self.group, ISSUE_USER_MENTIONED),
            (self.group, other_event_type),
            (other_group, ISSUE_USER_MENTIONED),
        ):
            event_type.record(
                subject=group,
                data=data,
                recipient_user_ids=[self.user.id],
                actor=SYSTEM_ACTOR,
            )

        assert InboxItem.objects.count() == 2
        assert InboxItemEvent.objects.count() == 3

    def test_replayed_fanout_only_records_new_recipients(self) -> None:
        first, second, third = [self.create_user() for _ in range(3)]
        data = IssueMentionedData(comment_id=123)
        with freeze_time(before_now(minutes=1)):
            ISSUE_USER_MENTIONED.record(
                subject=self.group,
                data=data,
                recipient_user_ids=[first.id, second.id],
                actor=SYSTEM_ACTOR,
            )
        duplicate_item = InboxItem.objects.get(user_id=second.id)
        original_activity_at = duplicate_item.last_activity_at
        duplicate_item.update(is_archived=True)
        with patch("sentry.inbox.types.metrics") as metrics_mock:
            recorded = ISSUE_USER_MENTIONED.record(
                subject=self.group,
                data=data,
                recipient_user_ids=[second.id, third.id, third.id],
                actor=SYSTEM_ACTOR,
            )

        metrics_mock.incr.assert_called_once_with(
            "inbox.events.processed", amount=2, tags={"event_type": "issue.user_mentioned"}
        )
        metrics_mock.distribution.assert_called_once_with(
            "inbox.record.events_created", 1, tags={"event_type": "issue.user_mentioned"}
        )
        assert len(recorded) == 1
        assert recorded[0].inbox_item.user_id == third.id
        assert recorded[0].inbox_item.last_activity_at > original_activity_at
        duplicate_item.refresh_from_db()
        assert duplicate_item.last_activity_at == original_activity_at
        assert duplicate_item.is_archived
        assert InboxItemEvent.objects.count() == 3

    @with_feature("organizations:universal-inbox-notifications")
    def test_replayed_fanout_only_notifies_new_recipients(self) -> None:
        other = self.create_user()
        self.create_member(organization=self.organization, user=other)
        data = IssueMentionedData(comment_id=123)
        ISSUE_USER_MENTIONED.record(
            subject=self.group,
            data=data,
            recipient_user_ids=[self.user.id],
            actor=SYSTEM_ACTOR,
        )

        with patch("sentry.notifications.platform.inbox.send_inbox_notifications.delay") as delay:
            for _ in range(2):
                create_inbox_items(
                    event_type=ISSUE_USER_MENTIONED,
                    subject=self.group,
                    data=data,
                    user_ids=[self.user.id, other.id],
                    actor=SYSTEM_ACTOR,
                )

        delay.assert_called_once_with(
            organization_id=self.organization.id,
            event_type=ISSUE_USER_MENTIONED.event_type,
            event_ids=[InboxItemEvent.objects.get(inbox_item__user_id=other.id).id],
        )

    def test_rollback_does_not_count_processed_events(self) -> None:
        group, user = self.group, self.user
        with (
            patch("sentry.inbox.types.metrics") as metrics_mock,
            pytest.raises(RuntimeError, match="rollback"),
            transaction.atomic(using=router.db_for_write(InboxItem)),
        ):
            ISSUE_USER_MENTIONED.record(
                subject=group,
                data=IssueMentionedData(comment_id=123),
                recipient_user_ids=[user.id],
                actor=SYSTEM_ACTOR,
            )
            raise RuntimeError("rollback")

        assert not InboxItem.objects.exists()
        metrics_mock.incr.assert_not_called()


@with_feature("organizations:universal-inbox-recording")
class RecordConcurrencyTest(TransactionTestCase):
    def _record_concurrently(
        self,
        recipient_user_ids: list[int],
        comment_ids: tuple[int, int] = (123, 456),
    ) -> list[list[InboxItemEvent]]:
        group = self.group
        ready = Barrier(2, timeout=20)

        def record(comment_id: int, user_ids: list[int]) -> list[InboxItemEvent]:
            try:
                ready.wait()
                return ISSUE_USER_MENTIONED.record(
                    subject=group,
                    data=IssueMentionedData(comment_id=comment_id),
                    recipient_user_ids=user_ids,
                    actor=SYSTEM_ACTOR,
                )
            finally:
                connections.close_all()

        with ContextPropagatingThreadPoolExecutor(max_workers=2) as executor:
            futures = [
                executor.submit(record, comment_ids[0], recipient_user_ids),
                executor.submit(record, comment_ids[1], list(reversed(recipient_user_ids))),
            ]
            return [future.result(timeout=30) for future in futures]

    def test_concurrent_creates_keep_both_events(self) -> None:
        recipients = [self.user.id, self.create_user().id]
        self._record_concurrently(recipients)

        assert InboxItem.objects.count() == 2
        for item in InboxItem.objects.all():
            events = list(item.events.order_by("date_added"))
            assert len(events) == 2
            assert {event.data["comment_id"] for event in events} == {123, 456}

    def test_concurrent_duplicate_deliveries_only_record_once(self) -> None:
        recipients = [self.user.id, self.create_user().id]

        with patch("sentry.inbox.types.metrics") as metrics_mock:
            recorded = self._record_concurrently(recipients, comment_ids=(123, 123))

        recorded_ids = [event.id for events in recorded for event in events]
        assert len(recorded_ids) == 2
        assert set(recorded_ids) == set(InboxItemEvent.objects.values_list("id", flat=True))
        assert InboxItem.objects.count() == 2
        for item in InboxItem.objects.all():
            event = item.events.get()
            assert event.data["comment_id"] == 123
        assert metrics_mock.incr.call_count == 2
        metrics_mock.incr.assert_called_with(
            "inbox.events.processed", amount=2, tags={"event_type": "issue.user_mentioned"}
        )

    def test_concurrent_fanout_to_existing_and_new_items(self) -> None:
        read_at = before_now(days=1)
        existing = self.create_inbox_item(
            subject_id=str(self.group.id),
            last_read_at=read_at,
            last_activity_at=before_now(days=2),
            status=ObjectStatus.PENDING_DELETION,
        )
        recipients = [self.user.id, self.create_user().id, self.create_user().id]

        self._record_concurrently(recipients)

        assert InboxItem.objects.count() == 3
        for item in InboxItem.objects.all():
            events = list(item.events.order_by("date_added"))
            assert len(events) == 2
            assert {event.data["comment_id"] for event in events} == {123, 456}
            assert item.status == ObjectStatus.ACTIVE
        existing.refresh_from_db()
        assert existing.last_read_at == read_at
