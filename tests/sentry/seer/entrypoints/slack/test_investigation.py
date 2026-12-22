from collections.abc import Mapping
from typing import Any
from unittest.mock import MagicMock, patch

from sentry.inbox.notebook import NOTEBOOK
from sentry.integrations.models.integration import Integration
from sentry.notifications.models.notificationthread import NotificationThread
from sentry.notifications.platform.threading import ThreadingService
from sentry.notifications.platform.types import NotificationProviderKey
from sentry.seer.entrypoints.slack.investigation import (
    announce_investigation,
    build_investigation_thread_context,
    get_visible_announcement_url,
    update_investigation_work_object,
)
from sentry.shared_integrations.exceptions import IntegrationError
from sentry.testutils.cases import TestCase
from sentry.testutils.silo import assume_test_silo_mode_of
from tests.sentry.integrations.slack.utils.test_mock_slack_response import mock_slack_response

ANNOUNCEMENT_TS = "1712345678.111111"
CHANNEL_ID = "CXXXXXXXXX3"
WORKFLOW_RUN_ID = "11111111-1111-4111-8111-111111111111"
LATER_TS = "1712345999.222222"
LATER_WORKFLOW_RUN_ID = "22222222-2222-4222-8222-222222222222"
DM_CHANNEL_ID = "DXXXXXXXXX1"
DM_TS = "1712346000.333333"
SLACK_USER_ID = "UXXXXXXXXX1"
INBOX_URL = (
    "http://testserver/organizations/baz/inbox/notebook/1/?referrer=notebook-mentioned-slack"
)
PRIVATE_CHANNEL_ID = "GXXXXXXXXX4"
OTHER_CHANNEL_ID = "CXXXXXXXXX5"
PERMALINK = "https://example.slack.com/archives/CXXXXXXXXX3/p1712345678111111"


class AnnouncementTestBase(TestCase):
    def setUp(self) -> None:
        self.integration = self.create_slack_install("slack_staging")
        self.investigation = self.create_notebook(
            organization=self.organization,
            title="Checkout is slow",
            summary="A slow query blocked checkout",
            source={
                "type": "metric_open_period",
                "snapshot": {"monitor": {"name": "Checkout p95 latency"}},
            },
        )
        self.mock_post_message = self.enterContext(
            mock_slack_response("chat_postMessage", body={"ok": True, "ts": ANNOUNCEMENT_TS})
        )
        self.enterContext(self.feature("organizations:investigations-first-class-slack"))

    def create_slack_install(self, provider: str) -> Any:
        return self.create_integration(
            organization=self.organization,
            external_id=f"TXXXXXXXXX-{provider}",
            provider=provider,
            metadata={
                "access_token": "xoxb-xxxxxxxxx-xxxxxxxxxx-xxxxxxxxxxxx",
                "scopes": ["im:history", "im:read"],
            },
        )

    def announce(
        self,
        integration_id: int | None = None,
        *,
        workflow_run_id: str = WORKFLOW_RUN_ID,
        channel_id: str = CHANNEL_ID,
    ) -> None:
        announce_investigation(
            investigation=self.investigation,
            headline="Checkout is slow",
            summary="A slow query blocked checkout",
            workflow_run_id=workflow_run_id,
            integration_id=integration_id or self.integration.id,
            channel_id=channel_id,
        )

    def posts(self) -> list[Mapping[str, Any]]:
        return [call.kwargs for call in self.mock_post_message.call_args_list]

    def create_direct_message_thread(self, *, has_work_object: bool = True) -> NotificationThread:
        """The thread an inbox notification about the investigation started in a DM."""
        thread_key = NOTEBOOK.get_thread_key(subject=self.investigation)
        thread, _ = ThreadingService.store_new_thread(
            threading_config={
                "key_type": thread_key.key_type,
                "key_data": thread_key.key_data,
                "provider_key": NotificationProviderKey.SLACK_STAGING,
                "target_id": SLACK_USER_ID,
                "thread_identifier": DM_TS,
                "provider_data": {
                    "channel_id": DM_CHANNEL_ID,
                    "work_object_url": INBOX_URL if has_work_object else None,
                },
                "object_type": thread_key.object_type,
                "object_id": thread_key.object_id,
                "integration_id": self.integration.id,
            },
            external_message_id=DM_TS,
        )
        return thread


class AnnounceInvestigationTest(AnnouncementTestBase):
    def test_alert_is_posted_in_the_channel_and_remembered(self) -> None:
        self.announce()

        (message,) = self.posts()
        assert message["channel"] == CHANNEL_ID
        assert message["text"] == ""
        assert message["blocks"] is None
        thread = NotificationThread.objects.get(object_id=self.investigation.id)
        assert thread.thread_identifier == ANNOUNCEMENT_TS
        assert thread.target_id == CHANNEL_ID
        assert thread.provider_key == "slack"
        assert thread.provider_data == {
            "announced_run_id": WORKFLOW_RUN_ID,
            "alert_headline": "Checkout is slow",
            "alert_summary": "A slow query blocked checkout",
        }

    def test_nothing_is_posted_without_the_feature(self) -> None:
        with self.feature({"organizations:investigations-first-class-slack": False}):
            self.announce()

        self.mock_post_message.assert_not_called()
        assert not NotificationThread.objects.filter(object_id=self.investigation.id).exists()

    def test_investigation_is_announced_once(self) -> None:
        self.announce()
        self.announce()

        assert len(self.posts()) == 1

    def test_failed_alert_can_be_sent_again(self) -> None:
        self.mock_post_message.side_effect = IntegrationError("ratelimited")

        self.announce()

        assert not NotificationThread.objects.filter(object_id=self.investigation.id).exists()
        self.mock_post_message.side_effect = None

        self.announce()

        assert NotificationThread.objects.filter(object_id=self.investigation.id).count() == 1

    def test_nothing_is_posted_through_the_production_slack_app(self) -> None:
        production = self.create_slack_install("slack")

        self.announce(integration_id=production.id)

        self.mock_post_message.assert_not_called()

    def test_alert_carries_the_investigation_work_object(self) -> None:
        self.announce()

        (message,) = self.posts()
        (entity,) = message["metadata"].to_dict()["entities"]
        assert entity["external_ref"] == {
            "id": f"{self.organization.id}:{self.investigation.id}",
            "type": "investigation",
        }
        assert entity["entity_payload"]["attributes"]["title"]["text"] == "Checkout is slow"
        assert entity["is_refreshable"] is False


class UpdateInvestigationWorkObjectTest(AnnouncementTestBase):
    def setUp(self) -> None:
        super().setUp()
        self.organization.update_option("sentry:first_class_slack_seer_channel", CHANNEL_ID)
        self.mock_update = self.enterContext(
            mock_slack_response("chat_update", body={"ok": True, "ts": ANNOUNCEMENT_TS})
        )

    def test_announcement_is_edited_with_the_latest_work_object(self) -> None:
        self.announce()
        self.investigation.update(title="Checkout is slow because of a lock")

        update_investigation_work_object(investigation=self.investigation)

        update = self.mock_update.call_args.kwargs
        assert update["channel"] == CHANNEL_ID
        assert update["ts"] == ANNOUNCEMENT_TS
        assert update["text"] == ""
        assert update["blocks"] == []
        (entity,) = update["metadata"]["entities"]
        assert entity["external_ref"]["id"] == f"{self.organization.id}:{self.investigation.id}"
        assert entity["entity_payload"]["attributes"]["title"]["text"] == "Checkout is slow"
        assert entity["is_refreshable"] is False

    def test_every_announcement_is_edited(self) -> None:
        self.announce()
        with mock_slack_response("chat_postMessage", body={"ok": True, "ts": LATER_TS}):
            announce_investigation(
                investigation=self.investigation,
                headline="Checkout is slow because of a lock",
                summary="A lock blocked checkout",
                workflow_run_id=LATER_WORKFLOW_RUN_ID,
                integration_id=self.integration.id,
                channel_id=CHANNEL_ID,
            )

        update_investigation_work_object(investigation=self.investigation)

        # Slack doesn't share card contents between messages, so each one is edited.
        assert sorted(call.kwargs["ts"] for call in self.mock_update.call_args_list) == [
            ANNOUNCEMENT_TS,
            LATER_TS,
        ]

    def test_nothing_is_edited_before_the_announcement(self) -> None:
        update_investigation_work_object(investigation=self.investigation)

        self.mock_update.assert_not_called()

    def test_announcements_in_another_channel_are_left_alone(self) -> None:
        self.announce()
        self.organization.update_option("sentry:first_class_slack_seer_channel", "COTHER")

        update_investigation_work_object(investigation=self.investigation)

        self.mock_update.assert_not_called()

    def test_direct_message_card_is_edited_keeping_its_text(self) -> None:
        self.organization.update_option("sentry:first_class_slack_seer_channel", None)
        self.create_direct_message_thread()
        blocks = [{"type": "section", "text": {"type": "mrkdwn", "text": "*You were added*"}}]

        with (
            mock_slack_response(
                "conversations_info", body={"ok": True, "channel": {"is_im": True}}
            ),
            mock_slack_response(
                "conversations_replies",
                body={
                    "ok": True,
                    "messages": [{"ts": DM_TS, "text": "fallback", "blocks": blocks}],
                },
            ),
        ):
            update_investigation_work_object(investigation=self.investigation)

        update = self.mock_update.call_args.kwargs
        assert update["channel"] == DM_CHANNEL_ID
        assert update["ts"] == DM_TS
        assert update["text"] == "fallback"
        assert update["blocks"] == blocks
        (entity,) = update["metadata"]["entities"]
        assert entity["external_ref"]["id"] == f"{self.organization.id}:{self.investigation.id}"
        # The card keeps the tracked inbox link it was sent with.
        assert entity["url"] == INBOX_URL

    def test_direct_message_without_a_card_is_left_alone(self) -> None:
        self.create_direct_message_thread(has_work_object=False)

        update_investigation_work_object(investigation=self.investigation)

        self.mock_update.assert_not_called()

    def test_direct_message_card_is_left_alone_without_history_scope(self) -> None:
        with assume_test_silo_mode_of(Integration):
            self.integration.update(metadata={**self.integration.metadata, "scopes": []})
        self.create_direct_message_thread()

        with mock_slack_response("conversations_replies", body={"ok": True}) as replies:
            update_investigation_work_object(investigation=self.investigation)

        replies.assert_not_called()
        self.mock_update.assert_not_called()

    def test_missing_direct_message_is_skipped(self) -> None:
        self.create_direct_message_thread()

        with (
            mock_slack_response(
                "conversations_info", body={"ok": True, "channel": {"is_im": True}}
            ),
            mock_slack_response("conversations_replies", body={"ok": True, "messages": []}),
        ):
            update_investigation_work_object(investigation=self.investigation)

        self.mock_update.assert_not_called()

    def test_nothing_is_edited_without_the_feature(self) -> None:
        self.announce()

        with self.feature({"organizations:investigations-first-class-slack": False}):
            update_investigation_work_object(investigation=self.investigation)

        self.mock_update.assert_not_called()


class GetVisibleAnnouncementUrlTest(AnnouncementTestBase):
    def url(self, workspace_integration_id: int | None = None) -> str | None:
        return get_visible_announcement_url(
            investigation=self.investigation,
            workspace_integration_id=workspace_integration_id or self.integration.id,
            slack_user_id=SLACK_USER_ID,
        )

    def create_production_install(self, *, external_id: str) -> Any:
        return self.create_integration(
            organization=self.organization,
            external_id=external_id,
            provider="slack",
            metadata={"access_token": "xoxb-xxxxxxxxx-xxxxxxxxxx-xxxxxxxxxxxx"},
        )

    def test_public_channel_announcement_is_linked(self) -> None:
        self.announce()

        with (
            mock_slack_response(
                "conversations_info", body={"ok": True, "channel": {"is_private": False}}
            ),
            mock_slack_response("chat_getPermalink", body={"ok": True, "permalink": PERMALINK}),
        ):
            assert self.url() == PERMALINK

    def test_private_channel_announcement_is_linked_for_members(self) -> None:
        self.announce()

        with (
            mock_slack_response(
                "conversations_info", body={"ok": True, "channel": {"is_private": True}}
            ),
            mock_slack_response(
                "conversations_members", body={"ok": True, "members": [SLACK_USER_ID]}
            ),
            mock_slack_response("chat_getPermalink", body={"ok": True, "permalink": PERMALINK}),
        ):
            assert self.url() == PERMALINK

    def test_private_channel_announcement_is_not_linked_for_others(self) -> None:
        self.announce()

        with (
            mock_slack_response(
                "conversations_info", body={"ok": True, "channel": {"is_private": True}}
            ),
            mock_slack_response("conversations_members", body={"ok": True, "members": ["UOTHER"]}),
        ):
            assert self.url() is None

    def announce_twice(self, *, first_channel_id: str, later_channel_id: str) -> None:
        self.announce(channel_id=first_channel_id)
        with mock_slack_response("chat_postMessage", body={"ok": True, "ts": LATER_TS}):
            self.announce(workflow_run_id=LATER_WORKFLOW_RUN_ID, channel_id=later_channel_id)

    def url_with_private_channel(
        self, workspace_integration_id: int | None = None
    ) -> tuple[str | None, MagicMock]:
        """The URL, with PRIVATE_CHANNEL_ID private and the user in no private channel."""
        with (
            patch(
                "sentry.integrations.slack.workspace.get_conversations_info",
                side_effect=lambda *, integration_id, channel_id: {
                    "channel": {"is_private": channel_id == PRIVATE_CHANNEL_ID}
                },
            ),
            patch("sentry.integrations.slack.workspace.is_channel_member", return_value=False),
            patch(
                "sentry.integrations.slack.workspace.get_permalink", return_value=PERMALINK
            ) as get_permalink,
        ):
            return self.url(workspace_integration_id=workspace_integration_id), get_permalink

    def test_first_announcement_is_linked(self) -> None:
        self.announce_twice(first_channel_id=CHANNEL_ID, later_channel_id=OTHER_CHANNEL_ID)

        url, get_permalink = self.url_with_private_channel()

        assert url == PERMALINK
        get_permalink.assert_called_once_with(
            integration_id=self.integration.id, channel_id=CHANNEL_ID, message_ts=ANNOUNCEMENT_TS
        )

    def test_later_announcement_is_linked_when_the_first_is_not_visible(self) -> None:
        self.announce_twice(first_channel_id=PRIVATE_CHANNEL_ID, later_channel_id=CHANNEL_ID)

        url, get_permalink = self.url_with_private_channel()

        assert url == PERMALINK
        get_permalink.assert_called_once_with(
            integration_id=self.integration.id, channel_id=CHANNEL_ID, message_ts=LATER_TS
        )

    def test_no_announcement_means_no_link(self) -> None:
        assert self.url() is None

    def test_announcement_from_the_other_app_in_the_workspace_is_linked(self) -> None:
        # The staging app announced; the direct message comes from the production app.
        production = self.create_production_install(external_id=self.integration.external_id)
        self.announce()

        url, get_permalink = self.url_with_private_channel(workspace_integration_id=production.id)

        assert url == PERMALINK
        # The staging app looks it up: its bot is in the channel.
        get_permalink.assert_called_once_with(
            integration_id=self.integration.id, channel_id=CHANNEL_ID, message_ts=ANNOUNCEMENT_TS
        )

    def test_announcement_in_another_workspace_is_not_linked(self) -> None:
        other_workspace = self.create_production_install(external_id="TOTHERWORKSPACE")
        self.announce()

        assert self.url(workspace_integration_id=other_workspace.id) is None

    def test_direct_message_threads_are_not_announcements(self) -> None:
        self.create_direct_message_thread()

        assert self.url() is None


class BuildInvestigationThreadContextTest(AnnouncementTestBase):
    def context(
        self, *, organization_id: int | None = None, thread_ts: str = ANNOUNCEMENT_TS
    ) -> str | None:
        return build_investigation_thread_context(
            organization_id=organization_id or self.organization.id,
            integration_id=self.integration.id,
            channel_id=CHANNEL_ID,
            thread_ts=thread_ts,
        )

    def test_alert_thread_describes_its_investigation(self) -> None:
        self.announce()

        context = self.context()

        assert context is not None
        assert f'Seer investigation {self.investigation.id}, "Checkout is slow"' in context
        assert self.investigation.get_absolute_url() in context
        assert "Summary: A slow query blocked checkout" in context

    def test_other_threads_have_no_context(self) -> None:
        self.announce()

        assert self.context(thread_ts="1712345678.999999") is None

    def test_investigation_of_another_organization_is_not_described(self) -> None:
        self.announce()

        assert self.context(organization_id=self.create_organization().id) is None
