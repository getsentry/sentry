from collections.abc import Mapping
from typing import Any
from unittest.mock import MagicMock, patch
from uuid import uuid4

from sentry.integrations.constants import SlackScope
from sentry.investigations.models import WorkflowRun
from sentry.notifications.models.notificationthread import NotificationThread
from sentry.notifications.platform.tracking import NotificationLink
from sentry.notifications.platform.types import NotificationSource
from sentry.seer.entrypoints.slack.investigation import (
    announce_investigation,
    update_investigation_work_object,
)
from sentry.shared_integrations.exceptions import IntegrationError
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.options import override_options
from tests.sentry.integrations.slack.utils.test_mock_slack_response import mock_slack_response

ANNOUNCEMENT_TS = "1712345678.111111"
CHANNEL_ID = "CXXXXXXXXX3"
WORKFLOW_RUN_ID = "11111111-1111-4111-8111-111111111111"
LATER_TS = "1712345999.222222"
LATER_WORKFLOW_RUN_ID = "22222222-2222-4222-8222-222222222222"
TRACKING_ENABLED = {
    "notifications.tracking.sources": [NotificationSource.SEER_INVESTIGATION_ANNOUNCEMENT]
}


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
        self.mock_add_reaction = self.enterContext(
            mock_slack_response("reactions_add", body={"ok": True})
        )
        self.mock_remove_reaction = self.enterContext(
            mock_slack_response("reactions_remove", body={"ok": True})
        )
        self.enterContext(self.feature("organizations:investigations-first-class-slack"))

    def create_slack_install(self, provider: str) -> Any:
        return self.create_integration(
            organization=self.organization,
            external_id=f"TXXXXXXXXX-{provider}",
            provider=provider,
            metadata={
                "access_token": "xoxb-xxxxxxxxx-xxxxxxxxxx-xxxxxxxxxxxx",
                "scopes": [SlackScope.REACTIONS_WRITE],
            },
        )

    def create_run(self, status: str) -> WorkflowRun:
        return WorkflowRun.objects.create(
            uuid=WORKFLOW_RUN_ID,
            organization=self.organization,
            user_id=self.user.id,
            request_id=uuid4(),
            definition={},
            checkpoint={"status": status},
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

    def thread_state(self) -> Mapping[str, Any]:
        return NotificationThread.objects.get(object_id=self.investigation.id).provider_data

    def posts(self) -> list[Mapping[str, Any]]:
        return [call.kwargs for call in self.mock_post_message.call_args_list]


class AnnounceInvestigationTest(AnnouncementTestBase):
    def test_alert_is_posted_in_the_channel_and_remembered(self) -> None:
        self.announce()

        (message,) = self.posts()
        assert message["channel"] == CHANNEL_ID
        assert message["text"] == "Seer looked into the Checkout p95 latency alert"
        thread = NotificationThread.objects.get(object_id=self.investigation.id)
        assert thread.thread_identifier == ANNOUNCEMENT_TS
        assert thread.target_id == CHANNEL_ID
        assert thread.provider_key == "slack"
        assert thread.provider_data == {
            "announced_run_id": WORKFLOW_RUN_ID,
            "alert_headline": "Checkout is slow",
            "alert_summary": "A slow query blocked checkout",
            "working_reaction": True,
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

    def test_alert_gets_the_working_reaction_while_the_run_is_going(self) -> None:
        self.create_run("running")

        self.announce()

        self.mock_add_reaction.assert_called_once_with(
            channel=CHANNEL_ID, timestamp=ANNOUNCEMENT_TS, name="thought_balloon"
        )
        assert self.thread_state()["working_reaction"] is True

    def test_alert_for_a_finished_run_gets_no_reaction(self) -> None:
        self.create_run("succeeded")

        self.announce()

        assert len(self.posts()) == 1
        self.mock_add_reaction.assert_not_called()
        assert self.thread_state()["working_reaction"] is False

    def test_alert_that_is_not_posted_gets_no_reaction(self) -> None:
        self.create_run("running")
        self.mock_post_message.side_effect = IntegrationError("ratelimited")

        self.announce()

        self.mock_add_reaction.assert_not_called()

    def test_alert_carries_the_investigation_work_object(self) -> None:
        self.announce()

        (message,) = self.posts()
        (entity,) = message["metadata"].to_dict()["entities"]
        assert entity["external_ref"] == {
            "id": f"{self.organization.id}:{self.investigation.id}",
            "type": "investigation",
        }
        assert entity["entity_payload"]["attributes"]["title"]["text"] == "Checkout is slow"

    @override_options(TRACKING_ENABLED)
    @patch("sentry.seer.entrypoints.slack.investigation.record_sent")
    def test_alert_with_a_work_object_records_no_links(self, mock_record_sent: MagicMock) -> None:
        self.announce()

        assert mock_record_sent.call_args.kwargs["links"] == set()

    @override_options(TRACKING_ENABLED)
    @patch("sentry.seer.entrypoints.slack.investigation.record_sent")
    @patch(
        "sentry.integrations.slack.work_objects.investigations.build_investigation_entity",
        side_effect=ValueError,
    )
    def test_alert_without_a_work_object_records_its_link(
        self, _mock_entity: MagicMock, mock_record_sent: MagicMock
    ) -> None:
        self.announce()

        assert mock_record_sent.call_args.kwargs["links"] == {NotificationLink.INVESTIGATION}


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
        assert update["text"] == "Seer looked into the Checkout p95 latency alert"
        (entity,) = update["metadata"]["entities"]
        assert entity["external_ref"]["id"] == f"{self.organization.id}:{self.investigation.id}"
        assert entity["entity_payload"]["attributes"]["title"]["text"] == "Checkout is slow"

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

    def test_finished_run_has_its_working_reaction_removed_once(self) -> None:
        run = self.create_run("running")
        self.announce()
        run.update(checkpoint={"status": "succeeded"})

        update_investigation_work_object(investigation=self.investigation)
        update_investigation_work_object(investigation=self.investigation)

        self.mock_remove_reaction.assert_called_once_with(
            channel=CHANNEL_ID, timestamp=ANNOUNCEMENT_TS, name="thought_balloon"
        )
        assert self.thread_state()["announced_run_id"] == WORKFLOW_RUN_ID
        assert self.thread_state()["working_reaction"] is False

    def test_running_run_keeps_its_working_reaction(self) -> None:
        self.create_run("running")
        self.announce()

        update_investigation_work_object(investigation=self.investigation)

        self.mock_update.assert_called_once()
        self.mock_remove_reaction.assert_not_called()
        assert self.thread_state()["working_reaction"] is True

    def test_alert_without_a_working_reaction_has_nothing_removed(self) -> None:
        self.create_run("succeeded")
        self.announce()

        update_investigation_work_object(investigation=self.investigation)

        self.mock_remove_reaction.assert_not_called()
