from collections.abc import Mapping
from typing import Any

from sentry.investigations.models.orchestration import InvestigationOrchestrationStatus
from sentry.notifications.models.notificationthread import NotificationThread
from sentry.seer.entrypoints.slack.investigation import announce_investigation
from sentry.shared_integrations.exceptions import IntegrationError
from sentry.testutils.cases import TestCase
from tests.sentry.integrations.slack.utils.test_mock_slack_response import mock_slack_response

ANNOUNCEMENT_TS = "1712345678.111111"
CHANNEL_ID = "CXXXXXXXXX3"


class AnnounceInvestigationTest(TestCase):
    def setUp(self) -> None:
        self.integration = self.create_slack_install("slack_staging")
        self.investigation = self.create_notebook(
            organization=self.organization,
            title="Checkout is slow",
            source={
                "type": "metric_open_period",
                "snapshot": {"monitor": {"name": "Checkout p95 latency"}},
            },
        )
        self.orchestration_run = self.create_investigation_orchestration_run(
            investigation=self.investigation, status=InvestigationOrchestrationStatus.PROCESSING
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
            run=self.orchestration_run,
            integration_id=integration_id or self.integration.id,
            channel_id=CHANNEL_ID,
        )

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
