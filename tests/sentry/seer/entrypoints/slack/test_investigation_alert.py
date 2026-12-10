from unittest.mock import patch

from sentry.investigations.models import WorkflowRun, WorkflowRunEvent
from sentry.investigations.tasks import handle_workflow_run_events
from sentry.models.groupopenperiod import GroupOpenPeriod
from sentry.notifications.models.notificationthread import NotificationThread
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.silo import cell_silo_test
from tests.sentry.integrations.slack.utils.test_mock_slack_response import mock_slack_response
from tests.sentry.integrations.slack.work_objects.test_investigations import (
    create_breached_metric_notebook,
)

CHART = "sentry.seer.entrypoints.slack.investigation_alert.get_investigation_chart"
CHART_URL = "https://charts.example.com/breach.png"
CHANNEL_ID = "CXXXXXXXXX3"
ALERT_TS = "1712345678.111111"


@cell_silo_test
@with_feature("organizations:investigations-first-class-slack")
class InvestigationAlertTest(TestCase):
    def finish_node(self, run: WorkflowRun, node_id: str) -> None:
        WorkflowRunEvent.objects.create(
            run=run,
            version=2,
            kind=WorkflowRunEvent.Kind.NODE_STATUS_CHANGED,
            payload={"node_id": node_id, "status": "succeeded"},
        )
        handle_workflow_run_events(run.id)

    def test_alert_is_posted_once_judged_then_gets_replies_in_its_thread(self) -> None:
        investigation, _ = create_breached_metric_notebook(self)
        open_period = GroupOpenPeriod.objects.get(id=investigation.source["ref"]["openPeriodId"])
        run = self.create_workflow_run(
            organization=self.organization,
            user=self.user,
            checkpoint={"input": {"type": "anomaly"}},
        )
        self.create_notebook_workflow_run(investigation, run)
        self.create_integration(
            organization=self.organization,
            external_id="TXXXXXXXXX",
            provider="slack_staging",
            metadata={"access_token": "xoxb-xxxxxxxxx-xxxxxxxxxx-xxxxxxxxxxxx"},
        )
        self.organization.update_option("sentry:first_class_slack_seer_channel", CHANNEL_ID)
        self.create_workflow_node_run(
            run,
            "judge",
            {
                "input": {"hypothesis": {"statement": "A deploy broke checkout"}},
                "output_schema": "HypothesisJudgmentArtifact",
                "output": {
                    "verdict": "supported",
                    "confidence": 0.6,
                    "alert": {
                        "headline": "Checkout errors after the deploy",
                        "impact": None,
                        "likelyCause": "a deploy",
                    },
                },
            },
        )
        self.create_workflow_node_run(
            run,
            "judge",
            {
                "input": {"hypothesis": {"statement": "Release 1.2 broke the payment client"}},
                "output_schema": "HypothesisJudgmentArtifact",
                "output": {
                    "verdict": "supported",
                    "confidence": 0.9,
                    "alert": {
                        "headline": "Checkout errors 3x higher",
                        "impact": "checkout fails for 4% of carts",
                        "likelyCause": "release 1.2's new payment client; traffic is flat",
                    },
                },
            },
        )
        self.create_workflow_node_run(
            run,
            "judge",
            {
                "input": {"hypothesis": {"statement": "Traffic grew"}},
                "output_schema": "HypothesisJudgmentArtifact",
                "output": {"verdict": "refuted", "confidence": 0.95, "alert": None},
            },
        )
        self.create_workflow_node_run(
            run,
            "judge",
            {
                "input": {"hypothesis": {"statement": "The nightly export retries as usual"}},
                "output_schema": "HypothesisJudgmentArtifact",
                "output": {
                    "verdict": "supported",
                    "confidence": 0.97,
                    "shouldPost": False,
                    "alert": {
                        "headline": "Nightly export retried as usual",
                        "impact": None,
                        "likelyCause": "the export retries every night",
                    },
                },
            },
        )
        judged_text = [
            f"*Checkout errors 3x higher* · since {open_period.date_started:%H:%M} UTC",
            "*What happened:* checkout fails for 4% of carts",
            "*Likely cause:* release 1.2's new payment client; traffic is flat",
        ]

        with (
            patch(CHART, return_value=CHART_URL),
            mock_slack_response("chat_postMessage", body={"ok": True, "ts": ALERT_TS}) as post,
            self.tasks(),
        ):
            self.finish_node(run, "judge")

            (alert,) = post.call_args_list
            thread = NotificationThread.objects.get(object_id=investigation.id)
            assert thread.provider_data["announced_run_id"] == str(run.uuid)

            self.create_workflow_node_run(
                run,
                "participants",
                {
                    "output": {
                        "participants": [
                            {"name": "Jane Doe", "email": "jane@example.com"},
                            {"name": "Sam Lee"},
                        ]
                    }
                },
            )
            self.finish_node(run, "participants")
            self.create_workflow_node_run(
                run,
                "notebook/next_steps",
                {
                    "output": {
                        "suggestions": [{"title": "Roll back release 1.2"}],
                        "alertText": "Roll back release 1.2 to stop the checkout errors",
                    }
                },
            )
            self.finish_node(run, "notebook/next_steps")

        assert alert.kwargs["channel"] == CHANNEL_ID
        assert alert.kwargs["text"] == "Checkout errors 3x higher"
        assert "thread_ts" not in alert.kwargs
        section, image, footer = (block.to_dict() for block in alert.kwargs["blocks"])
        assert section["text"]["text"].splitlines() == judged_text
        assert (image["image_url"], image["title"]["text"]) == (CHART_URL, "Checkout errors")
        (project,) = footer["elements"]
        assert project["text"] == f"Project: {self.project.slug}"
        (card,) = alert.kwargs["metadata"].entities
        payload = card.to_dict()["entity_payload"]
        assert payload["attributes"]["title"]["text"] == "Checkout errors 3x higher"
        assert payload.get("custom_fields", []) == []

        _, participants, next_steps = post.call_args_list
        assert (participants.kwargs["channel"], participants.kwargs["thread_ts"]) == (
            CHANNEL_ID,
            ALERT_TS,
        )
        assert participants.kwargs["text"].splitlines() == [
            "*Participants:*",
            "• Jane Doe &lt;jane@example.com&gt;",
            "• Sam Lee",
        ]
        (reply,) = participants.kwargs["blocks"]
        assert reply.to_dict()["text"]["verbatim"] is True
        assert (next_steps.kwargs["channel"], next_steps.kwargs["thread_ts"]) == (
            CHANNEL_ID,
            ALERT_TS,
        )
        assert next_steps.kwargs["text"] == (
            "*Next steps:* Roll back release 1.2 to stop the checkout errors"
        )
        thread.refresh_from_db()
        assert thread.provider_data["participants_sent"] is True
        assert thread.provider_data["next_steps_sent"] is True
