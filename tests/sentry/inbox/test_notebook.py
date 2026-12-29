from unittest.mock import MagicMock, patch

from django.db import router, transaction

from sentry.inbox.notebook import (
    NOTEBOOK_PARTICIPANT_ADDED,
    NotebookMentionedData,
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
from sentry.notifications.platform.threading import ThreadingOptions, ThreadKey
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
        comment = create_comment(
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
                    url=f"{self.inbox_url}?comments=open&comment={comment.id}",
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
    def test_enhanced_privacy_is_passed_to_the_notification(self, notify_async: MagicMock) -> None:
        self.organization.flags.enhanced_privacy = True
        self.organization.save()

        create_comment(
            notebook=self.notebook,
            author_id=self.author.id,
            body="take a look",
            mentions=[Actor.from_object(self.recipient)],
        )

        [(data, _, _)] = _sent(notify_async)
        assert isinstance(data, NotebookMentioned)
        assert data.enhanced_privacy is True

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


def test_mention_url_opens_the_comment() -> None:
    url = "https://example.sentry.io/organizations/acme/inbox/notebook/1/"

    assert NotebookMentionedData(comment_id=5).get_url(url) == f"{url}?comments=open&comment=5"
    assert (
        NotebookMentionedData(comment_id=5, block_id=7).get_url(url)
        == f"{url}?comments=open&comment=5&commentsBlock=7"
    )
