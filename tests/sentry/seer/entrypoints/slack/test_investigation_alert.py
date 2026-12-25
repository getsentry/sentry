from unittest.mock import patch

from cryptography.fernet import Fernet
from django.test import override_settings

from sentry.investigations.models import WorkflowNodeRun, WorkflowRun
from sentry.investigations.services.workflow_runtime import update_checkpoint
from sentry.notifications.models.notificationthread import NotificationThread
from sentry.seer.entrypoints.slack.investigation import announce_investigation
from sentry.seer.entrypoints.slack.investigation_alert import send_alert_replies
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.silo import cell_silo_test
from tests.sentry.integrations.slack.utils.test_mock_slack_response import mock_slack_response
from tests.sentry.integrations.slack.work_objects.test_investigations import (
    create_breached_metric_notebook,
)

# The alert message renders the chart itself, and its Work Object card does through the card fields.
ALERT_CHART = "sentry.integrations.slack.work_objects.investigations.get_investigation_chart"
CARD_CHART = "sentry.investigations.services.card.get_investigation_chart"
CHART_URL = "https://charts.example.com/breach.png"
CHANNEL_ID = "CXXXXXXXXX3"
ALERT_TS = "1712345678.111111"
CONNECT_DATADOG: dict[str, object] = {
    "title": "Connect Datadog",
    "action": {"kind": "connect_telemetry", "provider": "datadog"},
}


@cell_silo_test
@with_feature("organizations:investigations-first-class-slack")
class InvestigationAlertTest(TestCase):
    def finish_node(self, run: WorkflowRun, node: WorkflowNodeRun) -> None:
        with self.captureOnCommitCallbacks(execute=True):
            update_checkpoint(
                run,
                {
                    "version": run.version,
                    "run": {},
                    "nodes": [{**node.checkpoint, "status": "succeeded"}],
                },
            )
        run.refresh_from_db()

    def test_alert_is_posted_once_judged_then_gets_replies_in_its_thread(self) -> None:
        investigation, _ = create_breached_metric_notebook(self)
        run = self.create_workflow_run(
            organization=self.organization,
            user=self.user,
            checkpoint={
                "input": {"type": "anomaly"},
                "status": "running",
                "notebook_id": investigation.id,
            },
        )
        binding = self.create_notebook_workflow_run(investigation, run)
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
        judge = self.create_workflow_node_run(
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
            status="running",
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
        judged_summary = (
            "What happened: checkout fails for 4% of carts\n"
            "Likely cause: release 1.2's new payment client; traffic is flat"
        )

        with (
            patch(ALERT_CHART, return_value=CHART_URL),
            patch(CARD_CHART, return_value=CHART_URL),
            mock_slack_response("chat_postMessage", body={"ok": True, "ts": ALERT_TS}) as post,
            mock_slack_response("chat_update", body={"ok": True}) as update,
            self.tasks(),
        ):
            self.finish_node(run, judge)

            (alert,) = post.call_args_list
            thread = NotificationThread.objects.get(object_id=investigation.id)
            assert thread.provider_data["announced_run_id"] == str(run.uuid)

            participants_node = self.create_workflow_node_run(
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
                status="running",
            )
            self.finish_node(run, participants_node)
            update.assert_called_once()
            (updated_card,) = update.call_args.kwargs["metadata"]["entities"]
            updated_fields = {f["key"]: f for f in updated_card["entity_payload"]["custom_fields"]}
            assert updated_fields["summary"]["value"] == judged_summary
            assert updated_fields["participants"]["value"] == "Jane Doe, Sam Lee"
            next_steps_node = self.create_workflow_node_run(
                run,
                "notebook/next_steps",
                {
                    "output": {
                        "suggestions": [{"title": "Roll back release 1.2"}],
                        "alertText": "Roll back release 1.2 to stop the checkout errors",
                    }
                },
                status="running",
            )
            self.finish_node(run, next_steps_node)

            metadata_node = self.create_workflow_node_run(
                run, "notebook/metadata", {}, status="running"
            )
            binding.update(delivered={"metadata": "revision"})
            self.finish_node(run, metadata_node)
            (report_card,) = update.call_args.kwargs["metadata"]["entities"]
            report = report_card["entity_payload"]
            assert report["custom_fields"][0]["value"] == investigation.summary
            assert report["fields"]["status"]["value"] == "Investigating"

            with self.captureOnCommitCallbacks(execute=True):
                update_checkpoint(
                    run, {"version": run.version, "run": {"status": "succeeded"}, "nodes": []}
                )

        assert alert.kwargs["channel"] == CHANNEL_ID
        assert alert.kwargs["text"] == ""
        assert alert.kwargs["blocks"] is None
        assert "thread_ts" not in alert.kwargs
        (card,) = alert.kwargs["metadata"].entities
        payload = card.to_dict()["entity_payload"]
        assert payload["attributes"]["title"]["text"] == "Checkout errors 3x higher"
        assert payload["display_order"] == ["summary", "chart", "status"]
        assert payload["fields"]["status"]["value"] == "Investigating"
        summary, chart = payload["custom_fields"]
        assert summary["value"] == judged_summary
        assert chart["image_url"] == CHART_URL

        final = update.call_args.kwargs
        assert (final["channel"], final["ts"], final["text"], final["blocks"]) == (
            CHANNEL_ID,
            ALERT_TS,
            "",
            [],
        )
        (final_card,) = final["metadata"]["entities"]
        payload = final_card["entity_payload"]
        assert payload["display_order"] == ["summary", "chart", "status", "participants"]
        assert payload["attributes"]["title"]["text"] == investigation.title
        assert payload["custom_fields"][0]["value"] == investigation.summary
        assert payload["fields"]["status"]["value"] == "Complete"

        _, next_steps = post.call_args_list
        assert (next_steps.kwargs["channel"], next_steps.kwargs["thread_ts"]) == (
            CHANNEL_ID,
            ALERT_TS,
        )
        assert next_steps.kwargs["text"] == (
            "*Next steps:* Roll back release 1.2 to stop the checkout errors"
        )
        (reply,) = next_steps.kwargs["blocks"]
        assert reply.to_dict()["text"]["verbatim"] is True
        thread.refresh_from_db()
        assert "participants_sent" not in thread.provider_data
        assert thread.provider_data["next_steps_sent"] is True


@cell_silo_test
@with_feature("organizations:investigations-first-class-slack")
class InvestigationAlertNextStepTest(TestCase):
    def setUp(self) -> None:
        self.investigation = self.create_notebook(organization=self.organization, title="404s")
        self.workflow_run = self.create_workflow_run(organization=self.organization, user=self.user)
        integration = self.create_integration(
            organization=self.organization,
            external_id="TXXXXXXXXX",
            provider="slack_staging",
            metadata={"access_token": "xoxb-xxxxxxxxx-xxxxxxxxxx-xxxxxxxxxxxx"},
        )
        self.post = self.enterContext(
            mock_slack_response("chat_postMessage", body={"ok": True, "ts": ALERT_TS})
        )
        announce_investigation(
            investigation=self.investigation,
            headline="404s",
            summary="Checkout returns 404s",
            workflow_run_id=str(self.workflow_run.uuid),
            integration_id=integration.id,
            channel_id=CHANNEL_ID,
        )

    def send_next_step(
        self,
        suggestion: dict[str, object],
        alert_text: str = "Connect Datadog to identify the caller of the 404s",
    ) -> list[str]:
        self.create_workflow_node_run(
            self.workflow_run,
            "notebook/next_steps",
            {
                "output": {
                    "suggestions": [suggestion],
                    "alertText": alert_text,
                }
            },
        )
        send_alert_replies(investigation=self.investigation, run=self.workflow_run)
        _, *replies = self.post.call_args_list
        return [reply.kwargs["text"] for reply in replies]

    def test_connect_telemetry_step_links_to_the_provider_integration(self) -> None:
        (text,) = self.send_next_step(CONNECT_DATADOG)

        url = self.organization.absolute_url(
            f"/settings/{self.organization.slug}/integrations/datadog/"
        )
        assert text == f"*Next steps:* <{url}|Connect Datadog to identify the caller of the 404s>"

    def test_pipe_in_the_step_does_not_end_the_link_label(self) -> None:
        (text,) = self.send_next_step(CONNECT_DATADOG, alert_text="Connect Datadog | GCP logs")

        url = self.organization.absolute_url(
            f"/settings/{self.organization.slug}/integrations/datadog/"
        )
        assert text == f"*Next steps:* <{url}|Connect Datadog \u2223 GCP logs>"

    @override_settings(SEER_GHE_ENCRYPT_KEY=Fernet.generate_key().decode("utf-8"))
    def test_connect_telemetry_step_is_not_sent_once_the_provider_is_connected(self) -> None:
        self.create_integration(
            organization=self.organization,
            provider="datadog",
            external_id="dd-org",
            metadata={"api_key": "key", "app_key": "app", "site": "datadoghq.com"},
        )

        assert self.send_next_step(CONNECT_DATADOG) == []

    def test_text_step_is_not_linked(self) -> None:
        (text,) = self.send_next_step({"title": "Connect Datadog"})

        assert text == "*Next steps:* Connect Datadog to identify the caller of the 404s"
