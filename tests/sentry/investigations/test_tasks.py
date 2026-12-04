from uuid import uuid4

from sentry.investigations.models import WorkflowNodeRun, WorkflowRun, WorkflowRunEvent
from sentry.investigations.tasks import handle_workflow_run_events
from sentry.notebooks.models import NotebookWorkflowRun
from sentry.notifications.models.notificationthread import NotificationThread
from sentry.seer.entrypoints.slack.investigation import _get_announcement_lock
from sentry.testutils.cases import TestCase
from tests.sentry.integrations.slack.utils.test_mock_slack_response import mock_slack_response

ANNOUNCEMENT_TS = "1712345678.111111"
CHANNEL_ID = "CXXXXXXXXX3"


class HandleWorkflowRunEventsTest(TestCase):
    def setUp(self) -> None:
        self.workflow_run = WorkflowRun.objects.create(
            uuid=uuid4(),
            organization=self.organization,
            user_id=self.user.id,
            request_id=uuid4(),
            definition={},
            checkpoint={},
        )
        self.investigation = self.create_notebook(
            organization=self.organization, title="Checkout is slow"
        )
        NotebookWorkflowRun.objects.create(
            organization=self.organization,
            run_id=self.workflow_run.uuid,
            notebook=self.investigation,
        )
        self.create_integration(
            organization=self.organization,
            external_id="TXXXXXXXXX",
            provider="slack_staging",
            metadata={"access_token": "xoxb-xxxxxxxxx-xxxxxxxxxx-xxxxxxxxxxxx"},
        )
        self.organization.update_option("sentry:first_class_slack_seer_channel", CHANNEL_ID)
        self.enterContext(self.feature("organizations:investigations-first-class-slack"))
        self.enterContext(self.tasks())
        self.post_message = self.enterContext(
            mock_slack_response("chat_postMessage", body={"ok": True, "ts": ANNOUNCEMENT_TS})
        )
        self.update_message = self.enterContext(
            mock_slack_response("chat_update", body={"ok": True, "ts": ANNOUNCEMENT_TS})
        )

    def add_judgment(self, verdict: str) -> None:
        WorkflowNodeRun.objects.create(
            run=self.workflow_run,
            uuid=uuid4(),
            checkpoint={
                "node_id": f"n_{uuid4().hex}",
                "status": "succeeded",
                "state": {
                    "output_schema": "HypothesisJudgmentArtifact",
                    "output": {"verdict": verdict, "confidence": 0.9, "rationale": "Because."},
                },
            },
        )

    def node_succeeded(self, node_id: str) -> None:
        WorkflowRunEvent.objects.create(
            run=self.workflow_run,
            version=2,
            kind=WorkflowRunEvent.Kind.NODE_STATUS_CHANGED,
            payload={"node_id": node_id, "status": "succeeded"},
        )
        handle_workflow_run_events(self.workflow_run.id)

    def test_alert_is_posted_after_judging_and_edited_with_the_summary(self) -> None:
        self.add_judgment("refuted")
        self.add_judgment("supported")

        self.node_succeeded("judge")

        (post,) = self.post_message.call_args_list
        assert post.kwargs["channel"] == CHANNEL_ID
        assert post.kwargs["text"] == "Checkout is slow"
        _headline, _actions = post.kwargs["blocks"]
        self.update_message.assert_not_called()

        self.investigation.update(summary="A slow query blocked checkout")
        self.node_succeeded("notebook/metadata")

        self.post_message.assert_called_once()
        (update,) = self.update_message.call_args_list
        assert update.kwargs["ts"] == ANNOUNCEMENT_TS
        _headline, summary, _actions = update.kwargs["blocks"]
        assert summary.text.text == "A slow query blocked checkout"
        thread = NotificationThread.objects.get(object_id=self.investigation.id)
        assert thread.provider_data["announced_run_id"] == str(self.workflow_run.uuid)
        assert not self.workflow_run.events.filter(handled_at__isnull=True).exists()

    def test_nothing_is_posted_without_a_supported_hypothesis(self) -> None:
        self.add_judgment("refuted")
        self.add_judgment("inconclusive")

        self.node_succeeded("judge")
        self.investigation.update(summary="Nothing explains the latency")
        self.node_succeeded("notebook/metadata")

        self.post_message.assert_not_called()
        self.update_message.assert_not_called()

    def test_other_nodes_post_nothing(self) -> None:
        self.add_judgment("supported")

        self.node_succeeded("verify")

        self.post_message.assert_not_called()

    def test_alert_is_posted_with_the_summary_when_judging_was_missed(self) -> None:
        self.add_judgment("supported")
        self.investigation.update(summary="A slow query blocked checkout")

        self.node_succeeded("notebook/metadata")

        (post,) = self.post_message.call_args_list
        _headline, summary, _actions = post.kwargs["blocks"]
        assert summary.text.text == "A slow query blocked checkout"
        self.update_message.assert_not_called()

    def test_held_announcement_lock_skips_the_post(self) -> None:
        self.add_judgment("supported")

        with _get_announcement_lock(str(self.workflow_run.uuid)).acquire():
            self.node_succeeded("judge")
        self.post_message.assert_not_called()

        self.node_succeeded("judge")

        self.post_message.assert_called_once()
