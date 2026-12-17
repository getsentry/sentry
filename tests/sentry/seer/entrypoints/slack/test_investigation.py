from collections.abc import Mapping
from typing import Any

from sentry.integrations.slack.default_channel import SLACK_DEFAULT_CHANNEL_OPTION
from sentry.notifications.models.notificationthread import NotificationThread
from sentry.seer.entrypoints.slack.investigation import (
    announce_investigation,
    build_investigation_thread_context,
    get_investigation_channel,
    get_investigation_integration_id,
    update_investigation_work_object,
)
from sentry.shared_integrations.exceptions import IntegrationError
from sentry.testutils.cases import TestCase
from tests.sentry.integrations.slack.utils.test_mock_slack_response import mock_slack_response

ANNOUNCEMENT_TS = "1712345678.111111"
CHANNEL_ID = "CXXXXXXXXX3"
WORKFLOW_RUN_ID = "11111111-1111-4111-8111-111111111111"
LATER_TS = "1712345999.222222"
LATER_WORKFLOW_RUN_ID = "22222222-2222-4222-8222-222222222222"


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
            metadata={"access_token": "xoxb-xxxxxxxxx-xxxxxxxxxx-xxxxxxxxxxxx"},
        )

    def announce(self, integration_id: int | None = None) -> None:
        announce_investigation(
            investigation=self.investigation,
            headline="Checkout is slow",
            summary="A slow query blocked checkout",
            workflow_run_id=WORKFLOW_RUN_ID,
            integration_id=integration_id or self.integration.id,
            channel_id=CHANNEL_ID,
        )

    def posts(self) -> list[Mapping[str, Any]]:
        return [call.kwargs for call in self.mock_post_message.call_args_list]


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

    def test_alert_is_posted_through_the_production_slack_app(self) -> None:
        production = self.create_slack_install("slack")

        self.announce(integration_id=production.id)

        (message,) = self.posts()
        assert message["channel"] == CHANNEL_ID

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

    def test_nothing_is_edited_without_the_feature(self) -> None:
        self.announce()

        with self.feature({"organizations:investigations-first-class-slack": False}):
            update_investigation_work_object(investigation=self.investigation)

        self.mock_update.assert_not_called()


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


class GetInvestigationChannelTest(AnnouncementTestBase):
    def test_seer_channel_falls_back_to_the_default_slack_channel(self) -> None:
        assert get_investigation_channel(organization=self.organization) is None

        self.organization.update_option(
            SLACK_DEFAULT_CHANNEL_OPTION,
            {"integration_id": self.integration.id, "channel_id": "CDEFAULT", "channel_name": "a"},
        )
        assert get_investigation_channel(organization=self.organization) == "CDEFAULT"

        self.organization.update_option("sentry:first_class_slack_seer_channel", CHANNEL_ID)
        assert get_investigation_channel(organization=self.organization) == CHANNEL_ID

    def test_seer_channel_posts_through_production_over_staging(self) -> None:
        self.organization.update_option("sentry:first_class_slack_seer_channel", CHANNEL_ID)
        assert get_investigation_integration_id(organization=self.organization) == (
            self.integration.id
        )

        production = self.create_slack_install("slack")
        assert get_investigation_integration_id(organization=self.organization) == production.id

    def test_default_slack_channel_posts_through_its_own_install(self) -> None:
        self.create_slack_install("slack")
        self.organization.update_option(
            SLACK_DEFAULT_CHANNEL_OPTION,
            {"integration_id": self.integration.id, "channel_id": "CDEFAULT", "channel_name": "a"},
        )
        assert get_investigation_integration_id(organization=self.organization) == (
            self.integration.id
        )

    def test_no_slack_install(self) -> None:
        organization = self.create_organization()
        organization.update_option("sentry:first_class_slack_seer_channel", CHANNEL_ID)
        assert get_investigation_integration_id(organization=organization) is None
