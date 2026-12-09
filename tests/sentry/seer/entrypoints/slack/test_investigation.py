from collections.abc import Mapping
from typing import Any
from unittest.mock import patch

from django.utils import timezone
from rest_framework.response import Response

from sentry.integrations.slack.integration import SlackIntegration
from sentry.integrations.slack.requests.event import investigation_announcement_organization
from sentry.integrations.slack.sdk_client import SlackSdkClient
from sentry.investigations.models import SlackInvestigationFollowup
from sentry.notifications.models.notificationthread import NotificationThread
from sentry.seer.entrypoints.slack.followups import (
    _project_scope,
    deliver_slack_followup,
    submit_slack_followup,
)
from sentry.seer.entrypoints.slack.investigation import (
    announce_investigation,
    build_investigation_thread_context,
    update_investigation_work_object,
)
from sentry.shared_integrations.exceptions import IntegrationError
from sentry.testutils.cases import TestCase
from sentry.users.services.user.service import user_service
from tests.sentry.integrations.slack.utils.test_mock_slack_response import mock_slack_response

ANNOUNCEMENT_TS = "1712345678.111111"
CHANNEL_ID = "CXXXXXXXXX3"
WORKFLOW_RUN_ID = "11111111-1111-4111-8111-111111111111"
LATER_TS = "1712345999.222222"
LATER_WORKFLOW_RUN_ID = "22222222-2222-4222-8222-222222222222"


class AnnouncementTestBase(TestCase):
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
            investigation=self.investigation,
            headline="Checkout is slow",
            summary="A slow query blocked checkout",
            workflow_run_id=WORKFLOW_RUN_ID,
            integration_id=integration_id or self.integration.id,
            channel_id=CHANNEL_ID,
        )

    def posts(self) -> list[Mapping[str, Any]]:
        return [call.kwargs for call in self.mock_post_message.call_args_list]


class AnnounceInvestigationTest(AnnouncementTestBase):
    def test_alert_is_posted_in_the_channel_and_remembered(self) -> None:
        self.announce()

        (message,) = self.posts()
        assert message["channel"] == CHANNEL_ID
        assert message["text"] == ""
        assert message["blocks"] is None
        thread = NotificationThread.objects.get(object_id=self.investigation.id)
        assert thread.thread_identifier == ANNOUNCEMENT_TS
        assert thread.target_id == CHANNEL_ID
        assert thread.provider_key == "slack"
        assert thread.provider_data == {
            "announced_run_id": WORKFLOW_RUN_ID,
            "alert_headline": "Checkout is slow",
            "alert_summary": "A slow query blocked checkout",
        }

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

    def test_alert_carries_the_investigation_work_object(self) -> None:
        self.announce()

        (message,) = self.posts()
        (entity,) = message["metadata"].to_dict()["entities"]
        assert entity["external_ref"] == {
            "id": f"{self.organization.id}:{self.investigation.id}",
            "type": "investigation",
        }
        assert entity["entity_payload"]["attributes"]["title"]["text"] == "Checkout is slow"
        assert entity["is_refreshable"] is False


class InvestigationFollowupTest(AnnouncementTestBase):
    def test_detector_collaborator_needs_a_current_investigation_grant(self) -> None:
        self.organization.flags.allow_joinleave = True
        self.organization.save()
        collaborator = self.create_user()
        self.create_member(user=collaborator, organization=self.organization, role="member")
        user = user_service.get_user(collaborator.id)
        assert user is not None
        run = self.create_workflow_run(self.organization, self.user)
        self.create_notebook_workflow_run(self.investigation, run)
        account = self.create_service_account(organization=self.organization, all_projects=True)
        restricted = self.create_service_account(
            organization=self.organization, name="restricted-investigation", all_projects=False
        )

        with self.feature(["organizations:investigations", "organizations:service-accounts"]):
            assert _project_scope(run, self.investigation, user) is None
            run.update(user_id=None, service_account_id=account.id)
            assert _project_scope(run, self.investigation, user) == []
            run.update(service_account_id=restricted.id)
            assert _project_scope(run, self.investigation, user) is None

    def test_work_object_is_a_routing_hint_only_for_the_installation_bot(self) -> None:
        install = self.integration.get_installation(self.organization.id)
        assert isinstance(install, SlackIntegration)
        entity: dict[str, Any] = {
            "external_ref": {"type": "investigation", "id": f"{self.organization.id}:1"}
        }
        parent = {"ts": ANNOUNCEMENT_TS, "bot_id": "B123", "metadata": {"entities": [entity]}}
        with (
            patch(
                "sentry.integrations.slack.requests.event.get_thread_history",
                return_value=[parent],
            ),
            patch.object(SlackSdkClient, "auth_test", return_value={"bot_id": "B123"}),
        ):
            assert (
                investigation_announcement_organization(install.model, CHANNEL_ID, ANNOUNCEMENT_TS)
                == self.organization.id
            )
            entity["app_unfurl_url"] = "https://example.com/investigation"
            assert (
                investigation_announcement_organization(install.model, CHANNEL_ID, ANNOUNCEMENT_TS)
                is None
            )

    def test_keeps_the_announced_run_and_one_reply_after_redelivery(self) -> None:
        self.organization.flags.allow_joinleave = True
        self.organization.save()
        original_run = self.create_workflow_run(self.organization, self.user, status="succeeded")
        newer_run = self.create_workflow_run(self.organization, self.user)
        self.create_notebook_workflow_run(self.investigation, original_run)
        self.create_notebook_workflow_run(self.investigation, newer_run)
        announce_investigation(
            investigation=self.investigation,
            headline=self.investigation.title,
            summary=self.investigation.summary,
            workflow_run_id=str(original_run.uuid),
            integration_id=self.integration.id,
            channel_id=CHANNEL_ID,
        )
        install = self.integration.get_installation(self.organization.id)
        assert isinstance(install, SlackIntegration)
        user = user_service.get_user(self.user.id)
        assert user is not None
        with (
            self.feature(
                ["organizations:investigations", "organizations:investigations-slack-followups"]
            ),
            patch.object(deliver_slack_followup, "delay") as dispatch,
            patch("sentry.seer.entrypoints.slack.tasks._resolve_user", return_value=user),
            patch("sentry.seer.entrypoints.slack.followups.forward_workflow_request") as forward,
            patch.object(SlackIntegration, "update_message") as update_message,
            patch.object(SlackIntegration, "send_threaded_ephemeral_message") as ephemeral,
        ):
            for _ in range(2):
                assert submit_slack_followup(
                    organization=self.organization,
                    install=install,
                    user=user,
                    channel_id=CHANNEL_ID,
                    thread_ts=ANNOUNCEMENT_TS,
                    slack_user_id="U12345",
                    event_id="Ev123",
                    message_ts=LATER_TS,
                    prompt="Compare the deployment window.",
                )
            followup = SlackInvestigationFollowup.objects.get()
            assert followup.run_id == original_run.id
            dispatch.assert_called_once_with(followup_id=followup.id)

            receipt = {
                "workflowRunId": str(original_run.uuid),
                "requestId": str(followup.request_id),
            }
            forward.return_value = Response({**receipt, "status": "queued"})
            with mock_slack_response("chat_postMessage", body={"ok": True}) as ack:
                deliver_slack_followup(followup.id)
            assert forward.call_args.kwargs["data"]["workflowRunId"] == str(original_run.uuid)
            assert ack.call_args.kwargs["thread_ts"] == ANNOUNCEMENT_TS
            assert ack.call_args.kwargs["text"] == "Queued for this investigation."

            followup.update(next_check_at=timezone.now())
            forward.return_value = Response(
                {**receipt, "status": "succeeded", "summary": "Deploy verified."}
            )
            with (
                self.feature({"organizations:investigations-slack-followups": False}),
                patch.object(SlackSdkClient, "auth_test", return_value={"bot_id": "B123"}),
                patch(
                    "sentry.seer.entrypoints.slack.followups.get_thread_history",
                    return_value=[
                        {
                            "ts": LATER_TS,
                            "bot_id": "B123",
                            "metadata": ack.call_args.kwargs["metadata"],
                        }
                    ],
                ),
            ):
                deliver_slack_followup(followup.id)
            assert forward.call_args.args[1] == "/followups/status"
            deliver_slack_followup(followup.id)
            update_message.assert_called_once()
            assert update_message.call_args.kwargs["message_ts"] == LATER_TS
            ephemeral.assert_called_once()
            assert ephemeral.call_args.kwargs["renderable"]["text"] == "Deploy verified."


class UpdateInvestigationWorkObjectTest(AnnouncementTestBase):
    def setUp(self) -> None:
        super().setUp()
        self.organization.update_option("sentry:first_class_slack_seer_channel", CHANNEL_ID)
        self.mock_update = self.enterContext(
            mock_slack_response("chat_update", body={"ok": True, "ts": ANNOUNCEMENT_TS})
        )

    def test_announcement_is_edited_with_the_latest_work_object(self) -> None:
        self.announce()
        self.investigation.update(title="Checkout is slow because of a lock")

        update_investigation_work_object(investigation=self.investigation)

        update = self.mock_update.call_args.kwargs
        assert update["channel"] == CHANNEL_ID
        assert update["ts"] == ANNOUNCEMENT_TS
        assert update["text"] == ""
        assert update["blocks"] == []
        (entity,) = update["metadata"]["entities"]
        assert entity["external_ref"]["id"] == f"{self.organization.id}:{self.investigation.id}"
        assert entity["entity_payload"]["attributes"]["title"]["text"] == "Checkout is slow"
        assert entity["is_refreshable"] is False

    def test_every_announcement_is_edited(self) -> None:
        self.announce()
        with mock_slack_response("chat_postMessage", body={"ok": True, "ts": LATER_TS}):
            announce_investigation(
                investigation=self.investigation,
                headline="Checkout is slow because of a lock",
                summary="A lock blocked checkout",
                workflow_run_id=LATER_WORKFLOW_RUN_ID,
                integration_id=self.integration.id,
                channel_id=CHANNEL_ID,
            )

        update_investigation_work_object(investigation=self.investigation)

        # Slack doesn't share card contents between messages, so each one is edited.
        assert sorted(call.kwargs["ts"] for call in self.mock_update.call_args_list) == [
            ANNOUNCEMENT_TS,
            LATER_TS,
        ]

    def test_nothing_is_edited_before_the_announcement(self) -> None:
        update_investigation_work_object(investigation=self.investigation)

        self.mock_update.assert_not_called()

    def test_announcements_in_another_channel_are_left_alone(self) -> None:
        self.announce()
        self.organization.update_option("sentry:first_class_slack_seer_channel", "COTHER")

        update_investigation_work_object(investigation=self.investigation)

        self.mock_update.assert_not_called()

    def test_nothing_is_edited_without_the_feature(self) -> None:
        self.announce()

        with self.feature({"organizations:investigations-first-class-slack": False}):
            update_investigation_work_object(investigation=self.investigation)

        self.mock_update.assert_not_called()


class BuildInvestigationThreadContextTest(AnnouncementTestBase):
    def context(
        self, *, organization_id: int | None = None, thread_ts: str = ANNOUNCEMENT_TS
    ) -> str | None:
        return build_investigation_thread_context(
            organization_id=organization_id or self.organization.id,
            integration_id=self.integration.id,
            channel_id=CHANNEL_ID,
            thread_ts=thread_ts,
        )

    def test_alert_thread_describes_its_investigation(self) -> None:
        self.announce()

        context = self.context()

        assert context is not None
        assert f'Seer investigation {self.investigation.id}, "Checkout is slow"' in context
        assert self.investigation.get_absolute_url() in context
        assert "Summary: A slow query blocked checkout" in context

    def test_other_threads_have_no_context(self) -> None:
        self.announce()

        assert self.context(thread_ts="1712345678.999999") is None

    def test_investigation_of_another_organization_is_not_described(self) -> None:
        self.announce()

        assert self.context(organization_id=self.create_organization().id) is None
