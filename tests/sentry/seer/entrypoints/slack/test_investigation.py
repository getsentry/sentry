from collections.abc import Mapping
from typing import Any
from uuid import uuid4

from sentry.constants import ObjectStatus
from sentry.integrations.constants import SlackScope
from sentry.investigations.models import WorkflowRun
from sentry.notifications.models.notificationthread import NotificationThread
from sentry.seer.entrypoints.slack.investigation import (
    announce_investigation,
    finish_investigation_announcement,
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
            workflow_run_id=WORKFLOW_RUN_ID,
            integration_id=integration_id or self.integration.id,
            channel_id=CHANNEL_ID,
        )

    def finish(self, workflow_run_id: str = WORKFLOW_RUN_ID) -> None:
        finish_investigation_announcement(
            investigation_id=self.investigation.id,
            organization_id=self.organization.id,
            workflow_run_id=workflow_run_id,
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
        assert message["text"] == "Checkout is slow"
        thread = NotificationThread.objects.get(object_id=self.investigation.id)
        assert thread.thread_identifier == ANNOUNCEMENT_TS
        assert thread.target_id == CHANNEL_ID
        assert thread.provider_key == "slack"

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

    def test_finishing_the_run_removes_the_working_reaction_once(self) -> None:
        run = self.create_run("running")
        self.announce()
        run.update(checkpoint={"status": "succeeded"})

        self.finish()
        self.finish()

        self.mock_remove_reaction.assert_called_once_with(
            channel=CHANNEL_ID, timestamp=ANNOUNCEMENT_TS, name="thought_balloon"
        )
        assert self.thread_state() == {
            "announced_run_id": WORKFLOW_RUN_ID,
            "working_reaction": False,
        }

    def test_finishing_another_run_leaves_the_reaction(self) -> None:
        self.create_run("running")
        self.announce()

        self.finish(workflow_run_id=str(uuid4()))

        self.mock_remove_reaction.assert_not_called()
        assert self.thread_state()["working_reaction"] is True

    def test_finishing_a_run_whose_alert_had_no_reaction_removes_nothing(self) -> None:
        self.create_run("succeeded")
        self.announce()

        self.finish()

        self.mock_remove_reaction.assert_not_called()

    def test_finishing_after_the_slack_install_is_disabled_forgets_the_reaction(self) -> None:
        self.create_run("running")
        self.announce()
        with assume_test_silo_mode_of(type(self.integration)):
            self.integration.update(status=ObjectStatus.DISABLED)

        self.finish()

        self.mock_remove_reaction.assert_not_called()
        assert self.thread_state()["working_reaction"] is False

    def test_alert_carries_the_investigation_work_object(self) -> None:
        self.announce()

        (message,) = self.posts()
        (entity,) = message["metadata"].to_dict()["entities"]
        assert entity["external_ref"] == {
            "id": f"{self.organization.id}:{self.investigation.id}",
            "type": "investigation",
        }
        assert entity["entity_payload"]["attributes"]["title"]["text"] == "Checkout is slow"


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
        assert update["text"] == "Checkout is slow because of a lock"
        (entity,) = update["metadata"]["entities"]
        assert entity["external_ref"]["id"] == f"{self.organization.id}:{self.investigation.id}"
        assert (
            entity["entity_payload"]["attributes"]["title"]["text"]
            == "Checkout is slow because of a lock"
        )

    def test_every_announcement_is_edited(self) -> None:
        self.announce()
        with mock_slack_response("chat_postMessage", body={"ok": True, "ts": LATER_TS}):
            announce_investigation(
                investigation=self.investigation,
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
