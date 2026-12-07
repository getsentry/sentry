from typing import Any
from uuid import uuid4

from sentry.investigations.models import WorkflowNodeRun, WorkflowRun, WorkflowRunEvent
from sentry.investigations.tasks import handle_workflow_run_events
from sentry.notebooks.models import Notebook, NotebookWorkflowRun
from sentry.notifications.models.notificationthread import NotificationThread
from sentry.seer.entrypoints.slack.investigation import _get_announcement_lock
from sentry.testutils.cases import TestCase
from tests.sentry.integrations.slack.utils.test_mock_slack_response import mock_slack_response

CHANNEL_ID = "CXXXXXXXXX3"


class HandleWorkflowRunEventsTest(TestCase):
    def add_node(self, run: WorkflowRun, node_id: str, **state: Any) -> WorkflowNodeRun:
        return WorkflowNodeRun.objects.create(
            run=run,
            uuid=uuid4(),
            checkpoint={"node_id": node_id, "status": "succeeded", "state": state},
        )

    def add_summary_succeeded_event(self, run: WorkflowRun) -> None:
        WorkflowRunEvent.objects.create(
            run=run,
            version=2,
            kind=WorkflowRunEvent.Kind.NODE_STATUS_CHANGED,
            payload={"node_id": "notebook/metadata", "status": "succeeded"},
        )

    def create_supported_run(self, investigation: Notebook) -> WorkflowRun:
        run = WorkflowRun.objects.create(
            uuid=uuid4(),
            organization=self.organization,
            user_id=self.user.id,
            request_id=uuid4(),
            definition={},
            checkpoint={},
        )
        NotebookWorkflowRun.objects.create(
            organization=self.organization, run_id=run.uuid, notebook=investigation
        )
        judgment = self.add_node(
            run,
            "judge",
            output_schema="HypothesisJudgmentArtifact",
            output={"verdict": "supported", "confidence": 0.9, "rationale": "Because."},
        )
        self.add_node(
            run, "notebook/metadata", output={"primaryHypothesisKey": f"hypothesis-{judgment.uuid}"}
        )
        return run

    def test_finished_summary_with_a_supported_hypothesis_is_posted_to_slack(self) -> None:
        investigation = self.create_notebook(
            organization=self.organization,
            title="Checkout is slow",
            summary="A slow query blocked checkout",
        )
        run = self.create_supported_run(investigation)
        self.create_integration(
            organization=self.organization,
            external_id="TXXXXXXXXX",
            provider="slack_staging",
            metadata={"access_token": "xoxb-xxxxxxxxx-xxxxxxxxxx-xxxxxxxxxxxx"},
        )
        self.organization.update_option("sentry:first_class_slack_seer_channel", CHANNEL_ID)

        with (
            self.feature("organizations:investigations-first-class-slack"),
            mock_slack_response(
                "chat_postMessage", body={"ok": True, "ts": "1712345678.111111"}
            ) as post_message,
            self.tasks(),
        ):
            self.add_summary_succeeded_event(run)
            with _get_announcement_lock(str(run.uuid)).acquire():
                handle_workflow_run_events(run.id)
            post_message.assert_not_called()

            self.add_summary_succeeded_event(run)
            handle_workflow_run_events(run.id)

        post_message.assert_called_once()
        assert post_message.call_args.kwargs["channel"] == CHANNEL_ID
        assert post_message.call_args.kwargs["text"] == "Checkout is slow"
        _headline, summary, _actions = post_message.call_args.kwargs["blocks"]
        assert summary.text.text == "A slow query blocked checkout"
        thread = NotificationThread.objects.get(object_id=investigation.id)
        assert thread.provider_data["announced_run_id"] == str(run.uuid)
        assert not run.events.filter(handled_at__isnull=True).exists()

        WorkflowRunEvent.objects.create(
            run=run,
            version=2,
            kind=WorkflowRunEvent.Kind.NODE_STATUS_CHANGED,
            payload={"node_id": "judge", "status": "running"},
        )
        with (
            self.feature("organizations:investigations-first-class-slack"),
            mock_slack_response("chat_update", body={"ok": True}) as update,
            self.tasks(),
        ):
            handle_workflow_run_events(run.id)

        assert update.call_args.kwargs["channel"] == CHANNEL_ID
        assert update.call_args.kwargs["ts"] == "1712345678.111111"
        (entity,) = update.call_args.kwargs["metadata"]["entities"]
        assert entity["external_ref"]["id"] == f"{self.organization.id}:{investigation.id}"

        # A later run's report is announced, and the earlier announcement is refreshed too.
        investigation.update(title="Checkout is slow because of a lock")
        later_run = self.create_supported_run(investigation)
        with (
            self.feature("organizations:investigations-first-class-slack"),
            mock_slack_response(
                "chat_postMessage", body={"ok": True, "ts": "1712345999.222222"}
            ) as post_message,
            mock_slack_response("chat_update", body={"ok": True}) as update,
            self.tasks(),
        ):
            self.add_summary_succeeded_event(later_run)
            handle_workflow_run_events(later_run.id)

        post_message.assert_called_once()
        assert sorted(call.kwargs["ts"] for call in update.call_args_list) == [
            "1712345678.111111",
            "1712345999.222222",
        ]
        assert {call.kwargs["text"] for call in update.call_args_list} == {
            "Checkout is slow because of a lock"
        }
