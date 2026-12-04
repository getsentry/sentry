from collections.abc import Mapping
from typing import Any
from unittest.mock import patch
from uuid import uuid4

from sentry.investigations.models import (
    InvestigationOrchestrationEventStatus,
    InvestigationOrchestrationRun,
)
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
        self.mock_update = self.enterContext(mock_slack_response("chat_update", body={"ok": True}))
        self.mock_set_status = self.enterContext(
            mock_slack_response("assistant_threads_setStatus", body={"ok": True})
        )
        self.mock_refresh = self.enterContext(
            patch("sentry.seer.entrypoints.operator.process_investigation_updates.apply_async")
        )
        self.mock_post_message = self.enterContext(
            mock_slack_response("chat_postMessage", body={"ok": True, "ts": ANNOUNCEMENT_TS})
        )

    def set_title(self, title: str, status: str = "completed") -> None:
        self.set_run(projection={"report": {"metadata": {"status": status, "title": title}}})
        self.orchestration_run.refresh_from_db()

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

    def add_notification(self, sequence: int, text: str) -> None:
        self.create_investigation_orchestration_event(
            orchestration_run=self.orchestration_run,
            event_id=uuid4(),
            sequence=sequence,
            type="notification_requested",
            application_status=InvestigationOrchestrationEventStatus.APPLIED,
            payload={
                "generation": 1,
                "payload": {"key": f"k{sequence}", "text": text},
            },
        )
        self.set_run(last_event_sequence=sequence)

    def update(self) -> None:
        SlackInvestigationEntrypoint.on_investigation_update(
            cache_payload=None, run=self.orchestration_run
        )

    def posts(self) -> list[Mapping[str, Any]]:
        return [call.kwargs for call in self.mock_post_message.call_args_list]

    def replies(self) -> list[Mapping[str, Any]]:
        return [post for post in self.posts() if post.get("thread_ts")]

    def edits(self) -> list[str]:
        """The message text of each edit of the announcement."""
        return [
            edit.kwargs["blocks"][0].to_dict()["text"]["text"]
            for edit in self.mock_update.call_args_list
        ]

    def statuses(self) -> list[tuple[str, list[str] | None]]:
        return [
            (call.kwargs["status"], call.kwargs.get("loading_messages"))
            for call in self.mock_set_status.call_args_list
        ]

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

    def test_announcement_carries_a_title_seer_already_wrote(self) -> None:
        self.set_title("Export Job Starves Checkout Pool")

        self.announce()

        assert self.posts()[0]["text"] == "Export Job Starves Checkout Pool"

    def test_title_is_edited_once_when_seer_finishes_the_title(self) -> None:
        self.announce()
        self.set_title("Export Job Starves Checkout Pool")

        self.update()
        self.update()

        (edit,) = self.mock_update.call_args_list
        section, actions = [block.to_dict() for block in edit.kwargs["blocks"]]
        assert (edit.kwargs["channel"], edit.kwargs["ts"]) == (CHANNEL_ID, ANNOUNCEMENT_TS)
        assert edit.kwargs["text"] == "Export Job Starves Checkout Pool"
        assert section["text"]["text"] == "*Export Job Starves Checkout Pool*"
        assert actions["elements"][0]["text"]["text"] == "View investigation"

    def test_title_seer_is_still_writing_is_not_shown(self) -> None:
        self.announce()
        self.set_title("Export Job St", status="generating")

        self.update()

        self.mock_update.assert_not_called()

    def test_hypotheses_changing_does_not_edit_the_announcement(self) -> None:
        self.announce()
        self.set_run(
            projection={"hypotheses": [{"statement": "Exports", "effectiveStatus": "supported"}]}
        )

        self.update()

        self.mock_update.assert_not_called()

    def test_finished_investigation_gets_its_summary_description_under_the_title(self) -> None:
        self.announce()
        self.set_title("Export Job Starves Checkout Pool")
        Notebook.objects.filter(id=self.investigation.id).update(
            summary="Exports starved the checkout pool",
            summary_description="A reports export held every <payments-db> connection",
        )
        self.set_run(status=InvestigationOrchestrationStatus.COMPLETED)

        self.update()
        self.update()

        assert self.edits() == [
            "*Export Job Starves Checkout Pool*\n"
            "A reports export held every &lt;payments-db&gt; connection"
        ]

    def test_finished_investigation_without_a_description_gets_its_summary(self) -> None:
        self.announce()
        Notebook.objects.filter(id=self.investigation.id).update(
            summary="Exports starved the checkout pool"
        )
        self.set_run(status=InvestigationOrchestrationStatus.COMPLETED)

        self.update()

        assert self.edits() == [
            "*Investigated Checkout p95 latency*\nExports starved the checkout pool"
        ]

    def test_run_that_stops_without_finishing_says_so_and_gets_no_summary(self) -> None:
        self.announce()
        self.set_title("Export Job Starves Checkout Pool")
        Notebook.objects.filter(id=self.investigation.id).update(summary="Half a conclusion")
        self.set_run(status=InvestigationOrchestrationStatus.CANCELLED)

        self.update()

        assert self.edits() == ["*Stopped investigating Checkout p95 latency*"]

    def test_failed_edit_is_tried_again_and_does_not_hold_up_updates(self) -> None:
        thread = self.announce()
        announced = thread.provider_data["announced"]
        self.set_title("Export Job Starves Checkout Pool")
        self.add_notification(8, "Likely cause: pool exhausted.")
        self.mock_update.side_effect = IntegrationError("ratelimited")

        self.update()

        thread.refresh_from_db()
        assert thread.provider_data["announced"] == announced
        assert [reply["text"] for reply in self.replies()] == ["Likely cause: pool exhausted."]
        self.mock_update.side_effect = None

        self.update()
        self.update()

        thread.refresh_from_db()
        assert thread.provider_data["announced"] == ["Export Job Starves Checkout Pool", None]
        assert self.mock_update.call_count == 2

    def test_thread_status_is_the_tool_call_seer_is_on(self) -> None:
        self.announce()
        self.set_run(
            phase=InvestigationOrchestrationPhase.BROAD_SCAN,
            projection={"broadScan": {"toolActivity": []}},
        )
        self.update()
        self.set_run(
            projection={
                "broadScan": {
                    "toolActivity": [
                        {"title": "Listing organization releases", "status": "completed"},
                        {"title": "Querying spans for span.op:db.connection.", "status": "running"},
                    ]
                }
            }
        )
        self.update()
        self.set_run(
            phase=InvestigationOrchestrationPhase.REPORTING,
            projection={
                "broadScan": {"toolActivity": [{"title": "Listing releases", "status": "running"}]},
                "report": {"currentBlockToolActivity": [{"title": "Querying logs"}]},
            },
        )
        self.update()

        assert self.statuses() == [
            ("is gathering context...", ["Gathering context"]),
            ("is gathering context...", ["Querying spans for span.op:db.connection"]),
            ("is writing up the conclusion...", ["Querying logs"]),
        ]
        assert self.mock_set_status.call_args.kwargs["thread_ts"] == ANNOUNCEMENT_TS

    def test_thread_status_prefers_a_call_still_running_on_a_hypothesis_being_checked(self) -> None:
        self.announce()
        self.set_run(
            projection={
                "hypotheses": [
                    {
                        "effectiveStatus": "investigating",
                        "verificationSteps": [{"title": "Compare releases"}],
                        "toolActivity": [
                            {"title": "Querying spans", "status": "completed"},
                            {"title": "Searching code in checkout-api", "status": "running"},
                        ],
                    },
                    {
                        "effectiveStatus": "investigating",
                        "toolActivity": [{"title": "Listing deploys", "status": "completed"}],
                    },
                    {
                        "effectiveStatus": "refuted",
                        "toolActivity": [{"title": "Querying logs", "status": "running"}],
                    },
                ]
            }
        )

        self.update()

        assert self.statuses() == [
            ("is verifying hypotheses...", ["Searching code in checkout-api"])
        ]

    def test_thread_status_falls_back_to_the_phase_before_any_tool_call(self) -> None:
        self.announce()
        self.set_run(
            projection={
                "hypotheses": [
                    {"effectiveStatus": "investigating", "verificationSteps": [{"title": "Check"}]}
                ]
            }
        )

        self.update()

        assert self.statuses() == [("is verifying hypotheses...", ["Verifying hypotheses"])]

    def test_long_thread_status_is_cut(self) -> None:
        self.announce()
        self.set_run(
            phase=InvestigationOrchestrationPhase.BROAD_SCAN,
            projection={"broadScan": {"toolActivity": [{"title": "Querying " + "spans " * 40}]}},
        )

        self.update()

        line = "Querying spans spans spans spans spans spans sp..."
        assert len(line) == 50
        assert self.statuses() == [("is gathering context...", [line])]

    def test_unchanged_thread_status_is_sent_again_only_before_slack_drops_it(self) -> None:
        self.announce()
        clock = "sentry.seer.entrypoints.slack.investigation.time.time"
        with patch(clock, return_value=1000.0):
            self.update()
            self.update()
        with patch(clock, return_value=1089.0):
            self.update()
        assert len(self.statuses()) == 1
        with patch(clock, return_value=1091.0):
            self.update()

        assert len(self.statuses()) == 2

    def test_each_thread_status_schedules_its_own_renewal(self) -> None:
        self.announce()

        self.update()
        self.update()

        self.mock_refresh.assert_called_once_with(
            kwargs={"investigation_id": self.investigation.id}, countdown=90
        )

    def test_thread_status_is_set_again_after_a_reply_clears_it(self) -> None:
        self.announce()
        self.update()
        self.add_notification(8, "Likely cause: pool exhausted.")

        self.update()

        assert len(self.replies()) == 1
        assert len(self.statuses()) == 2

    def test_thread_status_is_cleared_once_when_the_run_stops(self) -> None:
        self.announce()
        self.update()
        self.set_run(status=InvestigationOrchestrationStatus.CANCELLED)

        self.update()
        self.update()

        assert [status for status, _ in self.statuses()] == ["is forming hypotheses...", ""]
        assert self.mock_refresh.call_count == 1

    def test_run_that_was_never_given_a_status_is_not_cleared(self) -> None:
        self.announce()
        self.set_run(status=InvestigationOrchestrationStatus.COMPLETED)

        self.update()

        self.mock_set_status.assert_not_called()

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

    def test_updates_are_replied_in_order_once_from_the_start_of_the_run(self) -> None:
        self.add_notification(5, "Found before the announcement.")
        self.set_announce_channel()
        self.update()
        self.add_notification(8, "Ruled out the 14:00 deploy <!channel>.")
        self.add_notification(10, "Likely cause: `payments-db` pool is exhausted.")

        self.update()
        self.update()

        assert [(reply["thread_ts"], reply["text"]) for reply in self.replies()] == [
            (ANNOUNCEMENT_TS, "Found before the announcement."),
            (ANNOUNCEMENT_TS, "Ruled out the 14:00 deploy &lt;!channel&gt;."),
            (ANNOUNCEMENT_TS, "Likely cause: `payments-db` pool is exhausted."),
        ]
        (thread,) = NotificationThread.objects.filter(object_id=self.investigation.id)
        assert thread.provider_data["last_update_sequence"] == 10

    def test_a_failed_reply_is_retried_before_later_updates(self) -> None:
        thread = self.announce()
        self.add_notification(8, "First.")
        self.add_notification(9, "Second.")
        self.mock_post_message.side_effect = IntegrationError("ratelimited")

        self.update()

        thread.refresh_from_db()
        assert "last_update_sequence" not in thread.provider_data
        self.mock_post_message.side_effect = None

        self.update()

        assert [reply["text"] for reply in self.replies()] == ["First.", "First.", "Second."]

    def test_completed_run_gets_its_conclusion_after_the_updates_once(self) -> None:
        self.announce()
        self.add_notification(8, "Likely cause: pool exhausted.")
        Notebook.objects.filter(id=self.investigation.id).update(summary="The pool ran out")
        self.set_run(status=InvestigationOrchestrationStatus.COMPLETED)

        self.update()
        self.update()

        assert [reply["text"] for reply in self.replies()] == [
            "Likely cause: pool exhausted.",
            "Seer finished the investigation",
        ]

    def test_updates_stop_when_the_feature_is_turned_off(self) -> None:
        self.announce()
        self.add_notification(8, "Likely cause: pool exhausted.")

        with self.feature({"organizations:investigations-first-class-slack": False}):
            self.update()

        assert self.replies() == []
