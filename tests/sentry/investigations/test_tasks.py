from typing import Any
from unittest.mock import patch
from uuid import uuid4

from sentry.anomaly_detection.contracts import ChangeType, Metric, SeriesKey, Signal
from sentry.investigations.models import WorkflowNodeRun, WorkflowRun, WorkflowRunEvent
from sentry.investigations.tasks import (
    handle_alert_events,
    handle_card_events,
    handle_workflow_run_events,
    record_participant_inbox_items,
)
from sentry.notebooks.models import NotebookWorkflowRun
from sentry.notifications.models.inboxitem import InboxItem
from sentry.notifications.models.notificationthread import NotificationThread
from sentry.seer.entrypoints.slack.investigation import _get_announcement_lock
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.datetime import freeze_time
from tests.sentry.anomaly_detection.test_helpers import SLOWDOWN_CHECKED_AT, store_slowdown
from tests.sentry.integrations.slack.utils.test_mock_slack_response import mock_slack_response

HANDLE_ALERT_EVENTS = "sentry.investigations.tasks.handle_alert_events"
CHANNEL_ID = "CXXXXXXXXX3"
ALERT_TS = "1712345678.111111"
NEXT_STEPS = {
    "suggestions": [
        {"key": "add-index", "title": "Add an index", "rationale": "The query scans the table."},
        {"key": "cache-cart", "title": "Cache the cart", "rationale": "The cart rarely changes."},
    ]
}


class HandleWorkflowRunEventsTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.investigation = self.create_notebook(
            organization=self.organization,
            title="Checkout is slow",
            summary="A slow query blocked checkout",
        )
        self.workflow_run = self.create_run()
        self.create_integration(
            organization=self.organization,
            external_id="TXXXXXXXXX",
            provider="slack_staging",
            metadata={"access_token": "xoxb-xxxxxxxxx-xxxxxxxxxx-xxxxxxxxxxxx"},
        )
        self.organization.update_option("sentry:first_class_slack_seer_channel", CHANNEL_ID)
        # Each batch of run events refreshes the announcement's card.
        update_patch = mock_slack_response("chat_update", body={"ok": True})
        self.update = update_patch.start()
        self.addCleanup(update_patch.stop)

    def handle_events(self) -> None:
        with patch(HANDLE_ALERT_EVENTS, handle_card_events):
            handle_workflow_run_events(self.workflow_run.id)

    def create_run(self, input_type: str = "anomaly") -> WorkflowRun:
        run = WorkflowRun.objects.create(
            uuid=uuid4(),
            organization=self.organization,
            user_id=self.user.id,
            request_id=uuid4(),
            definition={},
            checkpoint={"input": {"type": input_type}},
        )
        NotebookWorkflowRun.objects.create(
            organization=self.organization, run_id=run.uuid, notebook=self.investigation
        )
        return run

    def add_node(self, node_id: str, **state: Any) -> WorkflowNodeRun:
        return WorkflowNodeRun.objects.create(
            run=self.workflow_run,
            uuid=uuid4(),
            checkpoint={"node_id": node_id, "status": "succeeded", "state": state},
        )

    def add_supported_report(self) -> None:
        judgment = self.add_node(
            "judge",
            output_schema="HypothesisJudgmentArtifact",
            output={"verdict": "supported", "confidence": 0.9, "rationale": "Because."},
        )
        self.add_node(
            "notebook/metadata", output={"primaryHypothesisKey": f"hypothesis-{judgment.uuid}"}
        )

    def judge(self, *verdicts: tuple[str, str, float]) -> None:
        self.add_node(
            "broad_scan",
            output_schema="BroadScanArtifact",
            output={"summary": "Checkout errors jumped after the 14:00 deploy."},
        )
        for statement, verdict, confidence in verdicts:
            self.add_node(
                f"n_{uuid4().hex}",
                input={"hypothesis": {"statement": statement}},
                output_schema="HypothesisJudgmentArtifact",
                output={"verdict": verdict, "confidence": confidence, "rationale": "Because."},
            )
        self.add_succeeded_event("judge")
        self.handle_events()

    def add_succeeded_event(self, node_id: str) -> None:
        WorkflowRunEvent.objects.create(
            run=self.workflow_run,
            version=2,
            kind=WorkflowRunEvent.Kind.NODE_STATUS_CHANGED,
            payload={"node_id": node_id, "status": "succeeded"},
        )

    def write_metadata(self) -> None:
        NotebookWorkflowRun.objects.filter(run_id=self.workflow_run.uuid).update(
            delivered={"metadata": "revision"}
        )

    def finish_report(self) -> None:
        self.add_supported_report()
        self.write_metadata()
        self.add_succeeded_event("notebook/metadata")
        self.handle_events()

    def finish_next_steps(self, output: dict[str, Any]) -> None:
        self.add_node("notebook/next_steps", output=output)
        self.add_succeeded_event("notebook/next_steps")
        self.handle_events()

    def assert_next_steps_reply(self, call: Any) -> None:
        assert call.kwargs["channel"] == CHANNEL_ID
        assert call.kwargs["thread_ts"] == ALERT_TS
        assert call.kwargs["text"] == "Here's what you should do next:"
        heading, first, second = call.kwargs["blocks"]
        assert heading.text.text == "Here's what you should do next:"
        assert first.text.text == "*1. Add an index*\nThe query scans the table."
        assert second.text.text == "*2. Cache the cart*\nThe cart rarely changes."
        assert first.expand is True
        assert second.expand is True

    def test_participant_inbox_event_is_recorded_once_per_investigation_run(self) -> None:
        output = {"participants": [{"name": "Participant", "email": self.user.email}]}
        first_run = self.workflow_run
        self.add_node("participants", output=output)
        self.workflow_run = self.create_run()
        self.add_node("participants", output=output)

        with self.feature(
            ["organizations:investigations", "organizations:universal-inbox-recording"]
        ):
            record_participant_inbox_items(self.workflow_run.id)
            record_participant_inbox_items(first_run.id)
            record_participant_inbox_items(first_run.id)

        item = InboxItem.objects.get(user_id=self.user.id)
        assert list(item.events.order_by("id").values_list("data", flat=True)) == [
            {"investigation_run_uuid": str(self.workflow_run.uuid)},
            {"investigation_run_uuid": str(first_run.uuid)},
        ]

    def test_query_summary_is_written_to_the_trigger_source(self) -> None:
        self.investigation.update(
            source={
                "highlightQuery": {
                    "title": "Checkout errors",
                    "snubaQuery": {"aggregate": "count()", "query": "is:unresolved"},
                }
            }
        )
        self.add_node("query_summary", output={"summary": "Unresolved checkout errors."})

        handle_alert_events(run_id=self.workflow_run.id, succeeded={"query_summary"})

        self.investigation.refresh_from_db()
        assert (
            self.investigation.source["highlightQuery"]["summary"] == "Unresolved checkout errors."
        )

    def test_query_summary_without_a_highlight_query_is_dropped(self) -> None:
        self.investigation.update(source={})
        self.add_node("query_summary", output={"summary": "Unresolved checkout errors."})

        handle_alert_events(run_id=self.workflow_run.id, succeeded={"query_summary"})

        self.investigation.refresh_from_db()
        assert "highlightQuery" not in self.investigation.source

    def test_finished_summary_with_a_supported_hypothesis_is_posted_to_slack(self) -> None:
        self.add_supported_report()

        with (
            self.feature("organizations:investigations-first-class-slack"),
            mock_slack_response("chat_postMessage", body={"ok": True, "ts": ALERT_TS}) as post,
            self.tasks(),
        ):
            self.add_succeeded_event("notebook/metadata")
            with _get_announcement_lock(str(self.workflow_run.uuid)).acquire():
                self.handle_events()
            post.assert_not_called()

            self.add_succeeded_event("notebook/metadata")
            self.handle_events()

        post.assert_called_once()
        assert post.call_args.kwargs["channel"] == CHANNEL_ID
        assert post.call_args.kwargs["text"] == ""
        (card,) = post.call_args.kwargs["metadata"].entities
        assert card.to_dict()["entity_payload"]["attributes"]["title"]["text"] == "Checkout is slow"
        thread = NotificationThread.objects.get(object_id=self.investigation.id)
        assert thread.provider_data["announced_run_id"] == str(self.workflow_run.uuid)
        assert not self.workflow_run.events.filter(handled_at__isnull=True).exists()

        WorkflowRunEvent.objects.create(
            run=self.workflow_run,
            version=2,
            kind=WorkflowRunEvent.Kind.NODE_STATUS_CHANGED,
            payload={"node_id": "judge", "status": "running"},
        )
        with (
            self.feature("organizations:investigations-first-class-slack"),
            mock_slack_response("chat_update", body={"ok": True}) as update,
            self.tasks(),
        ):
            self.handle_events()

        assert update.call_args.kwargs["channel"] == CHANNEL_ID
        assert update.call_args.kwargs["ts"] == ALERT_TS
        (entity,) = update.call_args.kwargs["metadata"]["entities"]
        assert entity["external_ref"]["id"] == f"{self.organization.id}:{self.investigation.id}"

        # A later run's report is announced, and the earlier announcement is refreshed too.
        self.investigation.update(title="Checkout is slow because of a lock")
        self.workflow_run = self.create_run()
        with (
            self.feature("organizations:investigations-first-class-slack"),
            mock_slack_response(
                "chat_postMessage", body={"ok": True, "ts": "1712345999.222222"}
            ) as post,
            mock_slack_response("chat_update", body={"ok": True}) as update,
            self.tasks(),
        ):
            self.finish_report()

        post.assert_called_once()
        assert sorted(call.kwargs["ts"] for call in update.call_args_list) == [
            ALERT_TS,
            "1712345999.222222",
        ]
        assert {call.kwargs["text"] for call in update.call_args_list} == {""}

    def test_alert_is_posted_once_the_hypotheses_are_judged(self) -> None:
        with (
            self.feature("organizations:investigations-first-class-slack"),
            mock_slack_response("chat_postMessage", body={"ok": True, "ts": ALERT_TS}) as post,
            self.tasks(),
        ):
            self.judge(
                ("A deploy broke checkout", "supported", 0.6),
                ("A bad index slowed checkout", "supported", 0.9),
                ("Traffic grew", "refuted", 0.95),
            )
            post.assert_called_once()
            self.finish_report()

        post.assert_called_once()
        (card,) = post.call_args.kwargs["metadata"].entities
        payload = card.to_dict()["entity_payload"]
        assert payload["attributes"]["title"]["text"] == "A bad index slowed checkout"
        assert payload["custom_fields"][0]["value"] == (
            "Checkout errors jumped after the 14:00 deploy."
        )
        thread = NotificationThread.objects.get(object_id=self.investigation.id)
        assert thread.provider_data["alert_headline"] == "A bad index slowed checkout"

    def test_card_switches_to_the_notebook_once_it_is_written(self) -> None:
        self.investigation.update(title="Untitled investigation", summary=None)
        with (
            self.feature("organizations:investigations-first-class-slack"),
            mock_slack_response("chat_postMessage", body={"ok": True, "ts": ALERT_TS}),
            self.tasks(),
        ):
            self.judge(("A bad index slowed checkout", "supported", 0.9))
            self.investigation.update(
                title="Checkout is slow", summary="A slow query blocked checkout"
            )
            self.finish_report()

        (entity,) = self.update.call_args.kwargs["metadata"]["entities"]
        payload = entity["entity_payload"]
        assert payload["attributes"]["title"]["text"] == "Checkout is slow"
        assert payload["custom_fields"][0]["value"] == "A slow query blocked checkout"

    def test_alert_uses_the_notebook_when_it_is_written_first(self) -> None:
        self.add_supported_report()
        self.write_metadata()
        with (
            self.feature("organizations:investigations-first-class-slack"),
            mock_slack_response("chat_postMessage", body={"ok": True, "ts": ALERT_TS}) as post,
            self.tasks(),
        ):
            self.judge(("A bad index slowed checkout", "supported", 0.9))

        (card,) = post.call_args.kwargs["metadata"].entities
        assert card.to_dict()["entity_payload"]["attributes"]["title"]["text"] == "Checkout is slow"

    def test_nothing_is_posted_for_an_investigation_anomaly_detection_did_not_start(
        self,
    ) -> None:
        NotebookWorkflowRun.objects.filter(run_id=self.workflow_run.uuid).delete()
        self.workflow_run = self.create_run(input_type="manual")
        with (
            self.feature("organizations:investigations-first-class-slack"),
            mock_slack_response("chat_postMessage", body={"ok": True, "ts": ALERT_TS}) as post,
            self.tasks(),
        ):
            self.judge(("A deploy broke checkout", "supported", 0.9))
            self.finish_report()

        post.assert_not_called()

    def test_nothing_is_posted_when_judge_supports_nothing(self) -> None:
        with (
            self.feature("organizations:investigations-first-class-slack"),
            mock_slack_response("chat_postMessage", body={"ok": True, "ts": ALERT_TS}) as post,
            self.tasks(),
        ):
            self.judge(("Traffic grew", "refuted", 0.95), ("A cache expired", "inconclusive", 0.4))

        post.assert_not_called()

    def test_nothing_is_posted_when_anomaly_verification_calls_it_noise(self) -> None:
        self.add_node(
            "verdict_skeptic",
            output={"verdict": "noise", "outcome": "upheld", "final_verdict": "noise"},
        )
        with (
            self.feature("organizations:investigations-first-class-slack"),
            mock_slack_response("chat_postMessage", body={"ok": True, "ts": ALERT_TS}) as post,
            self.tasks(),
        ):
            self.judge(("A load test drove the spike", "supported", 0.9))
            self.finish_report()

        post.assert_not_called()

    def assert_skeptic_result(self, *, alerts: bool, signal: str = "real", **values: str) -> None:
        dimensions = {
            "anomaly_sources": "many",
            "anomaly_magnitude": "clearly_outside",
            "failure_history": "new",
            "failure_rate_per_request": "rose",
            "outcome_of_failing_work": "not_done",
            "estimated_product_importance": "critical",
            "recovery_status": "still_outside",
            **values,
        }
        self.add_node(
            "verdict_skeptic",
            output={
                "outcome": "upheld",
                "final_signal_verdict": signal,
                "final_dimensions": {
                    name: {"value": value, "supporting_evidence": "Because."}
                    for name, value in dimensions.items()
                },
            },
        )
        with (
            self.feature("organizations:investigations-first-class-slack"),
            mock_slack_response("chat_postMessage", body={"ok": True, "ts": ALERT_TS}) as post,
            self.tasks(),
        ):
            self.judge(("A deploy broke checkout", "supported", 0.9))

        assert post.called is alerts

    def test_alert_is_posted_for_a_real_signal_worth_alerting_on(self) -> None:
        self.assert_skeptic_result(alerts=True)

    def test_alert_is_posted_for_one_source_on_a_customer_facing_feature(self) -> None:
        self.assert_skeptic_result(
            alerts=True, anomaly_sources="single", estimated_product_importance="customer_facing"
        )

    def test_nothing_is_posted_when_the_signal_is_noise(self) -> None:
        self.assert_skeptic_result(alerts=False, signal="noise")

    def test_nothing_is_posted_when_a_retry_or_fallback_did_the_work(self) -> None:
        self.assert_skeptic_result(
            alerts=False, outcome_of_failing_work="done_by_retry_or_fallback"
        )

    def test_nothing_is_posted_for_a_marginal_slowdown_even_if_ongoing(self) -> None:
        self.assert_skeptic_result(
            alerts=False,
            outcome_of_failing_work="done_slower",
            failure_rate_per_request="flat_or_lower",
            failure_history="existing",
            anomaly_magnitude="marginally_outside",
        )

    def test_nothing_is_posted_for_a_recovered_background_slowdown(self) -> None:
        self.assert_skeptic_result(
            alerts=False,
            outcome_of_failing_work="done_slower",
            failure_rate_per_request="flat_or_lower",
            recovery_status="back_within",
            estimated_product_importance="background",
        )

    def test_alert_is_posted_for_a_large_customer_facing_slowdown_even_after_recovery(self) -> None:
        self.assert_skeptic_result(
            alerts=True,
            outcome_of_failing_work="done_slower",
            failure_rate_per_request="flat_or_lower",
            recovery_status="back_within",
            estimated_product_importance="customer_facing",
        )

    def assert_customer_facing_slowdown(
        self, *, alerts: bool, latest_ms: float, failure_rate: str = "flat_or_lower"
    ) -> None:
        """Judge a slowdown from 400 ms to 1,200 ms whose latest 3 minutes were at `latest_ms`."""
        key = SeriesKey(
            self.project.id, "production", Signal.ENDPOINTS, Metric.P95_DURATION, "/checkout"
        )
        self.workflow_run.update(
            checkpoint={
                "input": {
                    "type": "anomaly",
                    "detector_id": 1,
                    "project_ids": [self.project.id],
                    "environment": key.env,
                    "evidence": {
                        "signal": key.signal,
                        "change_type": ChangeType.SLOWDOWN,
                        "metric": key.metric,
                        "dimension_value": key.dim_value,
                    },
                }
            }
        )
        store_slowdown(self.organization.id, key, [latest_ms] * 3)
        with freeze_time(SLOWDOWN_CHECKED_AT):
            self.assert_skeptic_result(
                alerts=alerts,
                outcome_of_failing_work="done_slower",
                failure_rate_per_request=failure_rate,
                recovery_status="still_outside",
                estimated_product_importance="customer_facing",
            )

    def test_nothing_is_posted_for_a_slowdown_that_recovered_since_the_skeptic_looked(self) -> None:
        self.assert_customer_facing_slowdown(alerts=False, latest_ms=420.0)

    def test_alert_is_posted_for_a_slowdown_that_is_still_happening(self) -> None:
        self.assert_customer_facing_slowdown(alerts=True, latest_ms=1200.0)

    def test_alert_is_posted_for_a_recovered_slowdown_that_failed_requests(self) -> None:
        self.assert_customer_facing_slowdown(alerts=True, latest_ms=420.0, failure_rate="rose")

    def test_alert_is_posted_for_an_ongoing_large_background_slowdown(self) -> None:
        self.assert_skeptic_result(
            alerts=True,
            outcome_of_failing_work="done_slower",
            failure_rate_per_request="flat_or_lower",
            estimated_product_importance="background",
        )

    def test_alert_is_posted_when_the_failure_rate_for_a_marginal_slowdown_is_unknown(self) -> None:
        self.assert_skeptic_result(
            alerts=True,
            outcome_of_failing_work="done_slower",
            failure_rate_per_request="unknown",
            anomaly_magnitude="marginally_outside",
        )

    def test_alert_is_posted_when_marginally_affected_work_did_not_finish(self) -> None:
        self.assert_skeptic_result(
            alerts=True,
            outcome_of_failing_work="not_done",
            failure_rate_per_request="flat_or_lower",
            anomaly_magnitude="marginally_outside",
        )

    def test_nothing_is_posted_for_one_source_on_a_background_task(self) -> None:
        self.assert_skeptic_result(
            alerts=False, anomaly_sources="single", estimated_product_importance="background"
        )

    def test_nothing_is_posted_for_one_source_with_a_failure_it_already_had(self) -> None:
        self.assert_skeptic_result(
            alerts=False, anomaly_sources="single", failure_history="existing"
        )

    def test_a_dimension_value_that_is_not_known_does_not_lose_the_other_dimensions(self) -> None:
        self.assert_skeptic_result(
            alerts=False, anomaly_sources="one", outcome_of_failing_work="done_by_retry_or_fallback"
        )

    def test_alert_is_posted_when_a_dimension_the_rule_needs_is_not_known(self) -> None:
        self.assert_skeptic_result(
            alerts=True, anomaly_sources="one", estimated_product_importance="background"
        )

    def test_alert_is_posted_when_the_skeptic_result_cannot_be_read(self) -> None:
        self.add_node(
            "verdict_skeptic",
            output={"final_signal_verdict": "maybe", "final_dimensions": {}},
        )
        with (
            self.feature("organizations:investigations-first-class-slack"),
            mock_slack_response("chat_postMessage", body={"ok": True, "ts": ALERT_TS}) as post,
            self.tasks(),
        ):
            self.judge(("A deploy broke checkout", "supported", 0.9))

        post.assert_called_once()

    def test_alert_is_posted_when_the_skeptic_breaks_a_noise_call(self) -> None:
        self.add_node(
            "verdict_skeptic",
            output={"verdict": "noise", "outcome": "broken", "final_verdict": "unsure"},
        )
        with (
            self.feature("organizations:investigations-first-class-slack"),
            mock_slack_response("chat_postMessage", body={"ok": True, "ts": ALERT_TS}) as post,
            self.tasks(),
        ):
            self.judge(("A deploy broke checkout", "supported", 0.9))

        post.assert_called_once()

    def test_next_steps_finished_after_the_alert_are_posted_in_its_thread(self) -> None:
        with (
            self.feature("organizations:investigations-first-class-slack"),
            mock_slack_response("chat_postMessage", body={"ok": True, "ts": ALERT_TS}) as post,
            self.tasks(),
        ):
            self.finish_report()
            assert post.call_count == 1
            self.finish_next_steps(NEXT_STEPS)

        assert post.call_count == 2
        self.assert_next_steps_reply(post.call_args_list[1])
        thread = NotificationThread.objects.get(object_id=self.investigation.id)
        assert thread.provider_data["next_steps_sent"] is True

    def test_next_steps_finished_before_the_alert_are_posted_once_it_is_sent(self) -> None:
        with (
            self.feature("organizations:investigations-first-class-slack"),
            mock_slack_response("chat_postMessage", body={"ok": True, "ts": ALERT_TS}) as post,
            self.tasks(),
        ):
            self.finish_next_steps(NEXT_STEPS)
            post.assert_not_called()
            self.finish_report()

        assert post.call_count == 2
        assert post.call_args_list[0].kwargs["text"] == ""
        self.assert_next_steps_reply(post.call_args_list[1])

    def test_next_steps_are_posted_once(self) -> None:
        with (
            self.feature("organizations:investigations-first-class-slack"),
            mock_slack_response("chat_postMessage", body={"ok": True, "ts": ALERT_TS}) as post,
            self.tasks(),
        ):
            self.finish_report()
            self.finish_next_steps(NEXT_STEPS)
            self.add_succeeded_event("notebook/next_steps")
            self.handle_events()

        assert post.call_count == 2

    def test_nothing_is_posted_when_there_are_no_next_steps(self) -> None:
        with (
            self.feature("organizations:investigations-first-class-slack"),
            mock_slack_response("chat_postMessage", body={"ok": True, "ts": ALERT_TS}) as post,
            self.tasks(),
        ):
            self.finish_report()
            self.finish_next_steps({"suggestions": []})

        post.assert_called_once()
        thread = NotificationThread.objects.get(object_id=self.investigation.id)
        assert "next_steps_sent" not in thread.provider_data
