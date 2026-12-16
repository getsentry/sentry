from copy import deepcopy
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import ANY, MagicMock, Mock, patch

import pytest
from django.db.models import QuerySet
from django.test import override_settings
from slack_sdk.models.blocks import ActionsBlock, ButtonElement, LinkButtonElement, SectionBlock
from slack_sdk.web import SlackResponse
from urllib3 import HTTPResponse

from fixtures.seer.webhooks import MOCK_RUN_ID, MOCK_SEER_WEBHOOKS
from sentry.constants import ObjectStatus
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.integrations.slack.integration import SlackIntegration
from sentry.integrations.slack.message_builder.routing import (
    SlackActionTracking,
    decode_action_id,
    encode_action_id,
)
from sentry.integrations.slack.message_builder.types import SlackAction
from sentry.integrations.slack.utils.errors import TypedSlackApiError
from sentry.integrations.types import EventLifecycleOutcome
from sentry.investigations.models import InvestigationOrchestrationRun
from sentry.investigations.models.orchestration import (
    InvestigationOrchestrationPhase,
    InvestigationOrchestrationStatus,
)
from sentry.models.group import Group
from sentry.models.groupopenperiod import GroupOpenPeriod
from sentry.notebooks.models import Notebook, NotebookActionRequestState
from sentry.notebooks.models.notebook import NotebookSourceType
from sentry.notifications.models.notificationthread import (
    NotificationThread,
    NotificationThreadObjectType,
)
from sentry.notifications.platform.service import serialize_notification_data
from sentry.notifications.platform.slack.provider import SlackRenderable
from sentry.notifications.platform.templates.seer import (
    AUTOFIX_DAILY_LIMIT_MESSAGE,
    AUTOFIX_OUT_OF_CREDITS_MESSAGE,
    SeerAgentError,
    SeerAgentOutOfCredits,
    SeerAgentResponse,
    SeerAgentWriteApproval,
    SeerAutofixUpdate,
)
from sentry.notifications.platform.threading import ThreadingService
from sentry.notifications.platform.tracking import NotificationLink, NotificationTrackingContext
from sentry.notifications.platform.types import (
    NotificationCategory,
    NotificationProviderKey,
    NotificationSource,
)
from sentry.notifications.utils.actions import BlockKitMessageAction
from sentry.seer.agent.client_models import (
    MemoryBlock,
    Message,
    PendingUserInput,
    RepoPRState,
    SeerRunState,
)
from sentry.seer.autofix.autofix_agent import SeerRepoAccess
from sentry.seer.autofix.feature.models import SINGLE_RUN_FEATURE_ID
from sentry.seer.autofix.utils import AutofixStoppingPoint, CodingAgentProviderType
from sentry.seer.entrypoints.cache import (
    SeerOperatorAutofixCache,
    SeerOperatorInvestigationCache,
)
from sentry.seer.entrypoints.operator import SeerAutofixOperator, process_autofix_updates
from sentry.seer.entrypoints.registry import investigation_entrypoint_registry
from sentry.seer.entrypoints.slack.cache import (
    SlackSeerAgentMessageCache,
    SlackSeerAgentReply,
    SlackSeerAgentReplyCache,
)
from sentry.seer.entrypoints.slack.entrypoint import (
    EntrypointSetupError,
    SlackAgentCachePayload,
    SlackAgentEntrypoint,
    SlackAutofixCachePayload,
    SlackAutofixEntrypoint,
    prepare_slack_thread_for_autofix_updates,
)
from sentry.seer.entrypoints.slack.investigation import (
    SlackInvestigationCachePayload,
    SlackInvestigationEntrypoint,
    SlackInvestigationThreadState,
    _get_investigation_lock,
    _get_investigation_thread,
)
from sentry.seer.entrypoints.slack.investigation_status import (
    MAX_NEXT_STEP_RATIONALE_LENGTH,
    MAX_SUMMARY_DESCRIPTION_LENGTH,
)
from sentry.seer.entrypoints.slack.messaging import (
    edit_thread_message,
    get_latest_thread_per_channel,
    process_thread_update,
    replace_investigation_buttons,
    schedule_all_thread_updates,
    send_thread_update,
    update_existing_message,
)
from sentry.seer.entrypoints.slack.types import SlackThreadDetails
from sentry.seer.entrypoints.types import SeerEntrypointKey
from sentry.seer.models import SeerAutomationHandoffConfiguration, SeerProjectPreference
from sentry.seer.models.run import SeerRunType
from sentry.sentry_apps.event_types import SentryAppEventType
from sentry.shared_integrations.exceptions import (
    IntegrationConfigurationError,
    IntegrationError,
    IntegrationResourceNotFoundError,
)
from sentry.silo.base import SiloMode
from sentry.testutils.asserts import assert_halt_metric
from sentry.testutils.cases import TestCase
from sentry.testutils.factories import Factories
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.helpers.options import override_options
from sentry.testutils.silo import assume_test_silo_mode
from sentry.utils import json
from sentry.utils.locking import UnableToAcquireLock

SEER_OUT_OF_CREDITS_TEXT = (
    "Your organization doesn't have enough Seer credits for this, so I stopped here. "
    "Add credits to continue."
)


def seer_repos_response(repos: list[SeerRepoAccess]) -> HTTPResponse:
    return HTTPResponse(body=json.dumps({"repos": repos}).encode(), status=200)


class SlackAutofixEntrypointTest(TestCase):
    def setUp(self) -> None:
        self.slack_user_id = "UXXXXXXXXX1"
        self.channel_id = "CXXXXXXXXX1"
        self.thread_ts = "1712345678.987654"
        self.thread = SlackThreadDetails(thread_ts=self.thread_ts, channel_id=self.channel_id)
        self.integration = self.create_integration(
            organization=self.organization,
            external_id="TXXXXXXXXX1",
            provider="slack",
        )
        self.slack_request = Mock()
        self.slack_request.integration = self.integration
        self.slack_request.channel_id = self.channel_id
        self.slack_request.user_id = self.slack_user_id
        self.slack_request.get_identity_user.return_value = self.user
        self.slack_request.data = {"message": {"ts": self.thread_ts}}
        self.action = BlockKitMessageAction(
            name=SlackAction.SEER_AUTOFIX_START.value,
            label="Fix with Seer",
            action_id=SlackAction.SEER_AUTOFIX_START.value,
            value=AutofixStoppingPoint.ROOT_CAUSE.value,
        )

    def _get_installation(self) -> SlackIntegration:
        installation = self.integration.get_installation(organization_id=self.organization.id)
        assert isinstance(installation, SlackIntegration)
        return installation

    def _create_update(
        self,
        current_point: AutofixStoppingPoint = AutofixStoppingPoint.ROOT_CAUSE,
    ) -> SeerAutofixUpdate:
        return SeerAutofixUpdate(
            run_id=MOCK_RUN_ID,
            organization_id=self.organization.id,
            project_id=self.group.project.id,
            group_id=self.group.id,
            current_point=current_point,
            group_link=self.group.get_absolute_url(),
        )

    def _get_entrypoint(self) -> SlackAutofixEntrypoint:
        return SlackAutofixEntrypoint(
            slack_request=self.slack_request,
            group=self.group,
            organization_id=self.organization.id,
            action=self.action,
        )

    def test_has_access(self) -> None:
        assert SlackAutofixEntrypoint.has_access(self.organization)

    @patch("sentry.integrations.slack.integration.SlackIntegration.send_threaded_ephemeral_message")
    def test_on_trigger_autofix_error(
        self, mock_send_threaded_ephemeral_message: MagicMock
    ) -> None:
        ep = self._get_entrypoint()
        ep.on_trigger_autofix_error(error="Test error")
        mock_send_threaded_ephemeral_message.assert_called_with(
            channel_id=self.channel_id,
            thread_ts=self.thread_ts,
            renderable=ANY,
            slack_user_id=self.slack_request.user_id,
        )

    @patch("sentry.integrations.slack.integration.SlackIntegration.send_threaded_ephemeral_message")
    @patch(
        "sentry.integrations.slack.integration.SlackIntegration.send_threaded_message",
        return_value={"ok": True, "ts": "1234567890.000100"},
    )
    def test_on_trigger_autofix_out_of_credits_replies_in_thread_for_new_run(
        self,
        mock_send_threaded_message: MagicMock,
        mock_send_threaded_ephemeral_message: MagicMock,
    ) -> None:
        ep = self._get_entrypoint()
        ep.on_trigger_autofix_out_of_credits(started=False, denial_reason=None)
        mock_send_threaded_message.assert_called_once_with(
            channel_id=self.channel_id,
            thread_ts=self.thread_ts,
            renderable=ANY,
        )
        mock_send_threaded_ephemeral_message.assert_not_called()
        blocks = str(mock_send_threaded_message.call_args.kwargs["renderable"]["blocks"])
        assert AUTOFIX_OUT_OF_CREDITS_MESSAGE in blocks
        assert "Configure auto-reload" in blocks

    @patch("sentry.integrations.slack.integration.SlackIntegration.send_threaded_message")
    @patch("sentry.integrations.slack.integration.SlackIntegration.send_threaded_ephemeral_message")
    def test_on_trigger_autofix_out_of_credits_is_ephemeral_for_started_run(
        self,
        mock_send_threaded_ephemeral_message: MagicMock,
        mock_send_threaded_message: MagicMock,
    ) -> None:
        ep = self._get_entrypoint()
        ep.on_trigger_autofix_out_of_credits(started=True, denial_reason=None)
        mock_send_threaded_ephemeral_message.assert_called_once_with(
            channel_id=self.channel_id,
            thread_ts=self.thread_ts,
            renderable=ANY,
            slack_user_id=self.slack_request.user_id,
        )
        mock_send_threaded_message.assert_not_called()
        blocks = str(mock_send_threaded_ephemeral_message.call_args.kwargs["renderable"]["blocks"])
        assert AUTOFIX_OUT_OF_CREDITS_MESSAGE in blocks
        assert "Configure auto-reload" in blocks

    @patch("sentry.integrations.slack.integration.SlackIntegration.update_message")
    def test_on_trigger_autofix_success(self, mock_update_message: MagicMock) -> None:
        self.slack_request.data = {
            "message": {
                "ts": self.thread_ts,
                "text": "Issue notification",
                "blocks": [],
            }
        }
        ep = self._get_entrypoint()
        ep.on_trigger_autofix_success(run_id=MOCK_RUN_ID)
        mock_update_message.assert_called_once()

    @patch("sentry.integrations.slack.integration.SlackIntegration.send_threaded_ephemeral_message")
    def test_on_trigger_handoff_error(
        self, mock_send_threaded_ephemeral_message: MagicMock
    ) -> None:
        ep = self._get_entrypoint()
        ep.on_trigger_handoff_error(error="boom")
        mock_send_threaded_ephemeral_message.assert_called_once()

    @patch("sentry.integrations.slack.integration.SlackIntegration.update_message")
    def test_on_trigger_handoff_success(self, mock_update_message: MagicMock) -> None:
        self.slack_request.data = {
            "message": {"ts": self.thread_ts, "text": "Issue notification", "blocks": []}
        }
        ep = self._get_entrypoint()
        ep.on_trigger_handoff_success(
            run_id=MOCK_RUN_ID,
            target=CodingAgentProviderType.CURSOR_BACKGROUND_AGENT,
        )
        mock_update_message.assert_called_once()
        renderable = mock_update_message.call_args.kwargs["renderable"]
        # Footer working text should mention the target.
        assert any(
            "Handing off to Cursor" in (block.text.text if getattr(block, "text", None) else "")
            for block in renderable["blocks"]
        )

    @patch("sentry.seer.autofix.utils.read_preference_from_sentry_db")
    def test_create_autofix_cache_payload(self, mock_read_pref: MagicMock) -> None:
        mock_read_pref.return_value = SeerProjectPreference(
            organization_id=self.organization.id,
            project_id=self.group.project.id,
            repositories=[],
        )
        ep = self._get_entrypoint()
        cache_payload = ep.create_autofix_cache_payload()
        SlackAutofixCachePayload(**cache_payload)
        assert cache_payload["group_link"] == SlackAutofixEntrypoint.get_group_link(self.group)
        assert cache_payload["organization_id"] == self.organization.id
        assert cache_payload["integration_id"] == self.integration.id
        assert cache_payload["project_id"] == self.group.project.id
        assert cache_payload["group_id"] == self.group.id
        assert cache_payload["threads"] == [self.thread]
        assert cache_payload["handoff_target"] is None

    @patch("sentry.seer.autofix.utils.read_preference_from_sentry_db")
    def test_create_autofix_cache_payload_captures_handoff_target(
        self, mock_read_pref: MagicMock
    ) -> None:
        mock_read_pref.return_value = SeerProjectPreference(
            organization_id=self.organization.id,
            project_id=self.group.project.id,
            repositories=[],
            automation_handoff=SeerAutomationHandoffConfiguration(
                handoff_point="root_cause",
                target=CodingAgentProviderType.CURSOR_BACKGROUND_AGENT,
                integration_id=789,
            ),
        )
        ep = self._get_entrypoint()
        cache_payload = ep.create_autofix_cache_payload()
        assert cache_payload["handoff_target"] == CodingAgentProviderType.CURSOR_BACKGROUND_AGENT

    @patch(
        "sentry.seer.agent.client.make_agent_repos_request",
        return_value=HTTPResponse(body=b"", status=500),
    )
    @patch("sentry.seer.entrypoints.slack.entrypoint.schedule_all_thread_updates")
    def test_on_autofix_update(
        self, mock_schedule_all_thread_updates: MagicMock, _mock_repos: MagicMock
    ) -> None:
        ep = self._get_entrypoint()
        for event_type, event_payload in MOCK_SEER_WEBHOOKS.items():
            cache_payload = ep.create_autofix_cache_payload()
            ep.on_autofix_update(
                event_type=event_type, event_payload=event_payload, cache_payload=cache_payload
            )
            mock_schedule_all_thread_updates.assert_called_with(
                threads=cache_payload["threads"],
                integration_id=cache_payload["integration_id"],
                organization_id=cache_payload["organization_id"],
                data=ANY,
            )

    def _update_for(self, event_type: SentryAppEventType) -> SeerAutofixUpdate:
        ep = self._get_entrypoint()
        with patch(
            "sentry.seer.entrypoints.slack.entrypoint.schedule_all_thread_updates"
        ) as mock_schedule:
            ep.on_autofix_update(
                event_type=event_type,
                event_payload=MOCK_SEER_WEBHOOKS[event_type],
                cache_payload=ep.create_autofix_cache_payload(),
            )
        return mock_schedule.call_args.kwargs["data"]

    def _create_single_run(self, stopping_point: AutofixStoppingPoint) -> None:
        run = self.create_seer_run(
            organization=self.organization,
            type=SeerRunType.FEATURE_RUN,
            seer_run_state_id=MOCK_RUN_ID,
        )
        self.create_seer_agent_run(
            run=run, source=SINGLE_RUN_FEATURE_ID, extras={"stopping_point": stopping_point.value}
        )

    def test_single_run_root_cause_hides_plan_a_solution(self) -> None:
        self._create_single_run(AutofixStoppingPoint.CODE_CHANGES)
        update = self._update_for(SentryAppEventType.SEER_ROOT_CAUSE_COMPLETED)
        assert update.has_next_trigger is False

    def test_step_run_root_cause_keeps_plan_a_solution(self) -> None:
        self.create_seer_run(organization=self.organization, seer_run_state_id=MOCK_RUN_ID)
        update = self._update_for(SentryAppEventType.SEER_ROOT_CAUSE_COMPLETED)
        assert update.has_next_trigger is True

    def test_single_run_opening_its_own_pr_hides_draft_a_pr(self) -> None:
        self._create_single_run(AutofixStoppingPoint.OPEN_PR)
        update = self._update_for(SentryAppEventType.SEER_CODING_COMPLETED)
        assert update.has_next_trigger is False

    @override_settings(SENTRY_SELF_HOSTED=False)
    @patch("sentry.seer.agent.client.make_agent_repos_request")
    def test_single_run_stopping_at_code_changes_keeps_draft_a_pr(
        self, mock_repos: MagicMock
    ) -> None:
        mock_repos.return_value = seer_repos_response(
            [{"repo_name": "owner/repo", "has_write_access": True}]
        )
        self._create_single_run(AutofixStoppingPoint.CODE_CHANGES)
        update = self._update_for(SentryAppEventType.SEER_CODING_COMPLETED)
        assert update.has_next_trigger is True

    def test_on_autofix_update_combines_earlier_stages(self) -> None:
        ep = self._get_entrypoint()
        event_payload = {
            **MOCK_SEER_WEBHOOKS[SentryAppEventType.SEER_PR_CREATED],
            "earlier_stages": [
                {"event_type": event_type.value, "event_payload": MOCK_SEER_WEBHOOKS[event_type]}
                for event_type in (
                    SentryAppEventType.SEER_ROOT_CAUSE_COMPLETED,
                    SentryAppEventType.SEER_CODING_COMPLETED,
                )
            ],
        }
        with patch(
            "sentry.seer.entrypoints.slack.entrypoint.schedule_all_thread_updates"
        ) as mock_schedule:
            ep.on_autofix_update(
                event_type=SentryAppEventType.SEER_PR_CREATED,
                event_payload=event_payload,
                cache_payload=ep.create_autofix_cache_payload(),
            )

        data = mock_schedule.call_args.kwargs["data"]
        assert data.current_point == AutofixStoppingPoint.OPEN_PR
        root_cause, coding = data.earlier_stages
        assert root_cause.current_point == AutofixStoppingPoint.ROOT_CAUSE
        assert root_cause.summary == "Test description"
        assert coding.current_point == AutofixStoppingPoint.CODE_CHANGES
        assert (
            coding.changes
            == MOCK_SEER_WEBHOOKS[SentryAppEventType.SEER_CODING_COMPLETED]["changes"]
        )

    @override_settings(SENTRY_SELF_HOSTED=False)
    @patch("sentry.seer.agent.client.make_agent_repos_request")
    def test_coding_completed_hides_draft_a_pr_without_write_access(
        self, mock_repos: MagicMock
    ) -> None:
        mock_repos.return_value = seer_repos_response(
            [{"repo_name": "owner/repo", "has_write_access": False}]
        )
        update = self._update_for(SentryAppEventType.SEER_CODING_COMPLETED)
        assert update.has_next_trigger is False
        assert mock_repos.call_args.args[0] == {
            "run_id": MOCK_RUN_ID,
            "organization_id": self.organization.id,
        }

    @override_settings(SENTRY_SELF_HOSTED=False)
    @patch("sentry.seer.agent.client.make_agent_repos_request")
    def test_coding_completed_keeps_draft_a_pr_when_seer_cannot_report_access(
        self, mock_repos: MagicMock
    ) -> None:
        mock_repos.return_value = HTTPResponse(body=b"", status=500)
        update = self._update_for(SentryAppEventType.SEER_CODING_COMPLETED)
        assert update.has_next_trigger is True

    @patch.object(SeerAutofixOperator, "has_access", return_value=True)
    @patch(
        "sentry.integrations.slack.integration.SlackIntegration.send_threaded_message",
        return_value={"ok": True, "ts": "1234567890.000100"},
    )
    def test_pr_created_and_ready_for_review_post_one_slack_message(
        self, mock_send_threaded_message: MagicMock, _mock_has_access: MagicMock
    ) -> None:
        SeerOperatorAutofixCache.populate_post_autofix_cache(
            entrypoint_key=SeerEntrypointKey.SLACK,
            run_id=MOCK_RUN_ID,
            cache_payload=self._get_entrypoint().create_autofix_cache_payload(),
        )

        # Non-draft PRs emit both signals back to back from the completion hook
        with self.tasks():
            for event_type in (
                SentryAppEventType.SEER_PR_CREATED,
                SentryAppEventType.SEER_PR_READY_FOR_REVIEW,
            ):
                process_autofix_updates(
                    event_type=event_type,
                    event_payload={**MOCK_SEER_WEBHOOKS[event_type], "group_id": self.group.id},
                    organization_id=self.organization.id,
                )

        mock_send_threaded_message.assert_called_once_with(
            channel_id=self.channel_id,
            thread_ts=self.thread_ts,
            renderable=ANY,
        )
        renderable = mock_send_threaded_message.call_args.kwargs["renderable"]
        assert "https://github.com/owner/repo/pull/123" in str(renderable["blocks"])

    @patch.object(SeerAutofixOperator, "has_access", return_value=True)
    @patch("sentry.integrations.slack.integration.SlackIntegration.send_threaded_ephemeral_message")
    @patch(
        "sentry.integrations.slack.integration.SlackIntegration.send_threaded_message",
        return_value={"ok": True, "ts": "1234567890.000100"},
    )
    def test_errored_run_posts_to_every_thread(
        self,
        mock_send_threaded_message: MagicMock,
        mock_send_threaded_ephemeral_message: MagicMock,
        _mock_has_access: MagicMock,
    ) -> None:
        other_thread = SlackThreadDetails(channel_id="C0OTHER", thread_ts="1234567890.999999")
        cache_payload = self._get_entrypoint().create_autofix_cache_payload()
        cache_payload["threads"] = [self.thread, other_thread]
        SeerOperatorAutofixCache.populate_post_autofix_cache(
            entrypoint_key=SeerEntrypointKey.SLACK,
            run_id=MOCK_RUN_ID,
            cache_payload=cache_payload,
        )

        with self.tasks():
            process_autofix_updates(
                event_type=SentryAppEventType.SEER_ERRORED,
                event_payload={"run_id": MOCK_RUN_ID, "group_id": self.group.id},
                organization_id=self.organization.id,
            )

        posted_to = [
            (call.kwargs["channel_id"], call.kwargs["thread_ts"])
            for call in mock_send_threaded_message.call_args_list
        ]
        assert sorted(posted_to) == sorted(
            [
                (self.thread["channel_id"], self.thread["thread_ts"]),
                (other_thread["channel_id"], other_thread["thread_ts"]),
            ]
        )
        renderable = mock_send_threaded_message.call_args.kwargs["renderable"]
        assert "couldn't finish working on this issue" in str(renderable["blocks"])
        mock_send_threaded_ephemeral_message.assert_not_called()

    @patch.object(SeerAutofixOperator, "has_access", return_value=True)
    @patch(
        "sentry.integrations.slack.integration.SlackIntegration.send_threaded_message",
        return_value={"ok": True, "ts": "1234567890.000100"},
    )
    def test_stopped_run_posts_the_reason_and_suggestion(
        self, mock_send_threaded_message: MagicMock, _mock_has_access: MagicMock
    ) -> None:
        SeerOperatorAutofixCache.populate_post_autofix_cache(
            entrypoint_key=SeerEntrypointKey.SLACK,
            run_id=MOCK_RUN_ID,
            cache_payload=self._get_entrypoint().create_autofix_cache_payload(),
        )
        stop = {"reason": "The API key expired.", "suggestion": "Rotate the key."}

        with self.tasks():
            process_autofix_updates(
                event_type=SentryAppEventType.SEER_STOPPED,
                event_payload={"run_id": MOCK_RUN_ID, "group_id": self.group.id, "stop": stop},
                organization_id=self.organization.id,
            )

        renderable = mock_send_threaded_message.call_args.kwargs["renderable"]
        assert renderable["text"] == "Seer stopped early"
        assert "The API key expired." in str(renderable["blocks"])
        assert "Rotate the key." in str(renderable["blocks"])

    @patch.object(SeerAutofixOperator, "has_access", return_value=True)
    @patch(
        "sentry.integrations.slack.integration.SlackIntegration.send_threaded_message",
        return_value={"ok": True, "ts": "1234567890.000100"},
    )
    def test_stopped_run_posts_earlier_stages_and_stop_as_one_message(
        self, mock_send_threaded_message: MagicMock, _mock_has_access: MagicMock
    ) -> None:
        SeerOperatorAutofixCache.populate_post_autofix_cache(
            entrypoint_key=SeerEntrypointKey.SLACK,
            run_id=MOCK_RUN_ID,
            cache_payload=self._get_entrypoint().create_autofix_cache_payload(),
        )
        root_cause = SentryAppEventType.SEER_ROOT_CAUSE_COMPLETED
        stop = {"reason": "The API key expired.", "suggestion": "Rotate the key."}

        with self.tasks():
            process_autofix_updates(
                event_type=SentryAppEventType.SEER_STOPPED,
                event_payload={
                    "run_id": MOCK_RUN_ID,
                    "group_id": self.group.id,
                    "stop": stop,
                    "earlier_stages": [
                        {
                            "event_type": root_cause.value,
                            "event_payload": MOCK_SEER_WEBHOOKS[root_cause],
                        }
                    ],
                },
                organization_id=self.organization.id,
            )

        mock_send_threaded_message.assert_called_once()
        blocks = str(mock_send_threaded_message.call_args.kwargs["renderable"]["blocks"])
        assert blocks.index("Root Cause Analysis") < blocks.index("The API key expired.")
        assert "Rotate the key." in blocks

    @patch("sentry.integrations.slack.integration.SlackIntegration.send_threaded_ephemeral_message")
    def test_on_trigger_autofix_out_of_credits_for_daily_limit(
        self, mock_send_threaded_ephemeral_message: MagicMock
    ) -> None:
        ep = self._get_entrypoint()
        ep.on_trigger_autofix_out_of_credits(started=True, denial_reason="daily_cap_exceeded")
        blocks = str(mock_send_threaded_ephemeral_message.call_args.kwargs["renderable"]["blocks"])
        assert AUTOFIX_DAILY_LIMIT_MESSAGE in blocks
        assert "Configure auto-reload" in blocks

    @patch.object(SeerAutofixOperator, "has_access", return_value=True)
    @patch(
        "sentry.integrations.slack.integration.SlackIntegration.send_threaded_message",
        return_value={"ok": True, "ts": "1234567890.000100"},
    )
    def test_out_of_credits_run_at_the_daily_limit_posts_daily_limit_message(
        self,
        mock_send_threaded_message: MagicMock,
        _mock_has_access: MagicMock,
    ) -> None:
        SeerOperatorAutofixCache.populate_post_autofix_cache(
            entrypoint_key=SeerEntrypointKey.SLACK,
            run_id=MOCK_RUN_ID,
            cache_payload=self._get_entrypoint().create_autofix_cache_payload(),
        )

        with self.tasks():
            process_autofix_updates(
                event_type=SentryAppEventType.SEER_ERRORED,
                event_payload={
                    "run_id": MOCK_RUN_ID,
                    "group_id": self.group.id,
                    "failure_reason": "out_of_credits",
                    "denial_reason": "daily_cap_exceeded",
                },
                organization_id=self.organization.id,
            )

        blocks = str(mock_send_threaded_message.call_args.kwargs["renderable"]["blocks"])
        assert AUTOFIX_DAILY_LIMIT_MESSAGE in blocks
        assert "Configure auto-reload" in blocks

    @patch.object(SeerAutofixOperator, "has_access", return_value=True)
    @patch(
        "sentry.integrations.slack.integration.SlackIntegration.send_threaded_message",
        return_value={"ok": True, "ts": "1234567890.000100"},
    )
    def test_out_of_credits_run_posts_out_of_credits_message(
        self,
        mock_send_threaded_message: MagicMock,
        _mock_has_access: MagicMock,
    ) -> None:
        SeerOperatorAutofixCache.populate_post_autofix_cache(
            entrypoint_key=SeerEntrypointKey.SLACK,
            run_id=MOCK_RUN_ID,
            cache_payload=self._get_entrypoint().create_autofix_cache_payload(),
        )

        with self.tasks():
            process_autofix_updates(
                event_type=SentryAppEventType.SEER_ERRORED,
                event_payload={
                    "run_id": MOCK_RUN_ID,
                    "group_id": self.group.id,
                    "failure_reason": "out_of_credits",
                },
                organization_id=self.organization.id,
            )

        blocks = str(mock_send_threaded_message.call_args.kwargs["renderable"]["blocks"])
        assert AUTOFIX_OUT_OF_CREDITS_MESSAGE in blocks
        assert "Configure auto-reload" in blocks
        assert "couldn't finish working on this issue" not in blocks

    @patch("sentry.integrations.slack.integration.SlackIntegration.send_threaded_ephemeral_message")
    @patch(
        "sentry.integrations.slack.integration.SlackIntegration.send_threaded_message",
        return_value={"ok": True, "ts": "1234567890.000100"},
    )
    def test_send_thread_update(
        self, mock_send_threaded_message: MagicMock, mock_send_threaded_ephemeral_message: MagicMock
    ) -> None:
        data = self._create_update(AutofixStoppingPoint.SOLUTION)
        install = self._get_installation()

        assert send_thread_update(install=install, thread=self.thread, data=data) == (
            "1234567890.000100"
        )
        mock_send_threaded_message.assert_called_with(
            channel_id=self.thread["channel_id"],
            thread_ts=self.thread["thread_ts"],
            renderable=ANY,
        )
        mock_send_threaded_ephemeral_message.assert_not_called()

        mock_send_threaded_message.reset_mock()
        send_thread_update(
            install=install,
            thread=self.thread,
            data=data,
            ephemeral_user_id=self.slack_user_id,
        )
        mock_send_threaded_message.assert_not_called()
        mock_send_threaded_ephemeral_message.assert_called_with(
            channel_id=self.thread["channel_id"],
            thread_ts=self.thread["thread_ts"],
            renderable=ANY,
            slack_user_id=self.slack_user_id,
        )

    @override_options({"notifications.tracking.sources": [NotificationSource.SEER_AUTOFIX_UPDATE]})
    @patch(
        "sentry.notifications.platform.templates.seer.organization_service.get_option",
        return_value=True,
    )
    @patch("sentry.seer.entrypoints.slack.messaging.record_sent")
    @patch(
        "sentry.integrations.slack.integration.SlackIntegration.send_threaded_message",
        return_value={"ok": True, "ts": "1234567890.000100"},
    )
    def test_send_thread_update_tracks_buttons_and_records_sent(
        self,
        mock_send_threaded_message: MagicMock,
        mock_record_sent: MagicMock,
        _mock_get_option: MagicMock,
    ) -> None:
        data = self._create_update(AutofixStoppingPoint.ROOT_CAUSE)

        send_thread_update(install=self._get_installation(), thread=self.thread, data=data)

        context = NotificationTrackingContext(
            source=NotificationSource.SEER_AUTOFIX_UPDATE,
            provider=NotificationProviderKey.SLACK,
            category=NotificationCategory.SEER,
            notification_uuid=data.notification_uuid,
            organization_id=self.organization.id,
        )
        mock_record_sent.assert_called_once_with(
            context, links={NotificationLink.ISSUE, SlackAction.SEER_AUTOFIX_START}
        )
        renderable: SlackRenderable = mock_send_threaded_message.call_args.kwargs["renderable"]
        tracked_actions = [
            routing_data
            for block in renderable["blocks"]
            if isinstance(block, ActionsBlock)
            for element in block.elements
            if isinstance(element, ButtonElement)
            and element.action_id
            and (routing_data := decode_action_id(element.action_id)).tracking is not None
        ]
        assert [routing_data.action for routing_data in tracked_actions] == [
            SlackAction.SEER_AUTOFIX_START
        ]
        assert tracked_actions[0].tracking == SlackActionTracking(
            notification_uuid=data.notification_uuid,
            source=NotificationSource.SEER_AUTOFIX_UPDATE,
        )

    @patch("sentry.seer.entrypoints.slack.messaging.record_sent")
    @patch(
        "sentry.integrations.slack.integration.SlackIntegration.send_threaded_message",
        return_value=None,
    )
    def test_send_thread_update_without_response_does_not_record_sent(
        self, _mock_send_threaded_message: MagicMock, mock_record_sent: MagicMock
    ) -> None:
        send_thread_update(
            install=self._get_installation(), thread=self.thread, data=self._create_update()
        )

        mock_record_sent.assert_not_called()

    @patch(
        "sentry.integrations.slack.integration.SlackIntegration.send_threaded_ephemeral_message",
        side_effect=TimeoutError,
    )
    def test_send_thread_update_normalizes_timeout(self, _mock_send_ephemeral: MagicMock) -> None:
        install = self._get_installation()

        with pytest.raises(IntegrationError):
            send_thread_update(
                install=install,
                thread=self.thread,
                data=self._create_update(),
                ephemeral_user_id=self.slack_user_id,
            )

    @patch("sentry.integrations.slack.integration.SlackIntegration.update_message")
    def test_update_existing_message(self, mock_update_message: MagicMock) -> None:
        self.slack_request.data = {
            "message": {
                "ts": self.thread_ts,
                "text": "Issue notification",
                "blocks": [
                    {"type": "section", "text": {"type": "plain_text", "text": "Issue found"}},
                    {
                        "type": "actions",
                        "elements": [
                            {
                                "type": "button",
                                "action_id": "seer_autofix_start",
                                "value": AutofixStoppingPoint.SOLUTION.value,
                                "text": {"type": "plain_text", "text": "Plan a Solution"},
                            },
                            {
                                "type": "button",
                                "action_id": "other_action",
                                "text": {"type": "plain_text", "text": "Other Action"},
                            },
                        ],
                    },
                ],
            }
        }

        data = self._create_update(AutofixStoppingPoint.ROOT_CAUSE)
        install = self._get_installation()
        update_existing_message(
            request=self.slack_request,
            install=install,
            channel_id=self.channel_id,
            message_ts=self.thread_ts,
            data=data,
            has_complete_stage=False,
            slack_user_id=self.slack_user_id,
        )

        mock_update_message.assert_called_once()
        call_args = mock_update_message.call_args
        assert call_args.kwargs["channel_id"] == self.channel_id
        assert call_args.kwargs["message_ts"] == self.thread_ts
        renderable = call_args.kwargs["renderable"]
        # Original section block + actions block (with non-autofix button) + footer section
        assert len(renderable["blocks"]) == 3
        # The second block is an ActionsBlock with only the non-autofix button remaining
        actions_block = renderable["blocks"][1]
        assert len(actions_block.elements) == 1
        assert actions_block.elements[0].action_id == "other_action"

    @patch("sentry.integrations.slack.integration.SlackIntegration.update_message")
    def test_on_trigger_autofix_success_updates_message(
        self, mock_update_message: MagicMock
    ) -> None:
        self.slack_request.data = {
            "message": {
                "ts": self.thread_ts,
                "text": "Issue notification",
                "blocks": [
                    {
                        "type": "actions",
                        "elements": [
                            {
                                "type": "button",
                                "action_id": "seer_autofix_start",
                                "value": AutofixStoppingPoint.SOLUTION.value,
                                "text": {"type": "plain_text", "text": "Plan a Solution"},
                            },
                        ],
                    }
                ],
            }
        }

        ep = self._get_entrypoint()
        ep.on_trigger_autofix_success(run_id=MOCK_RUN_ID)

        mock_update_message.assert_called_once()

    def test_get_autofix_lock_key(self) -> None:
        lock_key = SlackAutofixEntrypoint.get_autofix_lock_key(
            group_id=self.group.id,
            stopping_point=AutofixStoppingPoint.ROOT_CAUSE,
        )
        assert lock_key is not None
        assert "autofix:entrypoint:slack" in lock_key
        assert str(self.group.id) in lock_key
        assert AutofixStoppingPoint.ROOT_CAUSE.value in lock_key

    @patch("sentry.seer.entrypoints.slack.messaging.process_thread_update")
    def test_schedule_all_thread_updates(self, mock_process_thread_update: MagicMock) -> None:
        threads = [
            SlackThreadDetails(thread_ts="1234567890.123456", channel_id="C1234567890"),
            SlackThreadDetails(thread_ts="1234567890.654321", channel_id="C0987654321"),
        ]
        data = self._create_update(AutofixStoppingPoint.SOLUTION)

        schedule_all_thread_updates(
            threads=threads,
            integration_id=self.integration.id,
            organization_id=self.organization.id,
            data=data,
        )

        assert mock_process_thread_update.apply_async.call_count == len(threads)

    @patch("sentry.seer.entrypoints.slack.messaging.process_thread_update")
    def test_schedule_all_thread_updates_one_thread_per_channel(
        self, mock_process_thread_update: MagicMock
    ) -> None:
        busy_channel = [
            SlackThreadDetails(thread_ts=f"1234567890.{i:06d}", channel_id="CBUSY000000")
            for i in range(100)
        ]
        quiet_channel = SlackThreadDetails(thread_ts="1234567890.999999", channel_id="CQUIET00000")

        schedule_all_thread_updates(
            threads=[quiet_channel, *busy_channel],
            integration_id=self.integration.id,
            organization_id=self.organization.id,
            data=self._create_update(AutofixStoppingPoint.SOLUTION),
        )

        scheduled = [
            call.kwargs["kwargs"]["thread"]
            for call in mock_process_thread_update.apply_async.call_args_list
        ]
        assert scheduled == [quiet_channel, busy_channel[-1]]

    def test_get_latest_thread_per_channel(self) -> None:
        older = SlackThreadDetails(thread_ts="1.000001", channel_id="C1")
        same_ts_other_channel = SlackThreadDetails(thread_ts="1.000001", channel_id="C2")
        latest = SlackThreadDetails(thread_ts="1.000002", channel_id="C1")

        assert get_latest_thread_per_channel([older, same_ts_other_channel, latest]) == [
            latest,
            same_ts_other_channel,
        ]

    @patch(
        "sentry.integrations.slack.integration.SlackIntegration.send_threaded_message",
        return_value={"ok": True, "ts": "1234567890.000100"},
    )
    def test_process_thread_update(self, mock_send_threaded_message: MagicMock) -> None:
        data = self._create_update(AutofixStoppingPoint.SOLUTION)
        serialized_data = serialize_notification_data(data)

        process_thread_update(
            integration_id=self.integration.id,
            organization_id=self.organization.id,
            thread=self.thread,
            serialized_data=serialized_data,
        )

        mock_send_threaded_message.assert_called_once_with(
            channel_id=self.thread["channel_id"],
            thread_ts=self.thread["thread_ts"],
            renderable=ANY,
        )

    @patch(
        "sentry.seer.entrypoints.slack.entrypoint.SeerOperatorAutofixCache.populate_pre_autofix_cache",
        return_value={"key": "just_returning_for_logging", "source": "group_id"},
    )
    @patch("sentry.seer.entrypoints.slack.entrypoint.SeerOperatorAutofixCache.get")
    def test_prepare_slack_thread_for_autofix_updates_empty_cache(
        self, mock_cache_get: MagicMock, mock_populate_cache: MagicMock
    ) -> None:
        mock_cache_get.return_value = None
        mock_populate_cache.return_value = {"key": "test_key", "source": "group_id"}

        prepare_slack_thread_for_autofix_updates(
            thread_ts=self.thread_ts,
            channel_id=self.channel_id,
            organization_id=self.organization.id,
            integration_id=self.integration.id,
            group=self.group,
        )

        mock_populate_cache.assert_called_once()
        call_kwargs = mock_populate_cache.call_args.kwargs
        cache_payload = call_kwargs["cache_payload"]
        assert len(cache_payload["threads"]) == 1
        assert cache_payload["threads"][0]["thread_ts"] == self.thread_ts
        assert cache_payload["threads"][0]["channel_id"] == self.channel_id

    @patch(
        "sentry.seer.entrypoints.slack.entrypoint.SeerOperatorAutofixCache.populate_pre_autofix_cache",
        return_value={"key": "just_returning_for_logging", "source": "group_id"},
    )
    @patch("sentry.seer.entrypoints.slack.entrypoint.SeerOperatorAutofixCache.get")
    def test_prepare_slack_thread_for_autofix_updates_merges_threads(
        self, mock_cache_get: MagicMock, mock_populate_cache: MagicMock
    ) -> None:
        existing_thread = SlackThreadDetails(
            thread_ts="9876543210.123456", channel_id="CEXISTING00"
        )
        mock_cache_get.return_value = {
            "payload": {"threads": [existing_thread]},
            "source": "group_id",
            "key": "test_key",
        }
        mock_populate_cache.return_value = {"key": "test_key", "source": "group_id"}

        prepare_slack_thread_for_autofix_updates(
            thread_ts=self.thread_ts,
            channel_id=self.channel_id,
            organization_id=self.organization.id,
            integration_id=self.integration.id,
            group=self.group,
        )

        mock_populate_cache.assert_called_once()
        call_kwargs = mock_populate_cache.call_args.kwargs
        cache_payload = call_kwargs["cache_payload"]
        assert len(cache_payload["threads"]) == 2
        assert existing_thread in cache_payload["threads"]
        new_thread = SlackThreadDetails(thread_ts=self.thread_ts, channel_id=self.channel_id)
        assert new_thread in cache_payload["threads"]

    @patch(
        "sentry.seer.entrypoints.slack.entrypoint.SeerOperatorAutofixCache.populate_pre_autofix_cache",
        return_value={"key": "just_returning_for_logging", "source": "group_id"},
    )
    @patch("sentry.seer.entrypoints.slack.entrypoint.SeerOperatorAutofixCache.get")
    def test_prepare_slack_thread_for_autofix_updates_no_duplicate_threads(
        self, mock_cache_get: MagicMock, mock_populate_cache: MagicMock
    ) -> None:
        existing_thread = SlackThreadDetails(thread_ts=self.thread_ts, channel_id=self.channel_id)
        mock_cache_get.return_value = {
            "payload": {"threads": [existing_thread]},
            "source": "group_id",
            "key": "test_key",
        }

        prepare_slack_thread_for_autofix_updates(
            thread_ts=self.thread_ts,
            channel_id=self.channel_id,
            organization_id=self.organization.id,
            integration_id=self.integration.id,
            group=self.group,
        )

        mock_populate_cache.assert_called_once()
        call_kwargs = mock_populate_cache.call_args.kwargs
        cache_payload = call_kwargs["cache_payload"]
        assert len(cache_payload["threads"]) == 1

    @patch(
        "sentry.seer.entrypoints.slack.entrypoint.SeerOperatorAutofixCache.populate_pre_autofix_cache",
        return_value={"key": "just_returning_for_logging", "source": "group_id"},
    )
    @patch("sentry.seer.entrypoints.slack.entrypoint.SeerOperatorAutofixCache.get")
    def test_prepare_slack_thread_for_autofix_updates_keeps_latest_thread_per_channel(
        self, mock_cache_get: MagicMock, mock_populate_cache: MagicMock
    ) -> None:
        other_channel_thread = SlackThreadDetails(
            thread_ts="9876543210.000001", channel_id="CEXISTING00"
        )
        older_same_channel_thread = SlackThreadDetails(
            thread_ts="9876543210.000002", channel_id=self.channel_id
        )
        mock_cache_get.return_value = {
            "payload": {"threads": [other_channel_thread, older_same_channel_thread]},
            "source": "group_id",
            "key": "test_key",
        }

        prepare_slack_thread_for_autofix_updates(
            thread_ts=self.thread_ts,
            channel_id=self.channel_id,
            organization_id=self.organization.id,
            integration_id=self.integration.id,
            group=self.group,
        )

        cache_payload = mock_populate_cache.call_args.kwargs["cache_payload"]
        new_thread = SlackThreadDetails(thread_ts=self.thread_ts, channel_id=self.channel_id)
        assert cache_payload["threads"] == [other_channel_thread, new_thread]

    @patch("sentry.integrations.slack.integration.SlackIntegration.update_message")
    def test_update_existing_message_removes_all_buttons_for_non_root_cause(
        self, mock_update_message: MagicMock
    ) -> None:
        self.slack_request.data = {
            "message": {
                "ts": self.thread_ts,
                "text": "Issue notification",
                "blocks": [
                    {"type": "section", "text": {"type": "plain_text", "text": "Issue found"}},
                    {
                        "type": "actions",
                        "elements": [
                            {
                                "type": "button",
                                "action_id": "seer_autofix_start",
                                "value": AutofixStoppingPoint.SOLUTION.value,
                                "text": {"type": "plain_text", "text": "Plan a Solution"},
                            },
                            {
                                "type": "button",
                                "action_id": "other_action",
                                "text": {"type": "plain_text", "text": "Other Action"},
                            },
                        ],
                    },
                ],
            }
        }

        data = self._create_update(AutofixStoppingPoint.SOLUTION)
        install = self._get_installation()
        update_existing_message(
            request=self.slack_request,
            install=install,
            channel_id=self.channel_id,
            message_ts=self.thread_ts,
            data=data,
            has_complete_stage=False,
            slack_user_id=self.slack_user_id,
        )
        mock_update_message.assert_called_once()
        renderable: SlackRenderable = mock_update_message.call_args.kwargs["renderable"]
        # Original section block + footer section (actions block removed entirely)
        assert len(renderable["blocks"]) == 2
        assert all(block.type != "actions" for block in renderable["blocks"])

    @patch("sentry.integrations.slack.integration.SlackIntegration.update_message")
    def test_update_existing_message_without_slack_user_id(
        self, mock_update_message: MagicMock
    ) -> None:
        self.slack_request.data = {
            "message": {"ts": self.thread_ts, "text": "Issue notification", "blocks": []}
        }

        data = self._create_update(AutofixStoppingPoint.ROOT_CAUSE)
        install = self._get_installation()
        update_existing_message(
            request=self.slack_request,
            install=install,
            channel_id=self.channel_id,
            message_ts=self.thread_ts,
            data=data,
            has_complete_stage=False,
            slack_user_id=None,
        )

        mock_update_message.assert_called_once()

    @override_options({"notifications.tracking.sources": [NotificationSource.SEER_AUTOFIX_UPDATE]})
    @patch("sentry.seer.entrypoints.slack.messaging.record_sent")
    @patch("sentry.integrations.slack.integration.SlackIntegration.update_message")
    def test_update_existing_message_records_sent(
        self, mock_update_message: MagicMock, mock_record_sent: MagicMock
    ) -> None:
        self.slack_request.data = {
            "message": {"ts": self.thread_ts, "text": "Issue notification", "blocks": []}
        }

        data = self._create_update(AutofixStoppingPoint.SOLUTION)
        install = self._get_installation()
        update_existing_message(
            request=self.slack_request,
            install=install,
            channel_id=self.channel_id,
            message_ts=self.thread_ts,
            data=data,
            has_complete_stage=False,
            slack_user_id=None,
        )

        renderable: SlackRenderable = mock_update_message.call_args.kwargs["renderable"]
        footer = renderable["blocks"][-1]
        assert isinstance(footer, SectionBlock)
        assert isinstance(footer.accessory, LinkButtonElement)
        assert f"notification_uuid={data.notification_uuid}" in (footer.accessory.url or "")
        mock_record_sent.assert_called_once_with(
            NotificationTrackingContext(
                source=NotificationSource.SEER_AUTOFIX_UPDATE,
                provider=NotificationProviderKey.SLACK,
                category=NotificationCategory.SEER,
                notification_uuid=data.notification_uuid,
                organization_id=self.organization.id,
            ),
            links={NotificationLink.ISSUE},
        )

    @patch("sentry.seer.entrypoints.slack.messaging.record_sent")
    @patch(
        "sentry.integrations.slack.integration.SlackIntegration.update_message",
        side_effect=IntegrationError("update failed"),
    )
    def test_update_existing_message_failure_does_not_record_sent(
        self, mock_update_message: MagicMock, mock_record_sent: MagicMock
    ) -> None:
        self.slack_request.data = {
            "message": {"ts": self.thread_ts, "text": "Issue notification", "blocks": []}
        }

        install = self._get_installation()
        update_existing_message(
            request=self.slack_request,
            install=install,
            channel_id=self.channel_id,
            message_ts=self.thread_ts,
            data=self._create_update(AutofixStoppingPoint.SOLUTION),
            has_complete_stage=False,
            slack_user_id=None,
        )

        mock_update_message.assert_called_once()
        mock_record_sent.assert_not_called()

    def _assert_stopping_point_from_action(
        self, value: str | None, expected: AutofixStoppingPoint
    ) -> None:
        action = BlockKitMessageAction(
            name=SlackAction.SEER_AUTOFIX_START.value,
            label="Fix with Seer",
            action_id=SlackAction.SEER_AUTOFIX_START.value,
            value=value,
        )
        result = SlackAutofixEntrypoint.get_autofix_stopping_point_from_action(
            action=action, group_id=self.group.id
        )
        assert result == expected

    def test_get_autofix_stopping_point_from_action(self) -> None:
        # Empty, None, and invalid values default to ROOT_CAUSE
        self._assert_stopping_point_from_action("", AutofixStoppingPoint.ROOT_CAUSE)
        self._assert_stopping_point_from_action(None, AutofixStoppingPoint.ROOT_CAUSE)
        self._assert_stopping_point_from_action("invalid", AutofixStoppingPoint.ROOT_CAUSE)
        # Valid values return correct stopping point
        self._assert_stopping_point_from_action(
            AutofixStoppingPoint.SOLUTION.value, AutofixStoppingPoint.SOLUTION
        )

    def test_get_group_link_includes_seer_drawer(self) -> None:
        link = SlackAutofixEntrypoint.get_group_link(self.group)
        assert "seerDrawer=true" in link

    @patch("sentry.integrations.slack.integration.SlackIntegration.update_message")
    def test_update_existing_message_handles_invalid_payload(
        self, mock_update_message: MagicMock
    ) -> None:
        self.slack_request.data = {"message": None}

        data = self._create_update(AutofixStoppingPoint.ROOT_CAUSE)
        install = self._get_installation()
        update_existing_message(
            request=self.slack_request,
            install=install,
            channel_id=self.channel_id,
            message_ts=self.thread_ts,
            data=data,
            has_complete_stage=False,
            slack_user_id=self.slack_user_id,
        )

        mock_update_message.assert_not_called()


def _agent_state(
    summary: str | None,
    pending_user_input: PendingUserInput | None = None,
    prompt_metadata: dict[str, str] | None = None,
) -> SeerRunState:
    """A finished run with one turn, which ends with `summary` if given."""
    blocks = [
        MemoryBlock(
            id="b1",
            message=Message(role="user", content="hi", metadata=prompt_metadata),
            timestamp="2024-01-01T00:00:00Z",
        )
    ]
    if summary:
        blocks.append(
            MemoryBlock(
                id="b2",
                message=Message(role="assistant", content=summary),
                timestamp="2024-01-01T00:00:01Z",
            )
        )
    return SeerRunState(
        run_id=12345,
        blocks=blocks,
        status="completed",
        updated_at="2024-01-01T00:00:00Z",
        pending_user_input=pending_user_input,
    )


def _prompt_block(block_id: str, message_ts: str) -> MemoryBlock:
    return MemoryBlock(
        id=block_id,
        message=Message(role="user", content="hi", metadata={"slack_message_ts": message_ts}),
        timestamp="2024-01-01T00:00:00Z",
    )


def _answer_block(block_id: str) -> MemoryBlock:
    return MemoryBlock(
        id=block_id,
        message=Message(role="assistant", content=f"Answer {block_id}"),
        timestamp="2024-01-01T00:00:01Z",
    )


def _completed_state(*blocks: MemoryBlock) -> SeerRunState:
    return SeerRunState(
        run_id=12345, blocks=list(blocks), status="completed", updated_at="2024-01-01T00:00:00Z"
    )


class SlackAgentEntrypointTest(TestCase):
    def setUp(self) -> None:
        self.slack_user_id = "UXXXXXXXXX2"
        self.channel_id = "CXXXXXXXXX2"
        self.thread_ts = "1712345678.222222"
        self.integration = self.create_integration(
            organization=self.organization,
            external_id="TXXXXXXXXX2",
            provider="slack",
            metadata={"access_token": "xoxb-test-token"},
        )

    def _get_entrypoint(
        self, thread_ts: str | None = None, prompt_ts: str | None = None
    ) -> SlackAgentEntrypoint:
        return SlackAgentEntrypoint(
            integration_id=self.integration.id,
            organization_id=self.organization.id,
            channel_id=self.channel_id,
            thread_ts=thread_ts if thread_ts is not None else self.thread_ts,
            slack_user_id=self.slack_user_id,
            prompt_ts=prompt_ts,
        )

    def test_init_success(self) -> None:
        ep = self._get_entrypoint()
        assert ep.channel_id == self.channel_id
        assert ep.thread_ts == self.thread_ts
        assert ep.organization_id == self.organization.id
        assert ep.slack_user_id == self.slack_user_id
        assert ep.install.model.id == self.integration.id
        assert ep.thread == SlackThreadDetails(thread_ts=self.thread_ts, channel_id=self.channel_id)

    def test_init_raises_if_integration_not_found(self) -> None:
        with pytest.raises(EntrypointSetupError):
            SlackAgentEntrypoint(
                integration_id=99999,
                organization_id=self.organization.id,
                channel_id=self.channel_id,
                thread_ts=self.thread_ts,
                slack_user_id=self.slack_user_id,
            )

    @patch(
        "sentry.integrations.services.integration.service.integration_service.get_organization_integrations",
        return_value=[],
    )
    def test_init_raises_if_no_org_integration(self, mock_get_ois: MagicMock) -> None:
        with pytest.raises(EntrypointSetupError):
            SlackAgentEntrypoint(
                integration_id=self.integration.id,
                organization_id=self.organization.id,
                channel_id=self.channel_id,
                thread_ts=self.thread_ts,
                slack_user_id=self.slack_user_id,
            )

    def test_has_access(self) -> None:
        assert SlackAgentEntrypoint.has_access(self.organization)

    @patch("sentry.integrations.slack.integration.SlackIntegration.send_threaded_ephemeral_message")
    def test_on_trigger_agent_error(self, mock_send_ephemeral: MagicMock) -> None:
        ep = self._get_entrypoint()
        ep.on_trigger_agent_error(error="Test error")

        mock_send_ephemeral.assert_called_once_with(
            channel_id=self.channel_id,
            thread_ts=self.thread_ts,
            renderable=ANY,
            slack_user_id=self.slack_user_id,
        )

    def test_on_trigger_agent_success_is_noop(self) -> None:
        ep = self._get_entrypoint()
        ep.on_trigger_agent_success(run_id=12345)

    def test_create_agent_cache_payload(self) -> None:
        ep = self._get_entrypoint()
        payload = ep.create_agent_cache_payload()
        SlackAgentCachePayload(**payload)  # validates TypedDict structure
        assert payload["organization_id"] == self.organization.id
        assert payload["integration_id"] == self.integration.id
        assert payload["thread"]["thread_ts"] == self.thread_ts
        assert payload["thread"]["channel_id"] == self.channel_id
        assert payload["slack_user_id"] == self.slack_user_id

    @patch("sentry.integrations.slack.integration.SlackIntegration.add_reaction")
    def test_add_working_reaction(self, mock_add_reaction: MagicMock) -> None:
        self._get_entrypoint(prompt_ts="1712345678.333333").add_working_reaction()
        mock_add_reaction.assert_called_once_with(
            channel_id=self.channel_id, message_ts="1712345678.333333", name="eyes"
        )

    @patch("sentry.integrations.slack.integration.SlackIntegration.add_reaction")
    def test_add_working_reaction_without_prompt_ts(self, mock_add_reaction: MagicMock) -> None:
        self._get_entrypoint().add_working_reaction()
        mock_add_reaction.assert_not_called()

    @patch("sentry.integrations.slack.integration.SlackIntegration.send_threaded_ephemeral_message")
    @patch("sentry.integrations.slack.integration.SlackIntegration.remove_reaction")
    def test_on_trigger_agent_error_removes_working_reaction(
        self, mock_remove_reaction: MagicMock, mock_send_ephemeral: MagicMock
    ) -> None:
        self._get_entrypoint(prompt_ts="1712345678.333333").on_trigger_agent_error(error="Oops")
        mock_remove_reaction.assert_called_once_with(
            channel_id=self.channel_id, message_ts="1712345678.333333", name="eyes"
        )
        mock_send_ephemeral.assert_called_once()

    @patch("sentry.seer.entrypoints.slack.entrypoint.send_thread_update", return_value="1.1")
    @patch("sentry.integrations.slack.integration.SlackIntegration.remove_reaction")
    def test_on_agent_update_removes_working_reaction_with_the_reply(
        self, mock_remove_reaction: MagicMock, mock_send: MagicMock
    ) -> None:
        cache_payload = self._get_entrypoint().create_agent_cache_payload()
        state = _agent_state("Test summary", prompt_metadata={"slack_message_ts": "1.0"})

        SlackAgentEntrypoint.on_agent_update(cache_payload=cache_payload, run_id=12345, state=state)
        # A later refresh of the same answer posts nothing, so it leaves reactions alone.
        SlackAgentEntrypoint.on_agent_update(cache_payload=cache_payload, run_id=12345, state=state)

        mock_send.assert_called_once()
        mock_remove_reaction.assert_called_once_with(
            channel_id=self.channel_id, message_ts="1.0", name="eyes"
        )

    @patch("sentry.seer.entrypoints.slack.entrypoint.send_thread_update", return_value="1.1")
    @patch("sentry.integrations.slack.integration.SlackIntegration.remove_reaction")
    def test_on_agent_update_keeps_working_reaction_while_processing(
        self, mock_remove_reaction: MagicMock, mock_send: MagicMock
    ) -> None:
        cache_payload = self._get_entrypoint().create_agent_cache_payload()
        state = _agent_state(None, prompt_metadata={"slack_message_ts": "1.0"}).copy(
            update={"status": "processing"}
        )

        SlackAgentEntrypoint.on_agent_update(cache_payload=cache_payload, run_id=12345, state=state)

        mock_send.assert_not_called()
        mock_remove_reaction.assert_not_called()

    @patch("sentry.seer.entrypoints.slack.entrypoint.send_thread_update", return_value="1.1")
    @patch("sentry.integrations.slack.integration.SlackIntegration.remove_reaction")
    def test_on_agent_update_skips_working_reaction_for_turns_without_metadata(
        self, mock_remove_reaction: MagicMock, mock_send: MagicMock
    ) -> None:
        cache_payload = self._get_entrypoint().create_agent_cache_payload()

        SlackAgentEntrypoint.on_agent_update(
            cache_payload=cache_payload, run_id=12345, state=_agent_state("Test summary")
        )

        mock_send.assert_called_once()
        mock_remove_reaction.assert_not_called()

    @patch("sentry.seer.entrypoints.slack.entrypoint.send_thread_update", return_value="1.1")
    @patch("sentry.integrations.slack.integration.SlackIntegration.remove_reaction")
    def test_on_agent_update_overlapping_prompts_each_lose_their_own_reaction(
        self, mock_remove_reaction: MagicMock, mock_send: MagicMock
    ) -> None:
        cache_payload = self._get_entrypoint().create_agent_cache_payload()
        user, answer, state = _prompt_block, _answer_block, _completed_state

        # The first prompt is answered while the second still waits for its own answer.
        SlackAgentEntrypoint.on_agent_update(
            cache_payload=cache_payload,
            run_id=12345,
            state=state(user("u1", "1.0"), answer("a1"), user("u2", "2.0")),
        )
        assert [c.kwargs["message_ts"] for c in mock_remove_reaction.call_args_list] == ["1.0"]

        SlackAgentEntrypoint.on_agent_update(
            cache_payload=cache_payload,
            run_id=12345,
            state=state(user("u1", "1.0"), answer("a1"), user("u2", "2.0"), answer("a2")),
        )
        assert [c.kwargs["message_ts"] for c in mock_remove_reaction.call_args_list] == [
            "1.0",
            "2.0",
        ]
        assert mock_send.call_count == 2

    @patch("sentry.seer.entrypoints.slack.entrypoint.send_thread_update", return_value="1.1")
    @patch("sentry.integrations.slack.integration.SlackIntegration.remove_reaction")
    def test_on_agent_update_clears_a_skipped_prompt_with_the_next_answer(
        self, mock_remove_reaction: MagicMock, mock_send: MagicMock
    ) -> None:
        cache_payload = self._get_entrypoint().create_agent_cache_payload()

        # Seer answered only the second of two quick prompts.
        SlackAgentEntrypoint.on_agent_update(
            cache_payload=cache_payload,
            run_id=12345,
            state=_completed_state(
                _prompt_block("u1", "1.0"), _prompt_block("u2", "2.0"), _answer_block("a2")
            ),
        )

        mock_send.assert_called_once()
        assert [c.kwargs["message_ts"] for c in mock_remove_reaction.call_args_list] == [
            "1.0",
            "2.0",
        ]

    @override_options({"notifications.tracking.sources": [NotificationSource.SEER_AGENT_RESPONSE]})
    @patch("sentry.seer.entrypoints.slack.messaging.record_sent")
    @patch("sentry.integrations.slack.integration.SlackIntegration.update_message")
    def test_edit_thread_message_records_sent(
        self, mock_update_message: MagicMock, mock_record_sent: MagicMock
    ) -> None:
        data = SeerAgentResponse(
            run_id=MOCK_RUN_ID, organization_id=self.organization.id, summary="Done."
        )

        edit_thread_message(
            install=self._get_entrypoint().install,
            channel_id=self.channel_id,
            message_ts="1.1",
            data=data,
        )

        mock_update_message.assert_called_once()
        mock_record_sent.assert_called_once_with(
            NotificationTrackingContext(
                source=NotificationSource.SEER_AGENT_RESPONSE,
                provider=NotificationProviderKey.SLACK,
                category=NotificationCategory.SEER,
                notification_uuid=data.notification_uuid,
                organization_id=self.organization.id,
            ),
            links=set(),
        )

    @patch("sentry.seer.entrypoints.slack.messaging.record_sent")
    @patch(
        "sentry.integrations.slack.integration.SlackIntegration.update_message",
        side_effect=IntegrationResourceNotFoundError,
    )
    def test_edit_thread_message_to_deleted_message_does_not_record_sent(
        self, _mock_update_message: MagicMock, mock_record_sent: MagicMock
    ) -> None:
        edit_thread_message(
            install=self._get_entrypoint().install,
            channel_id=self.channel_id,
            message_ts="1.1",
            data=SeerAgentResponse(
                run_id=MOCK_RUN_ID, organization_id=self.organization.id, summary="Done."
            ),
        )

        mock_record_sent.assert_not_called()

    @patch(
        "sentry.integrations.slack.integration.SlackIntegration.send_threaded_ephemeral_message",
        return_value={"ok": True, "message_ts": "1234567890.000100"},
    )
    def test_send_ephemeral_write_approval_caches_input_id(
        self, mock_send_ephemeral: MagicMock
    ) -> None:
        ep = self._get_entrypoint()
        data = SeerAgentWriteApproval(
            run_id=12345,
            organization_id=self.organization.id,
            input_id="approval-1",
            scopes=["org:write"],
        )

        send_thread_update(
            install=ep.install,
            thread=ep.thread,
            data=data,
            ephemeral_user_id=self.slack_user_id,
        )

        mock_send_ephemeral.assert_called_once_with(
            channel_id=self.channel_id,
            thread_ts=self.thread_ts,
            renderable=ANY,
            slack_user_id=self.slack_user_id,
        )
        assert SlackSeerAgentMessageCache.get(
            integration_id=self.integration.id,
            channel_id=self.channel_id,
            message_ts="1234567890.000100",
        ) == {
            "thread_ts": self.thread_ts,
            "run_id": 12345,
            "input_id": "approval-1",
        }

    @patch("sentry.seer.entrypoints.slack.entrypoint.send_thread_update", return_value="1.1")
    @patch(
        "sentry.integrations.slack.integration.SlackIntegration.has_history_scope",
        return_value=True,
    )
    def test_on_agent_update(self, mock_has_history_scope: MagicMock, mock_send: MagicMock) -> None:
        ep = self._get_entrypoint()
        cache_payload = ep.create_agent_cache_payload()
        run_id = 12345

        SlackAgentEntrypoint.on_agent_update(
            cache_payload=cache_payload,
            run_id=run_id,
            state=_agent_state("Test summary"),
        )

        mock_send.assert_called_once_with(
            install=ANY,
            thread=cache_payload["thread"],
            data=ANY,
        )
        call_data = mock_send.call_args.kwargs["data"]
        assert call_data.run_id == run_id
        assert call_data.organization_id == self.organization.id
        assert call_data.summary == "Test summary"

    @patch("sentry.seer.entrypoints.slack.entrypoint.send_thread_update", return_value="1.1")
    def test_on_agent_update_with_no_summary(self, mock_send: MagicMock) -> None:
        ep = self._get_entrypoint()
        cache_payload = ep.create_agent_cache_payload()

        SlackAgentEntrypoint.on_agent_update(
            cache_payload=cache_payload,
            run_id=12345,
            state=_agent_state(None),
        )

        mock_send.assert_called_once()
        call_data = mock_send.call_args.kwargs["data"]
        assert isinstance(call_data, SeerAgentError)
        assert call_data.error_message == "Seer was unable to generate a response."

    @patch("sentry.seer.entrypoints.slack.entrypoint.send_thread_update", return_value="1.1")
    def test_on_agent_update_does_not_reuse_the_previous_turns_answer(
        self, mock_send: MagicMock
    ) -> None:
        cache_payload = self._get_entrypoint().create_agent_cache_payload()
        state = _agent_state("First answer")
        SlackAgentEntrypoint.on_agent_update(cache_payload=cache_payload, run_id=12345, state=state)
        mock_send.reset_mock()
        state.blocks.append(
            MemoryBlock(
                id="b3",
                message=Message(role="user", content="follow-up"),
                timestamp="2024-01-01T00:00:02Z",
            )
        )

        SlackAgentEntrypoint.on_agent_update(cache_payload=cache_payload, run_id=12345, state=state)

        mock_send.assert_not_called()

    @patch("sentry.seer.entrypoints.slack.entrypoint.send_thread_update", return_value="1.1")
    @patch(
        "sentry.seer.entrypoints.slack.entrypoint._send_agent_write_approval", return_value="9.9"
    )
    def test_on_agent_update_with_write_approval(
        self, mock_send_write_approval: MagicMock, mock_send: MagicMock
    ) -> None:
        ep = self._get_entrypoint()
        cache_payload = ep.create_agent_cache_payload()

        SlackAgentEntrypoint.on_agent_update(
            cache_payload=cache_payload,
            run_id=12345,
            state=_agent_state(
                None,
                pending_user_input=PendingUserInput(
                    id="approval-1",
                    input_type="agent_write_approval",
                    data={"required_scopes": ["org:write"], "session_id": "12345"},
                ),
            ),
        )

        mock_send_write_approval.assert_called_once()
        call_data = mock_send_write_approval.call_args.kwargs["data"]
        assert isinstance(call_data, SeerAgentWriteApproval)
        assert call_data.input_id == "approval-1"
        assert call_data.scopes == ["org:write"]
        assert mock_send_write_approval.call_args.kwargs["slack_user_id"] == self.slack_user_id
        response_data = mock_send.call_args.kwargs["data"]
        assert isinstance(response_data, SeerAgentResponse)
        assert response_data.summary == (
            f"<@{self.slack_user_id}> I need your approval to make changes in Sentry. "
            "I sent you a message."
        )

    @patch("sentry.seer.entrypoints.slack.entrypoint.send_thread_update", return_value="1.1")
    @patch(
        "sentry.seer.entrypoints.slack.entrypoint._send_agent_write_approval",
        return_value="2.2",
    )
    def test_on_agent_update_sends_write_approval_to_the_turns_sender(
        self, mock_send_write_approval: MagicMock, mock_send: MagicMock
    ) -> None:
        # The cache holds the thread's latest sender; this turn came from someone else.
        cache_payload = self._get_entrypoint().create_agent_cache_payload()

        SlackAgentEntrypoint.on_agent_update(
            cache_payload=cache_payload,
            run_id=12345,
            state=_agent_state(
                None,
                pending_user_input=PendingUserInput(
                    id="approval-1",
                    input_type="agent_write_approval",
                    data={"required_scopes": ["org:write"], "session_id": "12345"},
                ),
                prompt_metadata={"slack_message_ts": "1.0", "slack_user_id": "UASKER"},
            ),
        )

        assert mock_send_write_approval.call_args.kwargs["slack_user_id"] == "UASKER"
        assert mock_send.call_args.kwargs["data"].summary.startswith("<@UASKER>")

    @patch("sentry.integrations.slack.integration.SlackIntegration.send_threaded_ephemeral_message")
    @patch("sentry.integrations.slack.integration.SlackIntegration.send_threaded_message")
    def test_on_agent_update_supports_cached_payload_without_slack_user(
        self, mock_send_message: MagicMock, mock_send_ephemeral: MagicMock
    ) -> None:
        ep = self._get_entrypoint()
        cache_payload = ep.create_agent_cache_payload()
        cache_payload.pop("slack_user_id")

        SlackAgentEntrypoint.on_agent_update(
            cache_payload=cache_payload,
            run_id=12345,
            state=_agent_state(
                None,
                pending_user_input=PendingUserInput(
                    id="approval-1",
                    input_type="agent_write_approval",
                    data={"required_scopes": ["org:write"], "session_id": "12345"},
                ),
            ),
        )

        mock_send_message.assert_not_called()
        mock_send_ephemeral.assert_not_called()

    @patch("sentry.seer.entrypoints.slack.entrypoint.send_thread_update", return_value="1.1")
    def test_on_agent_update_rejects_invalid_write_approval(self, mock_send: MagicMock) -> None:
        ep = self._get_entrypoint()
        cache_payload = ep.create_agent_cache_payload()

        SlackAgentEntrypoint.on_agent_update(
            cache_payload=cache_payload,
            run_id=12345,
            state=_agent_state(
                "Prior summary",
                pending_user_input=PendingUserInput(
                    id="approval-1",
                    input_type="agent_write_approval",
                    data={"required_scopes": ["org:write"]},
                ),
            ),
        )

        call_data = mock_send.call_args.kwargs["data"]
        assert isinstance(call_data, SeerAgentError)

    def test_on_agent_update_skips_when_integration_not_found(self) -> None:
        ep = self._get_entrypoint()
        cache_payload = ep.create_agent_cache_payload()

        with (
            patch("sentry.seer.entrypoints.slack.entrypoint.send_thread_update") as mock_send,
            patch(
                "sentry.integrations.services.integration.service.integration_service.get_integration",
                return_value=None,
            ),
        ):
            SlackAgentEntrypoint.on_agent_update(
                cache_payload=cache_payload,
                run_id=12345,
                state=_agent_state(None),
            )

        mock_send.assert_not_called()

    @patch("sentry.seer.entrypoints.slack.entrypoint.send_thread_update", return_value="1.1")
    @patch(
        "sentry.integrations.slack.integration.SlackIntegration.has_history_scope",
        return_value=False,
    )
    def test_on_agent_update_sets_missing_scope_url(
        self, mock_has_history_scope: MagicMock, mock_send: MagicMock
    ) -> None:
        """When history scope is missing, on_agent_update sets missing_scope_settings_url."""
        ep = self._get_entrypoint()
        cache_payload = ep.create_agent_cache_payload()

        SlackAgentEntrypoint.on_agent_update(
            cache_payload=cache_payload,
            run_id=12345,
            state=_agent_state("Test summary"),
        )

        call_data = mock_send.call_args.kwargs["data"]
        assert isinstance(call_data, SeerAgentResponse)
        assert call_data.missing_scope_settings_url is not None
        assert "/integrations/slack/" in call_data.missing_scope_settings_url

    @patch("sentry.seer.entrypoints.slack.entrypoint.send_thread_update", return_value="1.1")
    @patch(
        "sentry.integrations.slack.integration.SlackIntegration.has_history_scope",
        return_value=True,
    )
    def test_on_agent_update_no_missing_scope_url_when_has_scope(
        self, mock_has_history_scope: MagicMock, mock_send: MagicMock
    ) -> None:
        """When history scope is present, missing_scope_settings_url should be None."""
        ep = self._get_entrypoint()
        cache_payload = ep.create_agent_cache_payload()

        SlackAgentEntrypoint.on_agent_update(
            cache_payload=cache_payload,
            run_id=12345,
            state=_agent_state("Test summary"),
        )

        call_data = mock_send.call_args.kwargs["data"]
        assert isinstance(call_data, SeerAgentResponse)
        assert call_data.missing_scope_settings_url is None

    @patch("sentry.seer.entrypoints.slack.entrypoint.send_thread_update", return_value="1.1")
    @patch(
        "sentry.integrations.slack.integration.SlackIntegration.has_history_scope",
        return_value=False,
    )
    def test_on_agent_update_missing_scope_url_cached_per_thread(
        self, mock_has_history_scope: MagicMock, mock_send: MagicMock
    ) -> None:
        """Second call for the same thread should not set the URL (cached)."""
        ep = self._get_entrypoint()
        cache_payload = ep.create_agent_cache_payload()

        SlackAgentEntrypoint.on_agent_update(
            cache_payload=cache_payload,
            run_id=12345,
            state=_agent_state("First response"),
        )
        first_data = mock_send.call_args.kwargs["data"]
        assert first_data.missing_scope_settings_url is not None

        mock_send.reset_mock()

        SlackAgentEntrypoint.on_agent_update(
            cache_payload=cache_payload,
            run_id=12346,
            state=_agent_state("Second response"),
        )
        second_data = mock_send.call_args.kwargs["data"]
        assert second_data.missing_scope_settings_url is None

    @patch("sentry.seer.entrypoints.slack.entrypoint.send_thread_update", return_value="1.1")
    def test_on_agent_update_out_of_credits_replies_once(self, mock_send: MagicMock) -> None:
        cache_payload = self._get_entrypoint().create_agent_cache_payload()
        state = _agent_state(SEER_OUT_OF_CREDITS_TEXT)
        state.status = "error"
        state.failure_reason = "out_of_credits"

        SlackAgentEntrypoint.on_agent_update(cache_payload=cache_payload, run_id=12345, state=state)
        SlackAgentEntrypoint.on_agent_update(cache_payload=cache_payload, run_id=12345, state=state)

        mock_send.assert_called_once()
        data = mock_send.call_args.kwargs["data"]
        assert isinstance(data, SeerAgentOutOfCredits)
        assert data.denial_reason is None

    @patch("sentry.seer.entrypoints.slack.entrypoint.send_thread_update", return_value="1.1")
    def test_on_agent_update_out_of_credits_at_the_daily_limit(self, mock_send: MagicMock) -> None:
        cache_payload = self._get_entrypoint().create_agent_cache_payload()
        state = _agent_state(SEER_OUT_OF_CREDITS_TEXT)
        state.status = "error"
        state.failure_reason = "out_of_credits"
        state.credit_denial_reason = "daily_cap_exceeded"

        SlackAgentEntrypoint.on_agent_update(cache_payload=cache_payload, run_id=12345, state=state)

        data = mock_send.call_args.kwargs["data"]
        assert isinstance(data, SeerAgentOutOfCredits)
        assert data.denial_reason == "daily_cap_exceeded"

    @patch("sentry.seer.entrypoints.slack.entrypoint.send_thread_update", return_value="1.1")
    def test_on_agent_update_pr_out_of_credits_posts_notice_once(
        self, mock_send: MagicMock
    ) -> None:
        cache_payload = self._get_entrypoint().create_agent_cache_payload()
        state = _agent_state("I tried to open a PR.")
        pr = RepoPRState(
            repo_name="acme/web",
            pr_creation_status="error",
            pr_creation_error_code="out_of_credits",
        )
        state.repo_pr_states[pr.repo_name] = pr

        SlackAgentEntrypoint.on_agent_update(cache_payload=cache_payload, run_id=12345, state=state)
        SlackAgentEntrypoint.on_agent_update(cache_payload=cache_payload, run_id=12345, state=state)

        sent = [call.kwargs["data"] for call in mock_send.call_args_list]
        assert len(sent) == 2
        answer, notice = sent
        assert isinstance(answer, SeerAgentResponse)
        assert answer.summary == "I tried to open a PR."
        assert answer.repo_pr_states == [pr]
        assert isinstance(notice, SeerAgentOutOfCredits)

    @patch("sentry.seer.entrypoints.slack.entrypoint.send_thread_update", return_value="1.1")
    def test_on_agent_update_prs_out_of_credits_share_one_notice(
        self, mock_send: MagicMock
    ) -> None:
        cache_payload = self._get_entrypoint().create_agent_cache_payload()
        state = _agent_state("I tried to open two PRs.")
        for repo_name in ("acme/api", "acme/web"):
            state.repo_pr_states[repo_name] = RepoPRState(
                repo_name=repo_name,
                pr_creation_status="error",
                pr_creation_error_code="out_of_credits",
            )

        SlackAgentEntrypoint.on_agent_update(cache_payload=cache_payload, run_id=12345, state=state)
        SlackAgentEntrypoint.on_agent_update(cache_payload=cache_payload, run_id=12345, state=state)

        sent = [call.kwargs["data"] for call in mock_send.call_args_list]
        assert [type(data) for data in sent] == [SeerAgentResponse, SeerAgentOutOfCredits]

    @patch("sentry.seer.entrypoints.slack.entrypoint.send_thread_update", return_value="1.1")
    def test_on_agent_update_run_and_pr_out_of_credits_share_one_notice(
        self, mock_send: MagicMock
    ) -> None:
        cache_payload = self._get_entrypoint().create_agent_cache_payload()
        state = _agent_state(SEER_OUT_OF_CREDITS_TEXT)
        state.status = "error"
        state.failure_reason = "out_of_credits"
        state.repo_pr_states["acme/web"] = RepoPRState(
            repo_name="acme/web",
            pr_creation_status="error",
            pr_creation_error_code="out_of_credits",
        )

        SlackAgentEntrypoint.on_agent_update(cache_payload=cache_payload, run_id=12345, state=state)
        SlackAgentEntrypoint.on_agent_update(cache_payload=cache_payload, run_id=12345, state=state)

        mock_send.assert_called_once()
        assert isinstance(mock_send.call_args.kwargs["data"], SeerAgentOutOfCredits)

    @patch("sentry.seer.entrypoints.slack.entrypoint.send_thread_update", return_value="1.1")
    def test_on_agent_update_out_of_credits_notice_once_per_turn(
        self, mock_send: MagicMock
    ) -> None:
        cache_payload = self._get_entrypoint().create_agent_cache_payload()
        pr = RepoPRState(
            repo_name="acme/web",
            pr_creation_status="error",
            pr_creation_error_code="out_of_credits",
        )
        # The PR fails while the turn is still running, then the run stops for the same reason.
        state = _agent_state(None)
        state.status = "processing"
        state.repo_pr_states[pr.repo_name] = pr
        SlackAgentEntrypoint.on_agent_update(cache_payload=cache_payload, run_id=12345, state=state)

        state = _agent_state(SEER_OUT_OF_CREDITS_TEXT)
        state.status = "error"
        state.failure_reason = "out_of_credits"
        state.repo_pr_states[pr.repo_name] = pr
        SlackAgentEntrypoint.on_agent_update(cache_payload=cache_payload, run_id=12345, state=state)

        mock_send.assert_called_once()
        assert isinstance(mock_send.call_args.kwargs["data"], SeerAgentOutOfCredits)

        # The next turn runs out too. Its notice is new, but the old PR failure isn't.
        state.blocks += [
            MemoryBlock(
                id="b3",
                message=Message(role="user", content="try again"),
                timestamp="2024-01-01T00:00:02Z",
            ),
            MemoryBlock(
                id="b4",
                message=Message(role="assistant", content=SEER_OUT_OF_CREDITS_TEXT),
                timestamp="2024-01-01T00:00:03Z",
            ),
        ]
        SlackAgentEntrypoint.on_agent_update(cache_payload=cache_payload, run_id=12345, state=state)
        SlackAgentEntrypoint.on_agent_update(cache_payload=cache_payload, run_id=12345, state=state)

        assert mock_send.call_count == 2
        assert isinstance(mock_send.call_args.kwargs["data"], SeerAgentOutOfCredits)

    @patch("sentry.seer.entrypoints.slack.entrypoint.edit_thread_message")
    @patch("sentry.seer.entrypoints.slack.entrypoint.send_thread_update", return_value="1.1")
    def test_on_agent_update_pr_out_of_credits_notice_per_push_attempt(
        self, mock_send: MagicMock, mock_edit: MagicMock
    ) -> None:
        cache_payload = self._get_entrypoint().create_agent_cache_payload()
        state = _agent_state("I tried to open a PR.")
        state.repo_pr_states["acme/web"] = RepoPRState(
            repo_name="acme/web",
            pr_creation_status="error",
            pr_creation_error_code="out_of_credits",
            idempotency_key="push-1",
        )
        SlackAgentEntrypoint.on_agent_update(cache_payload=cache_payload, run_id=12345, state=state)

        sent = [type(call.kwargs["data"]) for call in mock_send.call_args_list]
        assert sent == [SeerAgentResponse, SeerAgentOutOfCredits]

        # The next turn doesn't retry the PR, so the failure still in the state isn't new.
        mock_send.reset_mock()
        state.blocks += [
            MemoryBlock(
                id="b3",
                message=Message(role="user", content="what changed?"),
                timestamp="2024-01-01T00:00:02Z",
            ),
            MemoryBlock(
                id="b4",
                message=Message(role="assistant", content="Here is what changed."),
                timestamp="2024-01-01T00:00:03Z",
            ),
        ]
        SlackAgentEntrypoint.on_agent_update(cache_payload=cache_payload, run_id=12345, state=state)

        sent = [type(call.kwargs["data"]) for call in mock_send.call_args_list]
        assert sent == [SeerAgentResponse]

        # The turn after retries the PR and runs out again; only the push's key is new.
        mock_send.reset_mock()
        state.blocks += [
            MemoryBlock(
                id="b5",
                message=Message(role="user", content="try the PR again"),
                timestamp="2024-01-01T00:00:04Z",
            ),
            MemoryBlock(
                id="b6",
                message=Message(role="assistant", content="I tried again."),
                timestamp="2024-01-01T00:00:05Z",
            ),
        ]
        state.repo_pr_states["acme/web"] = RepoPRState(
            repo_name="acme/web",
            pr_creation_status="error",
            pr_creation_error_code="out_of_credits",
            idempotency_key="push-2",
        )
        SlackAgentEntrypoint.on_agent_update(cache_payload=cache_payload, run_id=12345, state=state)
        SlackAgentEntrypoint.on_agent_update(cache_payload=cache_payload, run_id=12345, state=state)

        sent = [type(call.kwargs["data"]) for call in mock_send.call_args_list]
        assert sent == [SeerAgentResponse, SeerAgentOutOfCredits]

    @patch("sentry.seer.entrypoints.slack.entrypoint.send_thread_update", return_value="1.1")
    def test_on_agent_update_pr_error_without_credits_posts_no_notice(
        self, mock_send: MagicMock
    ) -> None:
        cache_payload = self._get_entrypoint().create_agent_cache_payload()
        state = _agent_state("I tried to open a PR.")
        pr = RepoPRState(repo_name="acme/web", pr_creation_status="error")
        state.repo_pr_states[pr.repo_name] = pr

        SlackAgentEntrypoint.on_agent_update(cache_payload=cache_payload, run_id=12345, state=state)

        mock_send.assert_called_once()
        assert isinstance(mock_send.call_args.kwargs["data"], SeerAgentResponse)

    @patch("sentry.seer.entrypoints.slack.entrypoint.send_thread_update", return_value="1.1")
    def test_on_agent_update_does_not_duplicate_answers(self, mock_send: MagicMock) -> None:
        cache_payload = self._get_entrypoint().create_agent_cache_payload()
        state = _agent_state("Test summary")

        SlackAgentEntrypoint.on_agent_update(cache_payload=cache_payload, run_id=12345, state=state)
        SlackAgentEntrypoint.on_agent_update(cache_payload=cache_payload, run_id=12345, state=state)

        mock_send.assert_called_once()
        assert isinstance(mock_send.call_args.kwargs["data"], SeerAgentResponse)
        assert mock_send.call_args.kwargs["data"].summary == "Test summary"

    @patch("sentry.seer.entrypoints.slack.entrypoint.send_thread_update", return_value="1.1")
    @patch(
        "sentry.seer.entrypoints.slack.entrypoint._send_agent_write_approval", return_value="9.9"
    )
    def test_on_agent_update_does_not_duplicate_approval_dm_or_notice(
        self, mock_send_write_approval: MagicMock, mock_send: MagicMock
    ) -> None:
        cache_payload = self._get_entrypoint().create_agent_cache_payload()
        state = _agent_state(
            None,
            pending_user_input=PendingUserInput(
                id="approval-1",
                input_type="agent_write_approval",
                data={"required_scopes": ["org:write"], "session_id": "12345"},
            ),
        )

        SlackAgentEntrypoint.on_agent_update(cache_payload=cache_payload, run_id=12345, state=state)
        SlackAgentEntrypoint.on_agent_update(cache_payload=cache_payload, run_id=12345, state=state)

        mock_send_write_approval.assert_called_once()
        mock_send.assert_called_once()
        assert isinstance(mock_send.call_args.kwargs["data"], SeerAgentResponse)
        assert mock_send.call_args.kwargs["data"].summary == (
            f"<@{self.slack_user_id}> I need your approval to make changes in Sentry. "
            "I sent you a message."
        )

    @patch(
        "sentry.integrations.slack.integration.SlackIntegration.has_history_scope",
        return_value=True,
    )
    @patch("slack_sdk.web.client.WebClient.chat_update")
    @patch("slack_sdk.web.client.WebClient.chat_postMessage")
    def test_messages_and_pr_footers_across_conversation_turns(
        self, post: Mock, update: Mock, _scope: Mock
    ) -> None:
        post.side_effect = [
            _slack_response({"ok": True, "ts": "1.1"}),
            _slack_response({"ok": True, "ts": "2.2"}),
            _slack_response({"ok": True, "ts": "3.3"}),
        ]
        update.return_value = _slack_response({"ok": True})
        slack = Mock()
        slack.attach_mock(post, "post")
        slack.attach_mock(update, "update")
        cache_payload = self._get_entrypoint().create_agent_cache_payload()
        state = _agent_state("I found a missing cache key.")
        state.blocks[0].message.content = "Investigate the cache error."

        def add_message(role: str, content: str) -> None:
            state.blocks.append(
                MemoryBlock(
                    id=f"b{len(state.blocks) + 1}",
                    message=Message(role=role, content=content),
                    timestamp="2024-01-01T00:00:00Z",
                )
            )

        def refresh() -> None:
            SlackAgentEntrypoint.on_agent_update(
                cache_payload=cache_payload, run_id=state.run_id, state=state
            )

        refresh()

        add_message("user", "Open a PR to fix it.")
        state.status = "processing"
        pr = RepoPRState(repo_name="acme/web", pr_creation_status="creating")
        state.repo_pr_states[pr.repo_name] = pr
        refresh()

        add_message("assistant", "I'm opening a PR with the fix.")
        state.status = "completed"
        refresh()

        pr.pr_number = 7
        pr.pr_url = "https://github.com/acme/web/pull/7"
        pr.pr_creation_status = "completed"
        pr.commit_sha = "abcdef1234567890"
        refresh()

        add_message("user", "Also handle empty cache keys.")
        state.status = "processing"
        pr.pr_creation_status = "creating"
        refresh()

        add_message("assistant", "I've added empty-key handling.")
        state.status = "completed"
        refresh()

        pr.pr_creation_status = "completed"
        pr.commit_sha = "1234567890abcdef"
        refresh()
        refresh()

        def blocks(summary: str, *footers: str) -> list[dict[str, Any]]:
            return [{"type": "markdown", "text": summary}] + [
                {"type": "context", "elements": [{"type": "mrkdwn", "text": footer}]}
                for footer in footers
            ]

        pr_link = "<https://github.com/acme/web/pull/7|acme/web#7>"
        for _, _, kwargs in slack.mock_calls:
            assert kwargs["channel"] == self.channel_id
            assert kwargs["text"] == "Seer Agent has finished"
        assert [
            (
                method,
                kwargs.get("ts", kwargs.get("thread_ts")),
                [block.to_dict() for block in kwargs["blocks"]],
            )
            for method, _, kwargs in slack.mock_calls
        ] == [
            ("post", self.thread_ts, blocks("I found a missing cache key.")),
            (
                "update",
                "1.1",
                blocks("I found a missing cache key.", "Creating a PR in `acme/web`..."),
            ),
            (
                "post",
                self.thread_ts,
                blocks("I'm opening a PR with the fix.", "Creating a PR in `acme/web`..."),
            ),
            ("update", "1.1", blocks("I found a missing cache key.")),
            (
                "update",
                "2.2",
                blocks(
                    "I'm opening a PR with the fix.",
                    f"Latest push complete for {pr_link} (`abcdef1`)",
                ),
            ),
            ("update", "2.2", blocks("I'm opening a PR with the fix.", f"Updating {pr_link}...")),
            (
                "post",
                self.thread_ts,
                blocks("I've added empty-key handling.", f"Updating {pr_link}..."),
            ),
            ("update", "2.2", blocks("I'm opening a PR with the fix.")),
            (
                "update",
                "3.3",
                blocks(
                    "I've added empty-key handling.",
                    f"Latest push complete for {pr_link} (`1234567`)",
                ),
            ),
        ]

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    @patch("slack_sdk.web.client.WebClient.chat_update")
    def test_on_agent_update_retries_failed_edits_and_skips_deleted_replies(
        self, update: Mock, mock_record: Mock
    ) -> None:
        state = _agent_state("First answer.")
        state.blocks += [
            MemoryBlock(
                id="b3",
                message=Message(role="user", content="Open a PR."),
                timestamp="2024-01-01T00:00:02Z",
            ),
            MemoryBlock(
                id="b4",
                message=Message(role="assistant", content="Second answer."),
                timestamp="2024-01-01T00:00:03Z",
            ),
        ]
        state.repo_pr_states["acme/web"] = RepoPRState(
            repo_name="acme/web", pr_creation_status="creating"
        )
        # Both answers were posted before the PR status changed, so both footers need an edit.
        for key, ts in (("b2", "1.1"), ("b4", "2.2")):
            SlackSeerAgentReplyCache.set(
                run_id=state.run_id,
                key=key,
                reply=SlackSeerAgentReply(message_ts=ts, pr_status_hash="stale"),
            )
        update.side_effect = [
            TypedSlackApiError("error", _slack_response({"ok": False, "error": "ratelimited"})),
            TypedSlackApiError(
                "error", _slack_response({"ok": False, "error": "message_not_found"})
            ),
            _slack_response({"ok": True}),
        ]
        cache_payload = self._get_entrypoint().create_agent_cache_payload()

        def refresh() -> None:
            SlackAgentEntrypoint.on_agent_update(
                cache_payload=cache_payload, run_id=state.run_id, state=state
            )

        # The rate-limited edit doesn't block the next one, and raises so the refresh task retries.
        with pytest.raises(IntegrationError):
            refresh()
        # The retry edits only the rate-limited answer; the deleted one is never edited again.
        refresh()
        refresh()

        assert [call.kwargs["ts"] for call in update.call_args_list] == ["1.1", "2.2", "1.1"]
        assert [
            type(call.args[1])
            for call in mock_record.mock_calls
            if call.args[0] == EventLifecycleOutcome.HALTED
        ] == [IntegrationConfigurationError, IntegrationResourceNotFoundError]


def _slack_response(data: dict[str, Any]) -> SlackResponse:
    return SlackResponse(
        client=None,
        http_verb="POST",
        api_url="https://slack.com/api/",
        req_args={},
        data=data,
        headers={},
        status_code=200,
    )


def _hypothesis(**overrides: Any) -> dict[str, Any]:
    return {
        "id": "h1",
        "order": 0,
        "generation": 1,
        "statement": "Database or cache degradation delayed the response",
        "rationale": "Server response time rose with the breach.",
        "effectiveStatus": "investigating",
        "agentVerdict": None,
        "verificationSteps": [
            {"id": "s1", "order": 0, "title": "Read the error logs", "status": "completed"},
            {"id": "s2", "order": 1, "title": "Compare cache behavior", "status": "running"},
        ],
        **overrides,
    }


def test_replace_investigation_buttons_preserves_content() -> None:
    start_button = {
        "type": "button",
        "action_id": encode_action_id(
            action=SlackAction.SEER_INVESTIGATION_START,
            organization_id=1,
            project_id=2,
            tracking=SlackActionTracking(notification_uuid="alert-uuid", source="metric-alert"),
        ),
        "text": {"type": "plain_text", "text": "Investigate with Seer"},
    }
    other_button = {**start_button, "action_id": "seer_investigation_start_other"}
    message: SlackRenderable = {
        "text": "Critical alert",
        "blocks": [],
        "attachments": [
            {
                "color": "E03E2F",
                "blocks": [
                    {"type": "section", "text": {"type": "mrkdwn", "text": "Alert details"}},
                    {"type": "actions", "elements": [other_button, start_button]},
                ],
            },
        ],
    }
    link_button = ButtonElement(
        text="Open investigation",
        url="https://example.sentry.io/seer/investigations/1/",
        value="link_clicked",
    )
    original_message = deepcopy(message)
    original_button = link_button.to_dict()
    expected = deepcopy(message)
    expected["attachments"][0]["blocks"][1]["elements"][1] = original_button

    result = replace_investigation_buttons(message=message, link_button=link_button)

    assert result == expected
    assert message == original_message
    assert link_button.to_dict() == original_button
    assert result is not None
    assert replace_investigation_buttons(message=result, link_button=link_button) is None


class SlackInvestigationEntrypointTest(TestCase):
    def setUp(self) -> None:
        self.slack_user_id = "UXXXXXXXXX3"
        self.channel_id = "CXXXXXXXXX3"
        self.message_ts = "1712345678.333333"
        self.status_ts = "1712345678.444444"
        self.integration = self.create_integration(
            organization=self.organization,
            external_id="TXXXXXXXXX3",
            provider="slack",
            metadata={"access_token": "xoxb-xxxxxxxxx-xxxxxxxxxx-xxxxxxxxxxxx"},
        )
        self.investigation = self.create_notebook(
            organization=self.organization,
            source={
                "type": "metric_open_period",
                "snapshot": {
                    "monitor": {
                        "name": "FCP on organization login pages",
                        "query": "transaction:/auth/login/[org]/",
                    },
                    "analysisWindow": {
                        "breachStart": "2024-08-27T09:00:00+00:00",
                        "end": "2024-08-27T11:00:00+00:00",
                    },
                },
            },
        )
        self.orchestration_run = self.create_investigation_orchestration_run(
            investigation=self.investigation,
            phase=InvestigationOrchestrationPhase.INVESTIGATING,
            status=InvestigationOrchestrationStatus.PROCESSING,
        )
        self.mock_update = self.enterContext(
            patch(
                "slack_sdk.web.client.WebClient.chat_update",
                return_value=_slack_response({"ok": True}),
            )
        )
        self.mock_post_message = self.enterContext(
            patch(
                "slack_sdk.web.client.WebClient.chat_postMessage",
                return_value=_slack_response({"ok": True, "ts": self.status_ts}),
            )
        )

    def _get_entrypoint(self) -> SlackInvestigationEntrypoint:
        slack_request = Mock()
        slack_request.integration = self.integration
        slack_request.data = {"message": {"ts": self.message_ts}}
        return SlackInvestigationEntrypoint(
            slack_request=slack_request,
            organization=self.organization,
            channel_id=self.channel_id,
            message_ts=self.message_ts,
            slack_user_id=self.slack_user_id,
        )

    def _set_cache(
        self, *, status_message_ts: str | None = "1712345678.444444", started_sent: bool = True
    ) -> SlackInvestigationCachePayload:
        cache_payload = SlackInvestigationCachePayload(
            organization_id=self.organization.id,
            integration_id=self.integration.id,
            channel_id=self.channel_id,
            thread_ts=self.message_ts,
            alert_message_ts=self.message_ts,
            slack_user_id=self.slack_user_id,
        )
        SeerOperatorInvestigationCache.set(
            entrypoint_key="slack",
            investigation_id=self.investigation.id,
            cache_payload=cache_payload,
        )
        _get_investigation_thread(
            investigation_id=self.investigation.id,
            integration_id=self.integration.id,
            channel_id=self.channel_id,
            thread_ts=self.message_ts,
        ).update(
            provider_data={
                "started_sent": started_sent,
                **({"status_message_ts": status_message_ts} if status_message_ts else {}),
            }
        )
        return cache_payload

    def _investigation_threads(self) -> QuerySet[NotificationThread]:
        return NotificationThread.objects.filter(
            object_type=NotificationThreadObjectType.INVESTIGATION,
            object_id=self.investigation.id,
        )

    def _get_state(self, channel_id: str | None = None) -> SlackInvestigationThreadState:
        return (
            self._investigation_threads().get(target_id=channel_id or self.channel_id).provider_data
        )

    def _get_cache(self) -> SlackInvestigationCachePayload | None:
        return SeerOperatorInvestigationCache[SlackInvestigationCachePayload].get(
            entrypoint_key="slack", investigation_id=self.investigation.id
        )

    def _update(
        self,
        hypotheses: list[dict[str, Any]],
        updated_at: datetime = datetime(2024, 8, 27, 11, 0, tzinfo=UTC),
    ) -> None:
        self.orchestration_run.projection = {"hypotheses": hypotheses}
        InvestigationOrchestrationRun.objects.filter(id=self.orchestration_run.id).update(
            projection=self.orchestration_run.projection, date_updated=updated_at
        )
        cache_payload = self._get_cache()
        assert cache_payload is not None
        SlackInvestigationEntrypoint.on_investigation_update(
            cache_payload=cache_payload, investigation=self.investigation
        )

    def _updated_blocks(self) -> list[Any]:
        blocks = self.mock_update.call_args.kwargs["blocks"]
        assert isinstance(blocks, list)
        return blocks

    def _quotes(self, blocks: list[Any]) -> list[list[dict[str, Any]]]:
        return [
            block.to_dict()["elements"][0]["elements"]
            for block in blocks
            if block.type == "rich_text"
        ]

    def _task_card(self, blocks: list[Any]) -> dict[str, Any]:
        (task_card,) = [block.to_dict() for block in blocks if block.type == "task_card"]
        return {
            "title": task_card["title"],
            "status": task_card["status"],
            "detail": task_card["details"]["elements"][0]["elements"][0]["text"],
        }

    def _set_status(self, status: InvestigationOrchestrationStatus) -> None:
        InvestigationOrchestrationRun.objects.filter(id=self.orchestration_run.id).update(
            status=status
        )

    def _set_summary(self, summary: str | None, description: str | None = None) -> None:
        Notebook.objects.filter(id=self.investigation.id).update(
            summary=summary, summary_description=description
        )

    def _conclusion_sections(self) -> list[str]:
        (call,) = [
            call
            for call in self.mock_post_message.call_args_list
            if call.kwargs["text"] == "Seer finished the investigation"
        ]
        assert call.kwargs["thread_ts"] == self.message_ts
        *sections, _divider, actions = call.kwargs["blocks"]
        assert actions.elements[0].url.startswith(self.investigation.get_absolute_url())
        return [section.text.text for section in sections]

    def test_trigger_success_leaves_status_message_to_updates(self) -> None:
        assert (
            investigation_entrypoint_registry.get(SeerEntrypointKey.SLACK)
            is SlackInvestigationEntrypoint
        )
        entrypoint = self._get_entrypoint()

        entrypoint.on_trigger_investigation_success(investigation=self.investigation)
        entrypoint.on_trigger_investigation_success(investigation=self.investigation)

        (started_call,) = self.mock_post_message.call_args_list
        assert started_call.kwargs["text"] != "Investigating FCP on organization login pages"
        assert self._get_state() == {"started_sent": True}

    def test_trigger_does_not_announce_terminal_run(self) -> None:
        for status in (
            InvestigationOrchestrationStatus.COMPLETED,
            InvestigationOrchestrationStatus.FAILED,
            InvestigationOrchestrationStatus.CANCELLED,
        ):
            self._set_status(status)

            self._get_entrypoint().on_trigger_investigation_success(
                investigation=self.investigation
            )

            self.mock_post_message.assert_not_called()

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_trigger_lock_contention_defers_announcement(self, mock_record: Mock) -> None:
        self._set_cache(status_message_ts=None, started_sent=False)

        with _get_investigation_lock(self.investigation.id).acquire():
            self._get_entrypoint().on_trigger_investigation_success(
                investigation=self.investigation
            )

        self.mock_post_message.assert_not_called()
        assert not self._get_state().get("started_sent")
        assert_halt_metric(mock_record, UnableToAcquireLock())

        self._update([])
        self._update([])

        started_call, status_call = self.mock_post_message.call_args_list
        assert started_call.kwargs["text"] == (
            f"<@{self.slack_user_id}> started a Seer investigation for this alert."
        )
        assert status_call.kwargs["text"] == "Investigating FCP on organization login pages"
        assert self._get_state()["started_sent"] is True

    def test_started_delivery_preserves_thread_state(self) -> None:
        self._set_cache(started_sent=False)

        self._get_entrypoint().on_trigger_investigation_success(investigation=self.investigation)

        assert self._get_state() == {"status_message_ts": self.status_ts, "started_sent": True}

    def test_started_delivery_failure_can_be_retried(self) -> None:
        self.mock_post_message.side_effect = TypedSlackApiError(
            "error", _slack_response({"ok": False, "error": "invalid_blocks"})
        )
        entrypoint = self._get_entrypoint()

        entrypoint.on_trigger_investigation_success(investigation=self.investigation)

        assert not self._get_state().get("started_sent")
        self.mock_post_message.side_effect = None
        entrypoint.on_trigger_investigation_success(investigation=self.investigation)

        assert self.mock_post_message.call_count == 2
        assert self._get_state()["started_sent"] is True

    def test_started_delivery_without_timestamp_remains_unsent(self) -> None:
        self.mock_post_message.return_value = _slack_response({"ok": True})

        self._get_entrypoint().on_trigger_investigation_success(investigation=self.investigation)

        assert not self._get_state().get("started_sent")

    def test_updates_skip_disabled_organization_integration(self) -> None:
        self._set_cache()
        self._complete_with_conclusion()
        with assume_test_silo_mode(SiloMode.CONTROL):
            OrganizationIntegration.objects.filter(
                organization_id=self.organization.id, integration_id=self.integration.id
            ).update(status=ObjectStatus.DISABLED)

        self._update([_hypothesis()])

        self.mock_update.assert_not_called()
        self.mock_post_message.assert_not_called()
        assert not self._get_state().get("final_sent")

    def test_update_with_hypotheses_updates_status_message(self) -> None:
        self._set_cache()

        self._update([_hypothesis()])

        self.mock_post_message.assert_not_called()
        update_kwargs = self.mock_update.call_args.kwargs
        assert update_kwargs["channel"] == self.channel_id
        assert update_kwargs["ts"] == self.status_ts
        assert update_kwargs["text"] == "Investigating FCP on organization login pages"
        blocks = update_kwargs["blocks"]
        (quote,) = self._quotes(blocks)
        assert [part["text"] for part in quote] == [
            "1. Database or cache degradation delayed the response",
            "\n● Verifying",
            "\nCompare cache behavior",
        ]
        assert self._task_card(blocks) == {
            "title": "Verifying hypotheses",
            "status": "in_progress",
            "detail": "Checking the remaining explanations against related telemetry.",
        }
        state = self._get_state()
        assert state["status_message_ts"] == self.status_ts
        assert state["last_sent_state"] is not None

    @override_options(
        {"notifications.tracking.sources": [NotificationSource.SEER_INVESTIGATION_STATUS]}
    )
    @patch("sentry.seer.entrypoints.slack.investigation.record_sent")
    def test_status_message_links_are_tracked(self, mock_record_sent: Mock) -> None:
        self._set_cache(status_message_ts=None)
        self._update([])
        self._update([_hypothesis()])

        (status_call,) = self.mock_post_message.call_args_list
        referrer = (
            f"{self.investigation.get_absolute_url()}?referrer=seer-investigation-status-slack"
        )
        assert status_call.kwargs["blocks"][-1].elements[0].url.startswith(referrer)
        assert self._updated_blocks()[-1].elements[0].url.startswith(referrer)
        sent_call, updated_call = mock_record_sent.call_args_list
        assert sent_call.args[0].source == NotificationSource.SEER_INVESTIGATION_STATUS
        assert (
            sent_call.kwargs["links"]
            == updated_call.kwargs["links"]
            == {NotificationLink.INVESTIGATION}
        )

    def test_identical_update_makes_no_slack_call(self) -> None:
        self._set_cache()
        self._update([_hypothesis()])
        self.mock_update.reset_mock()

        self._update([_hypothesis()])

        self.mock_update.assert_not_called()
        self.mock_post_message.assert_not_called()

    def test_task_card_forms_hypotheses_before_checks_are_planned(self) -> None:
        self._set_cache()

        self._update([_hypothesis(verificationSteps=[])])

        assert self._task_card(self._updated_blocks()) == {
            "title": "Forming hypotheses",
            "status": "in_progress",
            "detail": "Checking the available telemetry for plausible explanations of the alert.",
        }

    def test_task_card_follows_run_phase(self) -> None:
        cases = {
            InvestigationOrchestrationPhase.BROAD_SCAN: {
                "title": "Gathering context",
                "status": "in_progress",
                "detail": "Comparing the alert with related telemetry.",
            },
            InvestigationOrchestrationPhase.JUDGING: {
                "title": "Reviewing findings",
                "status": "in_progress",
                "detail": "Reviewing the evidence behind each verdict and identifying what remains uncertain.",
            },
            InvestigationOrchestrationPhase.REPORTING: {
                "title": "Preparing conclusion",
                "status": "in_progress",
                "detail": "Bringing the evidence, remaining uncertainty, and suggested next steps into a conclusion.",
            },
            InvestigationOrchestrationPhase.COMPLETED: {
                "title": "Investigation complete",
                "status": "complete",
                "detail": "Seer finished checking every hypothesis.",
            },
        }
        for phase, task_card in cases.items():
            InvestigationOrchestrationRun.objects.filter(id=self.orchestration_run.id).update(
                phase=phase
            )
            self._set_cache()

            self._update([_hypothesis()])

            assert self._task_card(self._updated_blocks()) == task_card, phase

    def test_failed_or_cancelled_run_shows_interrupted(self) -> None:
        for status in (
            InvestigationOrchestrationStatus.FAILED,
            InvestigationOrchestrationStatus.CANCELLED,
        ):
            self._set_cache()
            InvestigationOrchestrationRun.objects.filter(id=self.orchestration_run.id).update(
                status=status
            )

            self._update(
                [
                    _hypothesis(id="h1", order=0),
                    _hypothesis(
                        id="h2",
                        order=1,
                        effectiveStatus="supported",
                        agentVerdict={"rationale": "Cache misses exposed a slow lookup."},
                    ),
                ]
            )

            quotes = self._quotes(self._updated_blocks())
            assert [(quote[1]["text"], quote[2]["text"]) for quote in quotes] == [
                (
                    "\n● Not completed",
                    "\nVerification stopped before this explanation could be assessed.",
                ),
                ("\n● Supported", "\nCache misses exposed a slow lookup."),
            ], status
            assert self._task_card(self._updated_blocks()) == {
                "title": "Investigation interrupted",
                "status": "error",
                "detail": "Seer couldn't finish the investigation. "
                "The available work is preserved; no conclusion was produced.",
            }, status

    def test_run_awaiting_input_shows_waiting_card(self) -> None:
        self._set_cache(started_sent=False)
        InvestigationOrchestrationRun.objects.filter(id=self.orchestration_run.id).update(
            phase=InvestigationOrchestrationPhase.INVESTIGATING,
            status=InvestigationOrchestrationStatus.AWAITING_INPUT,
        )

        self._update([_hypothesis()])

        assert self._get_state()["started_sent"] is True
        assert self._task_card(self._updated_blocks()) == {
            "title": "Waiting for input",
            "status": "error",
            "detail": "Seer is paused until someone responds. Open the investigation to continue.",
        }

    def test_missing_status_message_ts_posts_new_message(self) -> None:
        self._set_cache(status_message_ts=None)

        self._update([_hypothesis()])

        self.mock_update.assert_not_called()
        post_kwargs = self.mock_post_message.call_args.kwargs
        assert post_kwargs["channel"] == self.channel_id
        assert post_kwargs["thread_ts"] == self.message_ts
        state = self._get_state()
        assert state["status_message_ts"] == self.status_ts

    def test_status_change_keeps_cache_alive(self) -> None:
        with freeze_time(datetime(2024, 8, 27, 10, 0, tzinfo=UTC)) as frozen:
            self._set_cache()
            frozen.shift(timedelta(hours=23))
            self._update([_hypothesis()])
            frozen.shift(timedelta(hours=2))

            assert self._get_cache() is not None

    @patch("sentry.seer.entrypoints.slack.investigation.record_sent")
    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_integration_error_on_update_is_swallowed(
        self, mock_record: Mock, mock_record_sent: Mock
    ) -> None:
        self._set_cache()
        self.mock_update.side_effect = TypedSlackApiError(
            "error", _slack_response({"ok": False, "error": "message_not_found"})
        )

        self._update([_hypothesis()])

        assert self._get_state() == {"status_message_ts": self.status_ts, "started_sent": True}
        assert_halt_metric(mock_record, IntegrationError())
        mock_record_sent.assert_not_called()

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_lock_failure_raises_for_task_retry(self, mock_record: Mock) -> None:
        self._set_cache()
        lock = Mock()
        lock.blocking_acquire.side_effect = UnableToAcquireLock("locked")

        with (
            patch("sentry.seer.entrypoints.slack.investigation.locks.get", return_value=lock),
            pytest.raises(UnableToAcquireLock),
        ):
            self._update([_hypothesis()])

        self.mock_update.assert_not_called()
        self.mock_post_message.assert_not_called()
        assert_halt_metric(mock_record, UnableToAcquireLock())

    def test_reused_cache_payload_uses_latest_thread_state(self) -> None:
        cache_payload = self._set_cache()
        self._update([_hypothesis()])
        self.mock_update.reset_mock()

        SlackInvestigationEntrypoint.on_investigation_update(
            cache_payload=cache_payload, investigation=self.investigation
        )

        self.mock_update.assert_not_called()
        self.mock_post_message.assert_not_called()

    def test_stale_run_argument_uses_latest_run(self) -> None:
        self._set_cache()
        stale_run = InvestigationOrchestrationRun.objects.get(id=self.orchestration_run.id)
        self.orchestration_run.projection = {"hypotheses": [_hypothesis(statement="Latest")]}
        self.orchestration_run.save(update_fields=["projection"])
        cache_payload = self._get_cache()
        assert cache_payload is not None

        SlackInvestigationEntrypoint.on_investigation_update(
            cache_payload=cache_payload, investigation=stale_run.investigation
        )

        (quote,) = self._quotes(self._updated_blocks())
        assert quote[0]["text"] == "1. Latest"

    def test_completed_run_posts_conclusion_once(self) -> None:
        self._set_cache()
        self._set_summary("A release added a slow font", "Preload the font.")
        self._set_status(InvestigationOrchestrationStatus.COMPLETED)

        self._update([_hypothesis()])
        self._update([_hypothesis()])

        self.mock_update.assert_called_once()
        assert self._conclusion_sections() == ["*A release added a slow font*\nPreload the font."]
        state = self._get_state()
        assert state["final_sent"] is True

    def test_conclusion_posts_when_status_is_unchanged(self) -> None:
        self._set_cache()
        self._set_summary("A release added a slow font")
        self._update([_hypothesis()])
        self.mock_update.reset_mock()
        self._set_status(InvestigationOrchestrationStatus.COMPLETED)

        self._update([_hypothesis()])

        self.mock_update.assert_not_called()
        assert self._conclusion_sections() == ["*A release added a slow font*"]

    def test_failed_or_cancelled_run_posts_no_conclusion(self) -> None:
        self._set_summary("A release added a slow font")
        for status in (
            InvestigationOrchestrationStatus.FAILED,
            InvestigationOrchestrationStatus.CANCELLED,
        ):
            self._set_cache()
            self._set_status(status)

            self._update([_hypothesis()])

            self.mock_post_message.assert_not_called()

    def test_conclusion_escapes_and_truncates_the_summary(self) -> None:
        self._set_cache()
        self._set_summary("<!channel> & friends", "a" * 3000)
        self._set_status(InvestigationOrchestrationStatus.COMPLETED)

        self._update([_hypothesis()])

        assert self._conclusion_sections() == [
            "*&lt;!channel&gt; &amp; friends*\n" + "a" * (MAX_SUMMARY_DESCRIPTION_LENGTH - 1) + "…"
        ]

    def test_conclusion_includes_the_suggested_next_step(self) -> None:
        self._set_cache()
        self._set_summary("A release added a slow font")
        self.create_notebook_action_request(
            notebook=self.investigation,
            primary=True,
            title="Preload the font",
            rationale="It stops blocking the first paint.",
        )
        self._set_status(InvestigationOrchestrationStatus.COMPLETED)

        self._update([_hypothesis()])

        assert self._conclusion_sections() == [
            "*A release added a slow font*",
            "*Suggested next step:* Preload the font\nIt stops blocking the first paint.",
        ]

    def test_conclusion_skips_next_steps_that_are_not_current(self) -> None:
        self._set_cache()
        self._set_summary("A release added a slow font")
        self.create_notebook_action_request(notebook=self.investigation, key="not-primary")
        self.create_notebook_action_request(
            notebook=self.investigation,
            key="withdrawn",
            primary=True,
            state=NotebookActionRequestState.WITHDRAWN,
        )
        self.create_notebook_action_request(
            notebook=self.investigation, key="other-report", primary=True, producer_revision=1
        )
        self._set_status(InvestigationOrchestrationStatus.COMPLETED)

        self._update([_hypothesis()])

        assert self._conclusion_sections() == ["*A release added a slow font*"]

    def test_conclusion_truncates_the_next_step_rationale(self) -> None:
        self._set_cache()
        self._set_summary("A release added a slow font")
        self.create_notebook_action_request(
            notebook=self.investigation, primary=True, title="Act", rationale="a" * 3000
        )
        self._set_status(InvestigationOrchestrationStatus.COMPLETED)

        self._update([_hypothesis()])

        assert self._conclusion_sections()[1] == (
            "*Suggested next step:* Act\n" + "a" * (MAX_NEXT_STEP_RATIONALE_LENGTH - 1) + "…"
        )

    def test_no_summary_marks_final_sent(self) -> None:
        self._set_cache()
        self._set_summary(None)
        self._set_status(InvestigationOrchestrationStatus.COMPLETED)

        self._update([_hypothesis()])

        self.mock_post_message.assert_not_called()
        state = self._get_state()
        assert state["final_sent"] is True

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_failed_conclusion_post_leaves_final_sent_unset(self, mock_record: Mock) -> None:
        self._set_summary("A release added a slow font")
        self._set_status(InvestigationOrchestrationStatus.COMPLETED)
        for error, halt_count in (("ratelimited", 2), ("invalid_blocks", 1)):
            self._set_cache()
            mock_record.reset_mock()
            self.mock_post_message.side_effect = TypedSlackApiError(
                "error", _slack_response({"ok": False, "error": error})
            )

            self._update([_hypothesis()])

            state = self._get_state()
            assert not state.get("final_sent"), error
            assert state["last_sent_state"] is not None, error
            halts = [
                call
                for call in mock_record.mock_calls
                if call.args[0] == EventLifecycleOutcome.HALTED
            ]
            assert len(halts) == halt_count, error

    def _use_open_period(self) -> None:
        self.group = self.create_group(project=self.project, create_open_period=False)
        self.open_period = GroupOpenPeriod.objects.create(
            group=self.group,
            project=self.project,
            date_started=datetime(2024, 8, 27, 9, 0, tzinfo=UTC),
            date_ended=datetime(2024, 8, 27, 12, 0, tzinfo=UTC),
        )
        self.investigation.update(
            source_type=NotebookSourceType.METRIC_OPEN_PERIOD,
            source={
                **self.investigation.source,
                "ref": {"groupId": str(self.group.id), "openPeriodId": str(self.open_period.id)},
            },
            source_key="open-period",
            source_revision=1,
        )

    def _alert_thread(
        self,
        channel_id: str,
        *,
        integration_id: int | None = None,
        group: Group | None = None,
        provider_key: NotificationProviderKey = NotificationProviderKey.SLACK,
        key_type: NotificationSource = NotificationSource.METRIC_ALERT,
        open_period_start: datetime | None = None,
        date_added: datetime = datetime(2024, 8, 27, 10, 0, tzinfo=UTC),
        has_integration: bool = True,
    ) -> NotificationThread:
        thread = NotificationThread.objects.create(
            thread_key=f"{provider_key}:{channel_id}",
            provider_key=provider_key,
            target_id=channel_id,
            thread_identifier=self.message_ts,
            key_type=key_type,
            key_data={
                "open_period_start": (
                    open_period_start or self.open_period.date_started
                ).isoformat()
            },
            object_type=NotificationThreadObjectType.GROUP,
            object_id=(group or self.group).id,
            integration_id=(integration_id or self.integration.id) if has_integration else None,
        )
        thread.update(date_added=date_added)
        return thread

    def _create_other_integration(self, external_id: str, **kwargs: Any) -> Any:
        return self.create_integration(
            organization=self.organization,
            external_id=external_id,
            provider="slack",
            metadata={"access_token": "xoxb-xxxxxxxxx-xxxxxxxxxx-xxxxxxxxxxxx"},
            **kwargs,
        )

    def _complete_with_conclusion(self) -> None:
        self._set_summary("The release added a slow font.")
        self._set_status(InvestigationOrchestrationStatus.COMPLETED)

    def _update_alert_threads(
        self, cache_payload: SlackInvestigationCachePayload | None = None
    ) -> None:
        SlackInvestigationEntrypoint.on_investigation_update(
            cache_payload=cache_payload, investigation=self.investigation
        )

    def _posts(self) -> list[tuple[str, str, str]]:
        return [
            (
                call.kwargs["channel"],
                call.kwargs["thread_ts"],
                {
                    "Seer finished the investigation": "conclusion",
                    "Sentry started a Seer investigation for this alert.": "started",
                    f"<@{self.slack_user_id}> started a Seer investigation for this alert.": "started",
                }.get(call.kwargs["text"], "status"),
            )
            for call in self.mock_post_message.call_args_list
        ]

    def test_alert_and_linked_runs_receive_start_and_conclusion_once(self) -> None:
        self._use_open_period()
        self._alert_thread(self.channel_id)
        for ts in ("10.1", "20.1"):
            run = Factories.create_seer_workflow_run(self.organization)
            execution = Factories.create_seer_workflow_run_execution(run)
            Factories.create_seer_workflow_output_link(execution, notebook=self.investigation)
            ThreadingService.get_or_create_thread(
                threading_config={
                    "key_type": NotificationSource.SEER_AUTOMATION_RUN_STARTED,
                    "provider_key": NotificationProviderKey.SLACK,
                    "key_data": {"run_id": run.id, "integration_id": self.integration.id},
                    "object_type": NotificationThreadObjectType.SEER_WORKFLOW_RUN,
                    "object_id": run.id,
                    "integration_id": self.integration.id,
                    "target_id": self.channel_id,
                    "thread_identifier": ts,
                    "provider_data": None,
                }
            )
        self._update_alert_threads()
        self._complete_with_conclusion()
        self._update_alert_threads()
        self._update_alert_threads()
        assert sorted(self._posts()) == sorted(
            (self.channel_id, ts, message)
            for ts in (self.message_ts, "10.1", "20.1")
            for message in ("started", "conclusion")
        )

    def test_alert_threads_get_conclusion(self) -> None:
        self._use_open_period()
        other = self._create_other_integration("TXXXXXXXXX4")
        self._alert_thread("CALERT0001")
        self._alert_thread("CALERT0002", integration_id=other.id)
        self._complete_with_conclusion()

        self._update_alert_threads()

        assert sorted(self._posts()) == [
            ("CALERT0001", self.message_ts, "conclusion"),
            ("CALERT0002", self.message_ts, "conclusion"),
        ]

    def test_alert_threads_skip_disabled_organization_integration(self) -> None:
        self._use_open_period()
        other = self._create_other_integration("TXXXXXXXXX4")
        with assume_test_silo_mode(SiloMode.CONTROL):
            OrganizationIntegration.objects.filter(
                organization_id=self.organization.id, integration_id=other.id
            ).update(status=ObjectStatus.DISABLED)
        self._alert_thread("CDISABLED1", integration_id=other.id)
        self._alert_thread("CALERT0001")
        self._complete_with_conclusion()

        self._update_alert_threads()

        assert self._posts() == [("CALERT0001", self.message_ts, "conclusion")]
        assert not self._get_state("CDISABLED1").get("final_sent")

    def test_delayed_alert_thread_gets_conclusion(self) -> None:
        self._use_open_period()
        self._alert_thread("CALERT0001", date_added=datetime(2024, 8, 27, 13, 0, tzinfo=UTC))
        self._complete_with_conclusion()

        self._update_alert_threads()

        assert self._posts() == [("CALERT0001", self.message_ts, "conclusion")]

    def test_alert_threads_get_started_announcement_once(self) -> None:
        self._use_open_period()
        self._alert_thread("CALERT0001")

        self._update_alert_threads()
        self._update_alert_threads()

        assert self._posts() == [("CALERT0001", self.message_ts, "started")]
        assert self._get_state("CALERT0001") == {"started_sent": True}

    def test_started_announcements_reach_multiple_workspaces_without_click_cache(self) -> None:
        self._use_open_period()
        other = self._create_other_integration("TXXXXXXXXX4")
        self._alert_thread("CALERT0001")
        self._alert_thread("CALERT0002", integration_id=other.id)

        self._update_alert_threads()

        assert sorted(self._posts()) == [
            ("CALERT0001", self.message_ts, "started"),
            ("CALERT0002", self.message_ts, "started"),
        ]
        assert [call.kwargs["text"] for call in self.mock_post_message.call_args_list] == [
            "Sentry started a Seer investigation for this alert.",
            "Sentry started a Seer investigation for this alert.",
        ]
        assert self._get_state("CALERT0001") == {"started_sent": True}
        assert self._get_state("CALERT0002") == {"started_sent": True}
        self.mock_update.assert_not_called()

    def test_click_then_update_shares_started_delivery_state(self) -> None:
        self._use_open_period()
        cache_payload = self._set_cache(status_message_ts=None, started_sent=False)
        self._alert_thread(self.channel_id)
        self._alert_thread("CALERT0002")

        self._get_entrypoint().on_trigger_investigation_success(investigation=self.investigation)
        self._update_alert_threads(cache_payload)
        self._update_alert_threads(cache_payload)

        assert self._posts() == [
            (self.channel_id, self.message_ts, "started"),
            ("CALERT0002", self.message_ts, "started"),
            (self.channel_id, self.message_ts, "status"),
        ]
        assert self.mock_post_message.call_args_list[1].kwargs["text"] == (
            "Sentry started a Seer investigation for this alert."
        )
        assert self._get_state()["started_sent"] is True
        assert self._get_state()["status_message_ts"] == self.status_ts
        assert self._get_state("CALERT0002") == {"started_sent": True}

    def test_update_then_click_shares_started_delivery_state(self) -> None:
        self._use_open_period()
        cache_payload = self._set_cache(status_message_ts=None, started_sent=False)
        self._alert_thread(self.channel_id)

        self._update_alert_threads(cache_payload)
        self._get_entrypoint().on_trigger_investigation_success(investigation=self.investigation)

        assert self._posts() == [
            (self.channel_id, self.message_ts, "started"),
            (self.channel_id, self.message_ts, "status"),
        ]
        assert self.mock_post_message.call_args_list[0].kwargs["text"] == (
            f"<@{self.slack_user_id}> started a Seer investigation for this alert."
        )

    def test_missing_started_marker_announces_clicked_thread_without_saved_alert(self) -> None:
        cache_payload = self._set_cache()
        self._investigation_threads().get().update(
            provider_data={"status_message_ts": self.status_ts}
        )

        self._update_alert_threads(cache_payload)
        self._update_alert_threads(cache_payload)

        assert self._posts() == [(self.channel_id, self.message_ts, "started")]
        assert self._get_state()["started_sent"] is True
        assert self._get_state()["last_sent_state"]

    def test_started_failure_does_not_block_other_threads_or_progress(self) -> None:
        self._use_open_period()
        cache_payload = self._set_cache(status_message_ts=None, started_sent=False)
        other = self._create_other_integration("TXXXXXXXXX4")
        with assume_test_silo_mode(SiloMode.CONTROL):
            OrganizationIntegration.objects.filter(
                organization_id=self.organization.id, integration_id=other.id
            ).update(status=ObjectStatus.DISABLED)
        self._alert_thread("CDISABLED1", integration_id=other.id)
        self._alert_thread("CERROR0001")
        self._alert_thread("CALERT0001")

        def post_message(**kwargs: Any) -> SlackResponse:
            if kwargs["channel"] in (self.channel_id, "CERROR0001") and "started" in kwargs["text"]:
                raise TypedSlackApiError(
                    "error", _slack_response({"ok": False, "error": "invalid_blocks"})
                )
            return _slack_response({"ok": True, "ts": self.status_ts})

        self.mock_post_message.side_effect = post_message
        self._update_alert_threads(cache_payload)

        assert self._get_state()["status_message_ts"] == self.status_ts
        assert not self._get_state().get("started_sent")
        assert not self._get_state("CERROR0001").get("started_sent")
        assert self._get_state("CALERT0001") == {"started_sent": True}
        assert not self._investigation_threads().filter(target_id="CDISABLED1").exists()

        self.mock_post_message.side_effect = None
        self.mock_post_message.reset_mock()
        self._update_alert_threads(cache_payload)
        self._update_alert_threads(cache_payload)

        assert self._posts() == [
            (self.channel_id, self.message_ts, "started"),
            ("CERROR0001", self.message_ts, "started"),
        ]
        assert self._get_state()["started_sent"] is True
        assert self._get_state("CERROR0001")["started_sent"] is True

    def test_late_threads_get_started_only_while_run_is_active(self) -> None:
        self._use_open_period()
        self._alert_thread("CALERT0001")
        self._update_alert_threads()
        self._alert_thread("CALERT0002")
        self._update_alert_threads()
        self._complete_with_conclusion()
        self._alert_thread("CALERT0003")

        self._update_alert_threads()

        assert sorted(self._posts()) == [
            ("CALERT0001", self.message_ts, "conclusion"),
            ("CALERT0001", self.message_ts, "started"),
            ("CALERT0002", self.message_ts, "conclusion"),
            ("CALERT0002", self.message_ts, "started"),
            ("CALERT0003", self.message_ts, "conclusion"),
        ]
        assert self._get_state("CALERT0001") == {"started_sent": True, "final_sent": True}
        assert self._get_state("CALERT0003") == {"final_sent": True}

    def test_stale_active_run_does_not_announce_terminal_run(self) -> None:
        self._use_open_period()
        self._alert_thread("CALERT0001")
        self._set_summary(None)
        for status in (
            InvestigationOrchestrationStatus.COMPLETED,
            InvestigationOrchestrationStatus.FAILED,
            InvestigationOrchestrationStatus.CANCELLED,
        ):
            self._set_status(status)

            self._update_alert_threads()

            self.mock_post_message.assert_not_called()

    def test_clicked_thread_gets_conclusion_once(self) -> None:
        self._use_open_period()
        cache_payload = self._set_cache(status_message_ts=None)
        self._alert_thread(self.channel_id)
        self._alert_thread("CALERT0002")
        self._complete_with_conclusion()

        self._update_alert_threads(cache_payload)
        self._update_alert_threads(cache_payload)

        assert self._posts() == [
            (self.channel_id, self.message_ts, "status"),
            (self.channel_id, self.message_ts, "conclusion"),
            ("CALERT0002", self.message_ts, "conclusion"),
        ]
        assert self._get_state()["final_sent"] is True
        assert self._get_state("CALERT0002") == {"final_sent": True}

    def test_alert_threads_get_conclusion_once(self) -> None:
        self._use_open_period()
        self._alert_thread("CALERT0001")
        self._complete_with_conclusion()

        self._update_alert_threads()
        self._update_alert_threads()

        assert self._posts() == [("CALERT0001", self.message_ts, "conclusion")]

    def test_failed_alert_thread_conclusion_is_retried_on_next_update(self) -> None:
        self._use_open_period()
        self._alert_thread("CALERT0001")
        self._complete_with_conclusion()
        self.mock_post_message.side_effect = TypedSlackApiError(
            "error", _slack_response({"ok": False, "error": "ratelimited"})
        )

        self._update_alert_threads()
        self.mock_post_message.side_effect = None
        self._update_alert_threads()
        self._update_alert_threads()

        assert self._posts() == [
            ("CALERT0001", self.message_ts, "conclusion"),
            ("CALERT0001", self.message_ts, "conclusion"),
        ]
        assert self._get_state("CALERT0001") == {"final_sent": True}

    def test_alert_threads_outside_open_period_or_slack_are_skipped(self) -> None:
        self._use_open_period()
        other_group = self.create_group(project=self.project, create_open_period=False)
        self._alert_thread("CALERT0001")
        self._alert_thread("CBEFORE001", open_period_start=datetime(2024, 8, 27, 8, 0, tzinfo=UTC))
        self._alert_thread("CAFTER0001", open_period_start=datetime(2024, 8, 27, 13, 0, tzinfo=UTC))
        self._alert_thread("CNOPERIOD1").update(key_data={})
        self._alert_thread("COTHERGRP1", group=other_group)
        self._alert_thread("CMSTEAMS01", provider_key=NotificationProviderKey.MSTEAMS)
        self._alert_thread("CISSUE0001", key_type=NotificationSource.ISSUE)
        self._alert_thread("CNOINTEGR1", has_integration=False)

        self._update_alert_threads()
        self._complete_with_conclusion()

        self._update_alert_threads()

        assert self._posts() == [
            ("CALERT0001", self.message_ts, "started"),
            ("CALERT0001", self.message_ts, "conclusion"),
        ]

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_alert_thread_failure_does_not_block_others(self, mock_record: Mock) -> None:
        self._use_open_period()
        disabled = self._create_other_integration("TXXXXXXXXX4", status=ObjectStatus.DISABLED)
        self._alert_thread("CDISABLED1", integration_id=disabled.id)
        self._alert_thread("CERROR0001")
        self._alert_thread("CALERT0001")
        self._complete_with_conclusion()

        def post_message(**kwargs: Any) -> SlackResponse:
            if kwargs["channel"] == "CERROR0001":
                raise TypedSlackApiError(
                    "error", _slack_response({"ok": False, "error": "ratelimited"})
                )
            return _slack_response({"ok": True, "ts": self.status_ts})

        self.mock_post_message.side_effect = post_message

        self._update_alert_threads()

        assert sorted(self._posts()) == [
            ("CALERT0001", self.message_ts, "conclusion"),
            ("CERROR0001", self.message_ts, "conclusion"),
        ]
        assert "integration_not_found" in [
            call.args[1]
            for call in mock_record.mock_calls
            if call.args[0] == EventLifecycleOutcome.HALTED
        ]
