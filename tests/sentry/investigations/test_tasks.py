from typing import Any
from unittest.mock import patch
from uuid import uuid4

from sentry.integrations.constants import SlackScope
from sentry.investigations.models import WorkflowNodeRun, WorkflowRun, WorkflowRunEvent
from sentry.investigations.tasks import (
    finish_workflow_report,
    handle_workflow_run_events,
)
from sentry.notebooks.models import NotebookWorkflowRun
from sentry.notifications.models.notificationthread import NotificationThread
from sentry.seer.entrypoints.slack.investigation import (
    _get_announcement_lock,
    announce_investigation,
)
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

    def test_finished_summary_with_a_supported_hypothesis_is_posted_to_slack(self) -> None:
        run = WorkflowRun.objects.create(
            uuid=uuid4(),
            organization=self.organization,
            user_id=self.user.id,
            request_id=uuid4(),
            definition={},
            checkpoint={},
        )
        investigation = self.create_notebook(
            organization=self.organization,
            title="Checkout is slow",
            summary="A slow query blocked checkout",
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


class FinishWorkflowReportTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.workflow_run = WorkflowRun.objects.create(
            uuid=uuid4(),
            organization=self.organization,
            user_id=self.user.id,
            request_id=uuid4(),
            definition={},
            checkpoint={"status": "running"},
        )
        self.investigation = self.create_notebook(
            organization=self.organization,
            title="Checkout is slow",
            summary="A slow query blocked checkout",
        )
        NotebookWorkflowRun.objects.create(
            organization=self.organization,
            run_id=self.workflow_run.uuid,
            notebook=self.investigation,
        )
        self.integration = self.create_integration(
            organization=self.organization,
            external_id="TXXXXXXXXX",
            provider="slack_staging",
            metadata={
                "access_token": "xoxb-xxxxxxxxx-xxxxxxxxxx-xxxxxxxxxxxx",
                "scopes": [SlackScope.REACTIONS_WRITE],
            },
        )
        self.enterContext(self.feature("organizations:investigations-first-class-slack"))
        self.enterContext(
            mock_slack_response("chat_postMessage", body={"ok": True, "ts": "1712345678.111111"})
        )
        self.mock_add_reaction = self.enterContext(
            mock_slack_response("reactions_add", body={"ok": True})
        )
        self.mock_remove_reaction = self.enterContext(
            mock_slack_response("reactions_remove", body={"ok": True})
        )
        announce_investigation(
            investigation=self.investigation,
            workflow_run_id=str(self.workflow_run.uuid),
            integration_id=self.integration.id,
            channel_id=CHANNEL_ID,
        )
        self.mock_add_reaction.assert_called_once()

    def add_node_event(self, status: str) -> None:
        WorkflowRunEvent.objects.create(
            run=self.workflow_run,
            version=self.workflow_run.version + 1,
            kind=WorkflowRunEvent.Kind.NODE_STATUS_CHANGED,
            payload={"node_id": "next_steps", "status": status},
        )

    def test_finished_run_removes_the_alerts_working_reaction(self) -> None:
        for status in WorkflowRun.FINISHED_STATUSES:
            with self.subTest(status=status):
                self.mock_remove_reaction.reset_mock()
                thread = NotificationThread.objects.get(object_id=self.investigation.id)
                thread.update(provider_data={**thread.provider_data, "working_reaction": True})
                self.workflow_run.update(checkpoint={"status": status})
                self.add_node_event(status="succeeded")

                with self.tasks():
                    handle_workflow_run_events(self.workflow_run.id)

                self.mock_remove_reaction.assert_called_once_with(
                    channel=CHANNEL_ID, timestamp="1712345678.111111", name="thought_balloon"
                )
                thread.refresh_from_db()
                assert thread.provider_data["working_reaction"] is False

    def test_running_run_keeps_the_reaction(self) -> None:
        self.add_node_event(status="succeeded")

        with patch.object(finish_workflow_report, "delay") as finish:
            handle_workflow_run_events(self.workflow_run.id)

        finish.assert_not_called()
        self.mock_remove_reaction.assert_not_called()

    def test_run_without_an_investigation_is_ignored(self) -> None:
        NotebookWorkflowRun.objects.filter(run_id=self.workflow_run.uuid).delete()
        self.workflow_run.update(checkpoint={"status": "succeeded"})

        finish_workflow_report(self.workflow_run.id)

        self.mock_remove_reaction.assert_not_called()
