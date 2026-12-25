from collections.abc import Sequence
from dataclasses import replace
from typing import Any
from unittest.mock import MagicMock, patch

from django.db import router, transaction

from sentry.inbox.issue import (
    ISSUE,
    ISSUE_USER_MENTIONED,
    ISSUE_USER_PR_READY_FOR_REVIEW,
    IssueMentionedData,
    IssuePRReadyForReviewData,
)
from sentry.inbox.registry import inbox_item_event_type_registry
from sentry.inbox.types import SYSTEM_ACTOR, InboxActor, InboxEventType
from sentry.models.activity import Activity
from sentry.models.group import Group, GroupStatus
from sentry.models.groupassignee import GroupAssignee
from sentry.models.groupemailthread import GroupEmailThread
from sentry.models.groupowner import GroupOwnerType
from sentry.models.organizationmemberteam import OrganizationMemberTeam
from sentry.notifications.models.inboxitemevent import InboxItemEvent
from sentry.notifications.models.notificationsettingoption import NotificationSettingOption
from sentry.notifications.models.notificationthread import (
    NotificationThread,
    NotificationThreadObjectType,
)
from sentry.notifications.platform.inbox import (
    create_inbox_items,
    create_pr_ready_inbox_items,
    get_inbox_notified_user_ids,
    send_inbox_notifications,
)
from sentry.notifications.platform.push.apns import ApnsFailure, ApnsSuccess
from sentry.notifications.platform.service import NotificationService
from sentry.notifications.platform.templates.activity.base import ENHANCED_PRIVACY_PUSH_BODY
from sentry.notifications.platform.threading import ThreadingOptions, ThreadKey
from sentry.notifications.platform.types import NotificationProviderKey, NotificationSource
from sentry.notifications.types import (
    NotificationScopeEnum,
    NotificationSettingEnum,
    NotificationSettingsOptionEnum,
)
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.helpers.slack import add_identity, install_slack
from sentry.testutils.silo import assume_test_silo_mode_of
from sentry.types.activity import ActivityType
from sentry.types.actor import ActorType

INBOX_FEATURES = [
    "organizations:universal-inbox-recording",
    "organizations:universal-inbox-notifications",
]


class CreateInboxItemsTest(TestCase):
    def _create(
        self,
        *,
        user_ids: Sequence[int] = (),
        team_ids: Sequence[int] = (),
        actor: InboxActor = SYSTEM_ACTOR,
    ) -> None:
        create_inbox_items(
            event_type=ISSUE_USER_MENTIONED,
            subject=self.group,
            data=IssueMentionedData(comment_id=123),
            user_ids=user_ids,
            team_ids=team_ids,
            actor=actor,
        )

    def _recorded_user_ids(self) -> list[int]:
        return sorted(InboxItemEvent.objects.values_list("inbox_item__user_id", flat=True))

    def test_records_nothing_when_recording_disabled(self) -> None:
        self._create(user_ids=[self.user.id])

        assert not InboxItemEvent.objects.exists()

    @with_feature("organizations:universal-inbox-recording")
    def test_records_for_users(self) -> None:
        other = self.create_user()
        self.create_member(organization=self.organization, user=other)

        self._create(user_ids=[self.user.id, other.id])

        assert self._recorded_user_ids() == sorted([self.user.id, other.id])

    @with_feature("organizations:universal-inbox-recording")
    def test_expands_teams_to_active_members(self) -> None:
        team = self.create_team(organization=self.organization)
        member = self.create_user()
        inactive_member = self.create_user()
        self.create_member(organization=self.organization, user=member, teams=[team])
        self.create_member(organization=self.organization, user=inactive_member, teams=[team])
        OrganizationMemberTeam.objects.filter(
            team=team, organizationmember__user_id=inactive_member.id
        ).update(is_active=False)

        self._create(team_ids=[team.id])

        assert self._recorded_user_ids() == [member.id]

    @with_feature("organizations:universal-inbox-recording")
    def test_user_reached_directly_and_through_team_gets_one_event(self) -> None:
        team = self.create_team(organization=self.organization, members=[self.user])

        self._create(user_ids=[self.user.id], team_ids=[team.id])

        assert self._recorded_user_ids() == [self.user.id]

    @with_feature("organizations:universal-inbox-recording")
    def test_drops_recipients_outside_organization(self) -> None:
        other_organization = self.create_organization()
        outsider = self.create_user()
        other_team = self.create_team(organization=other_organization)
        self.create_member(organization=other_organization, user=outsider, teams=[other_team])

        self._create(user_ids=[outsider.id], team_ids=[other_team.id])

        assert not InboxItemEvent.objects.exists()

    @with_feature("organizations:universal-inbox-recording")
    def test_drops_recipients_the_item_type_filters_out(self) -> None:
        other = self.create_user()
        self.create_member(organization=self.organization, user=other)

        with patch.object(
            ISSUE, "filter_recipients", return_value=[other.id], autospec=True
        ) as filter_recipients:
            self._create(user_ids=[self.user.id, other.id])

        assert self._recorded_user_ids() == [other.id]
        assert filter_recipients.call_args.kwargs["subject"] == self.group
        assert sorted(filter_recipients.call_args.kwargs["user_ids"]) == sorted(
            [self.user.id, other.id]
        )

    @with_feature("organizations:universal-inbox-recording")
    def test_excludes_actor(self) -> None:
        self._create(user_ids=[self.user.id], actor=InboxActor.user(self.user.id))

        assert not InboxItemEvent.objects.exists()


def _sent(notify_async: MagicMock) -> list[tuple[str, str]]:
    return [
        (call.args[0].data.source, target.resource_id)
        for call in notify_async.call_args_list
        for target in call.kwargs["targets"]
    ]


@patch.object(NotificationService, "notify_async", autospec=True)
class InboxNotificationsTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.recipient = self.create_user(email="recipient@example.com")
        self.create_member(organization=self.organization, user=self.recipient)
        # Notifications are sent by a task queued when the events commit.
        self.enterContext(self.tasks())

    def _mention(
        self, event_type: InboxEventType[Group, IssueMentionedData] = ISSUE_USER_MENTIONED
    ) -> Activity:
        note = self.create_group_activity(
            type=ActivityType.NOTE.value,
            user_id=self.user.id,
            data={
                "text": "hi",
                "mentions": [{"id": self.recipient.id, "actor_type": ActorType.USER.value}],
            },
        )
        create_inbox_items(
            event_type=event_type,
            subject=self.group,
            data=IssueMentionedData(comment_id=note.id),
            user_ids=[self.recipient.id],
            actor=InboxActor.user(self.user.id),
        )
        return note

    @with_feature(INBOX_FEATURES)
    def test_mention_notifies_recipient(self, notify_async: MagicMock) -> None:
        self._mention()

        assert _sent(notify_async) == [(NotificationSource.ACTIVITY_NOTE, "recipient@example.com")]

    @with_feature(INBOX_FEATURES)
    def test_mention_uses_project_email(self, notify_async: MagicMock) -> None:
        self.create_useremail(user=self.recipient, email="project-specific@example.com")
        self.create_user_option(
            user=self.recipient,
            project_id=self.group.project_id,
            key="mail:email",
            value="project-specific@example.com",
        )

        self._mention()

        assert _sent(notify_async) == [
            (NotificationSource.ACTIVITY_NOTE, "project-specific@example.com")
        ]

    @with_feature(INBOX_FEATURES)
    def test_notifies_after_commit(self, notify_async: MagicMock) -> None:
        note = self.create_group_activity(type=ActivityType.NOTE.value, data={"text": "hi"})

        with transaction.atomic(using=router.db_for_write(InboxItemEvent)):
            create_inbox_items(
                event_type=ISSUE_USER_MENTIONED,
                subject=self.group,
                data=IssueMentionedData(comment_id=note.id),
                user_ids=[self.recipient.id],
                actor=SYSTEM_ACTOR,
            )

            assert InboxItemEvent.objects.filter(inbox_item__user_id=self.recipient.id).exists()
            assert _sent(notify_async) == []

        assert _sent(notify_async) == [(NotificationSource.ACTIVITY_NOTE, "recipient@example.com")]

    @with_feature(INBOX_FEATURES)
    def test_assignment_notifies_assignee(self, notify_async: MagicMock) -> None:
        GroupAssignee.objects.assign(self.group, self.recipient, acting_user=self.user)

        assert _sent(notify_async) == [
            (NotificationSource.ACTIVITY_ASSIGNED, "recipient@example.com")
        ]

    @with_feature(INBOX_FEATURES)
    def test_pr_ready_notifies_each_recipient_once(self, notify_async: MagicMock) -> None:
        teammate = self.create_user(email="teammate@example.com")
        self.create_member(organization=self.organization, user=teammate)
        owners = self.create_team(
            organization=self.organization, members=[self.recipient, teammate]
        )
        self.create_group_owner(
            group=self.group, type=GroupOwnerType.SEER_SUGGESTED.value, user_id=self.recipient.id
        )
        self.create_group_owner(group=self.group, type=GroupOwnerType.CODEOWNERS.value, team=owners)
        pr_urls = [
            "https://github.com/example/repo/pull/1",
            "https://github.com/example/repo/pull/2",
        ]
        activity = self.create_group_activity(
            type=ActivityType.SEER_PR_READY_FOR_REVIEW.value,
            data={
                "pull_requests": [
                    {"repo_name": "example/repo", "pull_request": {"pr_url": pr_url}}
                    for pr_url in pr_urls
                ]
            },
        )
        create_pr_ready_inbox_items(
            group=self.group,
            data=IssuePRReadyForReviewData(
                activity_id=activity.id,
                pr_urls=pr_urls,
                seer_run_id=1,
            ),
            actor=SYSTEM_ACTOR,
        )

        assert InboxItemEvent.objects.count() == 2
        assert sorted(_sent(notify_async)) == [
            (NotificationSource.ACTIVITY_SEER_PR_READY_FOR_REVIEW, "recipient@example.com"),
            (NotificationSource.ACTIVITY_SEER_PR_READY_FOR_REVIEW, "teammate@example.com"),
        ]

    @with_feature(INBOX_FEATURES)
    def test_threads_email_and_slack_by_issue(self, notify_async: MagicMock) -> None:
        integration = install_slack(self.organization)
        add_identity(integration, self.recipient, external_id="U123")

        self._mention()

        expected = ThreadingOptions(
            thread_key=ThreadKey(
                key_type=NotificationSource.ISSUE,
                key_data={"inbox_group_id": self.group.id},
                object_type=NotificationThreadObjectType.GROUP,
                object_id=self.group.id,
            )
        )
        threading_by_provider = {
            target.provider_key: call.kwargs["threading_options"]
            for call in notify_async.call_args_list
            for target in call.kwargs["targets"]
        }
        assert threading_by_provider == {
            NotificationProviderKey.EMAIL: expected,
            NotificationProviderKey.SLACK: expected,
        }

    @with_feature(INBOX_FEATURES)
    def test_links_to_inbox_activity_and_inbox_settings(self, notify_async: MagicMock) -> None:
        note = self._mention()

        data = notify_async.call_args.args[0].data
        assert data.issue_url == self.organization.absolute_url(
            f"/organizations/{self.organization.slug}/inbox/issue/{self.group.id}/",
            query="referrer=activity_notification",
            fragment=f"activity-{note.id}",
        )
        assert data.user_settings_url == self.organization.absolute_url(
            "settings/account/notifications/inbox/", query="referrer=activity_notification"
        )

    @with_feature(INBOX_FEATURES)
    def test_respects_inbox_notification_setting(self, notify_async: MagicMock) -> None:
        with assume_test_silo_mode_of(NotificationSettingOption):
            NotificationSettingOption.objects.create(
                user_id=self.recipient.id,
                scope_type=NotificationScopeEnum.USER.value,
                scope_identifier=self.recipient.id,
                type=NotificationSettingEnum.INBOX_MENTIONS.value,
                value=NotificationSettingsOptionEnum.NEVER.value,
            )

        self._mention()

        assert InboxItemEvent.objects.filter(inbox_item__user_id=self.recipient.id).exists()
        assert _sent(notify_async) == []

    @with_feature(INBOX_FEATURES)
    def test_records_without_notifying_when_event_type_has_no_notifier(
        self, notify_async: MagicMock
    ) -> None:
        without_notifier = replace(
            ISSUE_USER_MENTIONED, event_type="issue.test_without_notifier", notifier=None
        )
        # The send task looks the event type up by name.
        with patch.dict(
            inbox_item_event_type_registry.registrations,
            {without_notifier.event_type: without_notifier},
        ):
            with patch(
                "sentry.notifications.platform.inbox.send_inbox_notifications.delay"
            ) as delay:
                self._mention(without_notifier)

        assert InboxItemEvent.objects.filter(inbox_item__user_id=self.recipient.id).exists()
        delay.assert_not_called()
        assert _sent(notify_async) == []

    @with_feature(INBOX_FEATURES)
    def test_notifications_are_sent_by_a_task(self, notify_async: MagicMock) -> None:
        with patch("sentry.notifications.platform.inbox.send_inbox_notifications.delay") as delay:
            self._mention()

        event = InboxItemEvent.objects.get(inbox_item__user_id=self.recipient.id)
        delay.assert_called_once_with(
            organization_id=self.organization.id,
            event_type=ISSUE_USER_MENTIONED.event_type,
            event_ids=[event.id],
        )
        assert _sent(notify_async) == []

    @with_feature(INBOX_FEATURES)
    def test_failing_to_queue_notifications_does_not_fail_recording(
        self, notify_async: MagicMock
    ) -> None:
        def fail_to_queue(**kwargs: Any) -> None:
            raise RuntimeError("broker unavailable")

        with patch(
            "sentry.notifications.platform.inbox.send_inbox_notifications.delay",
            new=fail_to_queue,
        ):
            self._mention()

        assert InboxItemEvent.objects.filter(inbox_item__user_id=self.recipient.id).exists()
        assert _sent(notify_async) == []

    @with_feature(INBOX_FEATURES)
    def test_events_about_a_deleted_subject_notify_no_one(self, notify_async: MagicMock) -> None:
        with patch("sentry.notifications.platform.inbox.send_inbox_notifications.delay"):
            self._mention()
        event = InboxItemEvent.objects.get(inbox_item__user_id=self.recipient.id)
        self.group.delete()

        send_inbox_notifications(
            organization_id=self.organization.id,
            event_type=ISSUE_USER_MENTIONED.event_type,
            event_ids=[event.id],
        )

        assert _sent(notify_async) == []

    @with_feature(INBOX_FEATURES)
    def test_events_about_a_group_pending_deletion_notify_no_one(
        self, notify_async: MagicMock
    ) -> None:
        with patch("sentry.notifications.platform.inbox.send_inbox_notifications.delay"):
            self._mention()
        event = InboxItemEvent.objects.get(inbox_item__user_id=self.recipient.id)
        self.group.update(status=GroupStatus.PENDING_DELETION)

        send_inbox_notifications(
            organization_id=self.organization.id,
            event_type=ISSUE_USER_MENTIONED.event_type,
            event_ids=[event.id],
        )

        assert _sent(notify_async) == []

    @with_feature(INBOX_FEATURES)
    def test_recipient_who_lost_project_access_is_not_notified(
        self, notify_async: MagicMock
    ) -> None:
        with patch("sentry.notifications.platform.inbox.send_inbox_notifications.delay"):
            self._mention()
        event = InboxItemEvent.objects.get(inbox_item__user_id=self.recipient.id)
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        OrganizationMemberTeam.objects.filter(
            organizationmember__user_id=self.recipient.id
        ).delete()

        send_inbox_notifications(
            organization_id=self.organization.id,
            event_type=ISSUE_USER_MENTIONED.event_type,
            event_ids=[event.id],
        )

        assert _sent(notify_async) == []

    @with_feature(INBOX_FEATURES)
    def test_deleted_comment_notifies_no_one(self, notify_async: MagicMock) -> None:
        with patch("sentry.notifications.platform.inbox.send_inbox_notifications.delay"):
            note = self._mention()
        event = InboxItemEvent.objects.get(inbox_item__user_id=self.recipient.id)
        note.delete()

        send_inbox_notifications(
            organization_id=self.organization.id,
            event_type=ISSUE_USER_MENTIONED.event_type,
            event_ids=[event.id],
        )

        assert _sent(notify_async) == []

    @with_feature("organizations:universal-inbox-recording")
    def test_records_without_notifying_when_notifications_disabled(
        self, notify_async: MagicMock
    ) -> None:
        self._mention()

        assert InboxItemEvent.objects.filter(inbox_item__user_id=self.recipient.id).exists()
        assert _sent(notify_async) == []


@patch("sentry.notifications.platform.email.provider.send_messages")
@patch("sentry.notifications.platform.push.provider.get_apns_client")
class InboxPushNotificationsTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.recipients = [self.create_user(), self.create_user()]
        for recipient in self.recipients:
            self.create_member(organization=self.organization, user=recipient)
        self.devices = [
            self.create_push_device(user=self.recipients[0]),
            self.create_push_device(user=self.recipients[0]),
            self.create_push_device(user=self.recipients[1]),
        ]

    def _mention(self, group: Group | None = None) -> None:
        group = group or self.group
        note = self.create_group_activity(
            group=group,
            type=ActivityType.NOTE.value,
            user_id=self.user.id,
            data={"text": "**@You** please look", "mentions": []},
        )
        with self.tasks():
            create_inbox_items(
                event_type=ISSUE_USER_MENTIONED,
                subject=group,
                data=IssueMentionedData(comment_id=note.id),
                user_ids=[recipient.id for recipient in self.recipients],
                actor=InboxActor.user(self.user.id),
            )

    @with_feature([*INBOX_FEATURES, "organizations:inbox-push-notifications"])
    def test_pushes_to_each_device_with_its_users_item(
        self, mock_get_client: MagicMock, send_messages: MagicMock
    ) -> None:
        mock_send = mock_get_client.return_value.send
        mock_send.side_effect = [
            ApnsFailure(reason="InternalServerError", status_code=500),
            ApnsSuccess(apns_id="1"),
            ApnsSuccess(apns_id="2"),
        ]

        self._mention()

        item_ids = dict(InboxItemEvent.objects.values_list("inbox_item__user_id", "inbox_item_id"))
        assert len(set(item_ids.values())) == 2
        calls = [call.kwargs for call in mock_send.call_args_list]
        assert [
            (call["device"].id, call["payload"]["inboxItemId"], call["payload"]["organizationSlug"])
            for call in calls
        ] == [
            (device.id, str(item_ids[device.user_id]), self.organization.slug)
            for device in self.devices
        ]
        payload = calls[0]["payload"]
        assert "@You please look" in payload["aps"]["alert"]["body"]
        assert "/inbox/" in payload["url"]
        # Pushing doesn't replace the emails, and doesn't store a thread for later replies.
        assert send_messages.call_count == 2
        assert not NotificationThread.objects.filter(provider_key="push").exists()

    @with_feature(INBOX_FEATURES)
    def test_user_in_several_organizations(
        self, mock_get_client: MagicMock, send_messages: MagicMock
    ) -> None:
        mock_send = mock_get_client.return_value.send
        mock_send.return_value = ApnsSuccess(apns_id="1")
        user = self.recipients[1]
        private = self.create_organization()
        private.flags.enhanced_privacy = True
        private.save()
        without_push = self.create_organization()
        groups = {self.organization.slug: self.group}
        for organization in (private, without_push):
            self.create_member(organization=organization, user=user)
            groups[organization.slug] = self.create_group(
                project=self.create_project(organization=organization)
            )
        self.recipients = [user]

        with self.feature(
            {"organizations:inbox-push-notifications": [self.organization.slug, private.slug]}
        ):
            for group in groups.values():
                self._mention(group)

        # The device is registered once, and each organization's own rules apply to its pushes.
        payloads = {}
        for call in mock_send.call_args_list:
            assert call.kwargs["device"].id == self.devices[2].id
            payloads[call.kwargs["payload"]["organizationSlug"]] = call.kwargs["payload"]
        assert mock_send.call_count == 2
        assert payloads.keys() == {self.organization.slug, private.slug}
        for slug, payload in payloads.items():
            item = InboxItemEvent.objects.get(
                inbox_item__organization_id=groups[slug].organization.id
            ).inbox_item
            assert payload["inboxItemId"] == str(item.id)
            assert slug in payload["url"]
            assert f"/inbox/issue/{groups[slug].id}/" in payload["url"]
        assert "please look" in payloads[self.organization.slug]["aps"]["alert"]["body"]
        assert payloads[private.slug]["aps"]["alert"]["body"] == ENHANCED_PRIVACY_PUSH_BODY

    @with_feature(INBOX_FEATURES)
    def test_flag_off(self, mock_get_client: MagicMock, send_messages: MagicMock) -> None:
        self._mention()

        assert send_messages.call_count == 2
        assert not mock_get_client.return_value.send.called


@patch("sentry.notifications.platform.email.provider.send_messages")
class InboxEmailThreadingTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.recipient = self.create_user(email="recipient@example.com")
        self.create_member(organization=self.organization, user=self.recipient)

    def _mention(self) -> None:
        note = self.create_group_activity(
            type=ActivityType.NOTE.value,
            user_id=self.user.id,
            data={
                "text": "hi",
                "mentions": [{"id": self.recipient.id, "actor_type": ActorType.USER.value}],
            },
        )
        with self.tasks():
            create_inbox_items(
                event_type=ISSUE_USER_MENTIONED,
                subject=self.group,
                data=IssueMentionedData(comment_id=note.id),
                user_ids=[self.recipient.id],
                actor=InboxActor.user(self.user.id),
            )

    @with_feature(INBOX_FEATURES)
    def test_emails_about_an_issue_share_a_thread_and_subject(
        self, send_messages: MagicMock
    ) -> None:
        self._mention()
        pr_ready = self.create_group_activity(
            type=ActivityType.SEER_PR_READY_FOR_REVIEW.value, data={"pull_requests": []}
        )
        with self.tasks():
            create_inbox_items(
                event_type=ISSUE_USER_PR_READY_FOR_REVIEW,
                subject=self.group,
                data=IssuePRReadyForReviewData(activity_id=pr_ready.id, pr_urls=[], seer_run_id=1),
                user_ids=[self.recipient.id],
                actor=SYSTEM_ACTOR,
            )

        first, second = [call.args[0][0] for call in send_messages.call_args_list]
        assert "In-Reply-To" not in first.extra_headers
        assert second.extra_headers["In-Reply-To"] == first.extra_headers["Message-Id"]
        assert second.extra_headers["References"] == first.extra_headers["Message-Id"]
        assert first.subject == second.subject
        assert first.subject.endswith(f"{self.group.qualified_short_id} - {self.group.title}")

    @with_feature(INBOX_FEATURES)
    def test_keeps_out_of_legacy_issue_email_thread(self, send_messages: MagicMock) -> None:
        GroupEmailThread.objects.create(
            email=self.recipient.email,
            group=self.group,
            project=self.project,
            msgid="<legacy@example.com>",
        )

        self._mention()

        [[email]] = [call.args[0] for call in send_messages.call_args_list]
        assert "In-Reply-To" not in email.extra_headers
        assert GroupEmailThread.objects.get(group=self.group).msgid == "<legacy@example.com>"


class GetInboxNotifiedUserIdsTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.recipient = self.create_user()
        self.create_member(organization=self.organization, user=self.recipient, teams=[self.team])

    def _activity(self, activity_type: ActivityType, data: dict[str, Any]) -> set[int]:
        activity = self.create_group_activity(type=activity_type.value, data=data)
        return get_inbox_notified_user_ids(activity)

    @with_feature(INBOX_FEATURES)
    def test_user_assignment(self) -> None:
        assert self._activity(
            ActivityType.ASSIGNED, {"assignee": str(self.recipient.id), "assigneeType": "user"}
        ) == {self.recipient.id}

    @with_feature(INBOX_FEATURES)
    def test_excludes_actor(self) -> None:
        activity = self.create_group_activity(
            type=ActivityType.ASSIGNED.value,
            user_id=self.recipient.id,
            data={"assignee": str(self.team.id), "assigneeType": "team"},
        )

        assert get_inbox_notified_user_ids(activity) == {self.user.id}

    @with_feature(INBOX_FEATURES)
    def test_team_assignment(self) -> None:
        assert self._activity(
            ActivityType.ASSIGNED, {"assignee": str(self.team.id), "assigneeType": "team"}
        ) == {self.user.id, self.recipient.id}

    @with_feature(INBOX_FEATURES)
    def test_mentions(self) -> None:
        mentioned = self.create_user()
        self.create_member(organization=self.organization, user=mentioned)

        assert self._activity(
            ActivityType.NOTE,
            {
                "text": "hi",
                "mentions": [
                    {"id": mentioned.id, "actor_type": ActorType.USER.value},
                    {"id": self.team.id, "actor_type": ActorType.TEAM.value},
                ],
            },
        ) == {mentioned.id, self.user.id, self.recipient.id}

    @with_feature(INBOX_FEATURES)
    def test_pr_ready_for_review(self) -> None:
        owner = self.create_user()
        self.create_member(organization=self.organization, user=owner)
        self.create_group_owner(
            group=self.group, type=GroupOwnerType.SEER_SUGGESTED.value, user_id=owner.id
        )
        self.create_group_owner(
            group=self.group, type=GroupOwnerType.CODEOWNERS.value, team=self.team
        )

        assert self._activity(ActivityType.SEER_PR_READY_FOR_REVIEW, {}) == {
            owner.id,
            self.user.id,
            self.recipient.id,
        }

    @with_feature(INBOX_FEATURES)
    def test_excludes_users_without_project_access(self) -> None:
        outsider = self.create_user()
        self.create_member(organization=self.organization, user=outsider)
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        self.group = Group.objects.get(id=self.group.id)

        assert (
            self._activity(
                ActivityType.ASSIGNED, {"assignee": str(outsider.id), "assigneeType": "user"}
            )
            == set()
        )

    @with_feature(INBOX_FEATURES)
    def test_other_activity_types(self) -> None:
        assert self._activity(ActivityType.SET_RESOLVED, {}) == set()

    @with_feature("organizations:universal-inbox-recording")
    def test_empty_when_notifications_disabled(self) -> None:
        assert (
            self._activity(
                ActivityType.ASSIGNED, {"assignee": str(self.recipient.id), "assigneeType": "user"}
            )
            == set()
        )
