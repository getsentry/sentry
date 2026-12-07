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
)
from sentry.shared_integrations.exceptions import IntegrationError
from sentry.testutils.cases import TestCase
from sentry.testutils.silo import assume_test_silo_mode_of
from tests.sentry.integrations.slack.utils.test_mock_slack_response import mock_slack_response

ANNOUNCEMENT_TS = "1712345678.111111"
CHANNEL_ID = "CXXXXXXXXX3"
WORKFLOW_RUN_ID = "11111111-1111-4111-8111-111111111111"


class AnnounceInvestigationTest(TestCase):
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
