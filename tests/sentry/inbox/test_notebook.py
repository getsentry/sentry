from unittest.mock import MagicMock, patch

from django.db import router, transaction

from sentry.inbox.notebook import (
    NOTEBOOK,
    NOTEBOOK_PARTICIPANT_ADDED,
    NotebookParticipantAddedData,
)
from sentry.inbox.types import SYSTEM_ACTOR
from sentry.notebooks.comments import create_comment
from sentry.notifications.models.inboxitemevent import InboxItemEvent
from sentry.notifications.models.notificationthread import NotificationThreadObjectType
from sentry.notifications.platform.inbox import create_inbox_items
from sentry.notifications.platform.service import NotificationService
from sentry.notifications.platform.templates.notebook import (
    NotebookMentioned,
    NotebookParticipantAdded,
)
from sentry.notifications.platform.threading import ThreadingOptions, ThreadingService, ThreadKey
from sentry.notifications.platform.types import (
    NotificationData,
    NotificationProviderKey,
    NotificationSource,
)
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.helpers.slack import add_identity, install_slack
from sentry.types.actor import Actor

FEATURES = [
    "organizations:investigations",
    "organizations:universal-inbox-recording",
    "organizations:universal-inbox-notifications",
]


def _sent(notify_async: MagicMock) -> list[tuple[NotificationData, str, str]]:
    return [
        (call.args[0].data, target.provider_key, target.resource_id)
        for call in notify_async.call_args_list
        for target in call.kwargs["targets"]
    ]


@patch.object(NotificationService, "notify_async", autospec=True)
class NotebookInboxNotificationsTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.author = self.create_user(name="Jane Doe")
        self.create_member(organization=self.organization, user=self.author)
        self.recipient = self.create_user(email="recipient@example.com")
        self.create_member(organization=self.organization, user=self.recipient)
        self.notebook = self.create_notebook(
            organization=self.organization,
            title="Checkout latency spike",
            summary="A slow query blocked checkout.",
        )
        self.inbox_url = self.organization.absolute_url(
            f"/organizations/{self.organization.slug}/inbox/notebook/{self.notebook.id}/"
        )
        self.settings_url = self.organization.absolute_url("settings/account/notifications/inbox/")
        # Notifications are sent by a task queued when the events commit.
        self.enterContext(self.tasks())

    @with_feature(FEATURES)
    def test_user_mention_notifies_recipient(self, notify_async: MagicMock) -> None:
        create_comment(
            notebook=self.notebook,
            author_id=self.author.id,
            body="take a look",
            mentions=[Actor.from_object(self.recipient)],
        )

        assert _sent(notify_async) == [
            (
                NotebookMentioned(
                    organization_id=self.organization.id,
                    notebook_title="Checkout latency spike",
                    url=self.inbox_url,
                    settings_url=self.settings_url,
                    summary="A slow query blocked checkout.",
                    status="Draft",
                    chart_alt_text="Breached metric",
                    actor_name="Jane Doe",
                    comment_text="take a look",
                    notification_uuid=notify_async.call_args.args[0].data.notification_uuid,
                ),
                NotificationProviderKey.EMAIL,
                "recipient@example.com",
            )
        ]

    @with_feature(FEATURES)
    def test_team_mention_notifies_members_as_team(self, notify_async: MagicMock) -> None:
        team = self.create_team(organization=self.organization, members=[self.recipient])

        create_comment(
            notebook=self.notebook,
            author_id=self.author.id,
            body="take a look",
            mentions=[Actor.from_object(team)],
        )

        [(data, _, resource_id)] = _sent(notify_async)
        assert isinstance(data, NotebookMentioned)
        assert data.team_mention is True
        assert resource_id == "recipient@example.com"

    @with_feature(FEATURES)
    def test_participant_added_notifies_participant(self, notify_async: MagicMock) -> None:
        create_inbox_items(
            event_type=NOTEBOOK_PARTICIPANT_ADDED,
            subject=self.notebook,
            data=NotebookParticipantAddedData(investigation_run_uuid="run-uuid"),
            user_ids=[self.recipient.id],
            actor=SYSTEM_ACTOR,
        )

        [(data, _, resource_id)] = _sent(notify_async)
        assert data == NotebookParticipantAdded(
            organization_id=self.organization.id,
            notebook_title="Checkout latency spike",
            url=self.inbox_url,
            settings_url=self.settings_url,
            summary="A slow query blocked checkout.",
            status="Draft",
            chart_alt_text="Breached metric",
            notification_uuid=data.notification_uuid,
        )
        assert resource_id == "recipient@example.com"

    @with_feature(FEATURES)
    def test_threads_email_and_slack_by_notebook(self, notify_async: MagicMock) -> None:
        integration = install_slack(self.organization)
        add_identity(integration, self.recipient, external_id="U123")

        create_comment(
            notebook=self.notebook,
            author_id=self.author.id,
            body="take a look",
            mentions=[Actor.from_object(self.recipient)],
        )

        expected = ThreadingOptions(
            thread_key=ThreadKey(
                key_type=NotificationSource.NOTEBOOK,
                key_data={"inbox_notebook_id": self.notebook.id},
                object_type=NotificationThreadObjectType.INVESTIGATION,
                object_id=self.notebook.id,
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

    @with_feature(FEATURES)
    def test_mention_of_a_deleted_comment_notifies_no_one(self, notify_async: MagicMock) -> None:
        # The send task is queued when the transaction that records the mention commits.
        with transaction.atomic(using=router.db_for_write(InboxItemEvent)):
            comment = create_comment(
                notebook=self.notebook,
                author_id=self.author.id,
                body="take a look",
                mentions=[Actor.from_object(self.recipient)],
            )
            comment.delete()

        assert _sent(notify_async) == []

    @with_feature(FEATURES[1:])
    def test_no_notification_without_investigations_access(self, notify_async: MagicMock) -> None:
        create_comment(
            notebook=self.notebook,
            author_id=self.author.id,
            body="take a look",
            mentions=[Actor.from_object(self.recipient)],
        )

        assert _sent(notify_async) == []


@patch.object(NotificationService, "notify_async", autospec=True)
class NotebookSlackDirectMessageTest(TestCase):
    """What the notifier decides for a Slack DM, so the renderer looks nothing up."""

    def setUp(self) -> None:
        super().setUp()
        self.recipient = self.create_user(email="recipient@example.com")
        self.create_member(organization=self.organization, user=self.recipient)
        self.integration = install_slack(self.organization)
        add_identity(self.integration, self.recipient, external_id="U123")
        self.notebook = self.create_notebook(
            organization=self.organization, title="Checkout latency spike"
        )
        self.inbox_url = self.organization.absolute_url(
            f"/organizations/{self.organization.slug}/inbox/notebook/{self.notebook.id}/"
        )
        self.enterContext(self.tasks())
        self.enterContext(self.feature(FEATURES))

    def add_participant(self, notify_async: MagicMock) -> dict[str, NotificationData]:
        create_inbox_items(
            event_type=NOTEBOOK_PARTICIPANT_ADDED,
            subject=self.notebook,
            data=NotebookParticipantAddedData(investigation_run_uuid="run-uuid"),
            user_ids=[self.recipient.id],
            actor=SYSTEM_ACTOR,
        )
        return {provider: data for data, provider, _ in _sent(notify_async)}

    def test_without_an_announcement_or_card_nothing_is_added(
        self, notify_async: MagicMock
    ) -> None:
        sent = self.add_participant(notify_async)

        slack = sent[NotificationProviderKey.SLACK]
        assert isinstance(slack, NotebookParticipantAdded)
        assert slack.slack_in_thread is False
        assert slack.slack_announcement_url is None
        assert slack.slack_work_object is None

    def test_visible_channel_announcement_is_used(self, notify_async: MagicMock) -> None:
        with patch(
            "sentry.seer.entrypoints.slack.investigation.get_visible_announcement_url",
            return_value="https://example.slack.com/archives/C1/p1",
        ) as visible_url:
            sent = self.add_participant(notify_async)

        visible_url.assert_called_once_with(
            investigation=self.notebook, integration_id=self.integration.id, slack_user_id="U123"
        )
        slack = sent[NotificationProviderKey.SLACK]
        assert isinstance(slack, NotebookParticipantAdded)
        assert slack.slack_announcement_url == "https://example.slack.com/archives/C1/p1"
        assert slack.slack_work_object is None
        # Email has no channel thread to link.
        email = sent[NotificationProviderKey.EMAIL]
        assert isinstance(email, NotebookParticipantAdded)
        assert email.slack_announcement_url is None

    def test_card_is_built_when_the_app_can_post_one(self, notify_async: MagicMock) -> None:
        with patch(
            "sentry.seer.entrypoints.slack.investigation.can_post_work_object",
            return_value=True,
        ):
            sent = self.add_participant(notify_async)

        slack = sent[NotificationProviderKey.SLACK]
        assert isinstance(slack, NotebookParticipantAdded)
        assert slack.slack_work_object is not None
        assert slack.slack_work_object["url"] == self.inbox_url
        assert slack.slack_work_object["external_ref"]["id"] == (
            f"{self.organization.id}:{self.notebook.id}"
        )

    def test_later_message_in_the_dm_thread_adds_nothing_more(
        self, notify_async: MagicMock
    ) -> None:
        thread_key = NOTEBOOK.get_thread_key(subject=self.notebook)
        ThreadingService.store_new_thread(
            threading_config={
                "key_type": thread_key.key_type,
                "key_data": thread_key.key_data,
                "provider_key": NotificationProviderKey.SLACK,
                "target_id": "U123",
                "thread_identifier": "1712346000.333333",
                "provider_data": None,
            },
            external_message_id="1712346000.333333",
        )

        with patch(
            "sentry.seer.entrypoints.slack.investigation.get_visible_announcement_url"
        ) as visible_url:
            sent = self.add_participant(notify_async)

        visible_url.assert_not_called()
        slack = sent[NotificationProviderKey.SLACK]
        assert isinstance(slack, NotebookParticipantAdded)
        assert slack.slack_in_thread is True
