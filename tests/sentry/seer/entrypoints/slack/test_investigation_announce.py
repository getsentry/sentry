from collections.abc import Mapping
from typing import Any
from unittest.mock import patch

from sentry.investigations.models import InvestigationOrchestrationRun
from sentry.investigations.models.orchestration import (
    InvestigationOrchestrationPhase,
    InvestigationOrchestrationStatus,
)
from sentry.notebooks.models import Notebook
from sentry.notebooks.models.notebook import NotebookSourceType
from sentry.notifications.models.notificationthread import NotificationThread
from sentry.seer.entrypoints.slack.investigation import (
    ANNOUNCE_CHANNEL_OPTION,
    SlackInvestigationCachePayload,
    SlackInvestigationEntrypoint,
    _get_investigation_thread,
    announce_investigation,
)
from sentry.shared_integrations.exceptions import IntegrationError
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.features import with_feature
from tests.sentry.integrations.slack.utils.test_mock_slack_response import mock_slack_response

FEATURES = [
    "organizations:investigations",
    "organizations:investigations-slack",
    "organizations:investigations-first-class-slack",
]
ANNOUNCEMENT_TS = "1712345678.111111"
CHANNEL_ID = "CXXXXXXXXX3"
INVESTIGATING_TEXT = "Investigating Checkout p95 latency"


@with_feature(FEATURES)
class AnnounceInvestigationTest(TestCase):
    def setUp(self) -> None:
        self.integration = self.create_integration(
            organization=self.organization,
            external_id="TXXXXXXXXX3",
            provider="slack_staging",
            metadata={"access_token": "xoxb-xxxxxxxxx-xxxxxxxxxx-xxxxxxxxxxxx"},
        )
        self.investigation = self.create_notebook(
            organization=self.organization,
            source_type=NotebookSourceType.METRIC_OPEN_PERIOD,
            source={
                "type": "metric_open_period",
                "snapshot": {"monitor": {"name": "Checkout p95 latency"}},
            },
            source_key="open-period",
            source_revision=1,
        )
        self.orchestration_run = self.create_investigation_orchestration_run(
            investigation=self.investigation,
            phase=InvestigationOrchestrationPhase.INVESTIGATING,
            status=InvestigationOrchestrationStatus.PROCESSING,
            last_event_sequence=7,
        )
        self.mock_post_message = self.enterContext(
            mock_slack_response("chat_postMessage", body={"ok": True, "ts": ANNOUNCEMENT_TS})
        )

    def set_announce_channel(self) -> None:
        self.organization.update_option(
            ANNOUNCE_CHANNEL_OPTION,
            {"integration_id": self.integration.id, "channel_id": CHANNEL_ID},
        )

    def set_run(self, **values: Any) -> None:
        InvestigationOrchestrationRun.objects.filter(id=self.orchestration_run.id).update(**values)

    def announce(self) -> NotificationThread:
        announce_investigation(
            run=self.orchestration_run, integration_id=self.integration.id, channel_id=CHANNEL_ID
        )
        return NotificationThread.objects.get(object_id=self.investigation.id)

    def update(self) -> None:
        SlackInvestigationEntrypoint.on_investigation_update(
            cache_payload=None, run=self.orchestration_run
        )

    def posts(self) -> list[Mapping[str, Any]]:
        return [call.kwargs for call in self.mock_post_message.call_args_list]

    def test_announcement_is_a_title_and_a_button(self) -> None:
        thread = self.announce()

        (message,) = self.posts()
        section, actions = [block.to_dict() for block in message["blocks"]]
        (button,) = actions["elements"]
        assert message["channel"] == CHANNEL_ID
        assert message["text"] == INVESTIGATING_TEXT
        assert section["text"]["text"] == f"*{INVESTIGATING_TEXT}*"
        assert button["text"]["text"] == "View investigation"
        assert button["url"].startswith(self.investigation.get_absolute_url())
        assert thread.thread_identifier == ANNOUNCEMENT_TS
        assert thread.provider_data["live_updates"] is True
        assert thread.provider_key == "slack_staging"

    def test_announcement_without_a_monitor_uses_the_investigation_title(self) -> None:
        Notebook.objects.filter(id=self.investigation.id).update(
            source={"type": "manual"}, title="Checkout is slow"
        )
        self.orchestration_run.investigation.refresh_from_db()

        self.announce()

        assert self.posts()[0]["text"] == "Investigating Checkout is slow"

    def test_running_metric_investigation_is_announced_once_in_the_organizations_channel(
        self,
    ) -> None:
        self.set_announce_channel()

        self.update()
        self.update()

        (message,) = self.posts()
        assert message["channel"] == CHANNEL_ID

    def test_failed_announcement_is_tried_again_on_the_next_update(self) -> None:
        self.set_announce_channel()
        self.mock_post_message.side_effect = IntegrationError("ratelimited")

        self.update()

        assert not NotificationThread.objects.filter(object_id=self.investigation.id).exists()
        self.mock_post_message.side_effect = None

        self.update()

        assert NotificationThread.objects.filter(object_id=self.investigation.id).count() == 1

    def test_no_channel_is_chosen_so_nothing_is_announced(self) -> None:
        self.update()
        self.organization.update_option(ANNOUNCE_CHANNEL_OPTION, {"channel_id": CHANNEL_ID})
        self.update()

        self.mock_post_message.assert_not_called()

    def test_finished_run_is_not_announced(self) -> None:
        self.set_announce_channel()
        self.set_run(status=InvestigationOrchestrationStatus.COMPLETED)

        self.update()

        self.mock_post_message.assert_not_called()

    def test_investigation_no_metric_started_is_not_announced(self) -> None:
        self.set_announce_channel()
        Notebook.objects.filter(id=self.investigation.id).update(
            source_type=NotebookSourceType.MANUAL, source_key=None, source_revision=None
        )

        self.update()

        self.mock_post_message.assert_not_called()

    def test_investigation_started_from_slack_is_not_announced(self) -> None:
        self.set_announce_channel()
        cache_payload = SlackInvestigationCachePayload(
            organization_id=self.organization.id,
            integration_id=self.integration.id,
            channel_id="CXXXXXXXXX4",
            thread_ts="1712345678.000001",
            alert_message_ts="1712345678.000001",
            slack_user_id="UXXXXXXXXX1",
        )

        # The status message in the clicked thread needs more of the alert than this fixture has.
        with patch.object(SlackInvestigationEntrypoint, "_update_investigation_status"):
            SlackInvestigationEntrypoint.on_investigation_update(
                cache_payload=cache_payload, run=self.orchestration_run
            )

        assert [post for post in self.posts() if not post.get("thread_ts")] == []

    def test_investigation_started_from_slack_is_not_announced_after_its_cache_expires(
        self,
    ) -> None:
        self.set_announce_channel()
        thread = _get_investigation_thread(
            investigation_id=self.investigation.id,
            integration_id=self.integration.id,
            channel_id="CXXXXXXXXX4",
            thread_ts="1712345678.000001",
        )
        thread.update(provider_data={"started_sent": True, "status_message_ts": "1712345678.2"})

        self.update()

        assert [post for post in self.posts() if not post.get("thread_ts")] == []

    def test_nothing_is_announced_through_the_production_slack_app(self) -> None:
        production = self.create_integration(
            organization=self.organization,
            external_id="TXXXXXXXXX4",
            provider="slack",
            metadata={"access_token": "xoxb-xxxxxxxxx-xxxxxxxxxx-xxxxxxxxxxxx"},
        )
        self.organization.update_option(
            ANNOUNCE_CHANNEL_OPTION, {"integration_id": production.id, "channel_id": CHANNEL_ID}
        )

        self.update()

        self.mock_post_message.assert_not_called()

    def test_nothing_is_announced_when_the_feature_is_off(self) -> None:
        self.set_announce_channel()

        with self.feature({"organizations:investigations-first-class-slack": False}):
            self.update()

        self.mock_post_message.assert_not_called()
