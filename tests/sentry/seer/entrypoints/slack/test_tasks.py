from __future__ import annotations

from collections.abc import Callable
from typing import Any
from unittest import mock
from unittest.mock import ANY, MagicMock, patch

from django.test import override_settings
from sentry_protos.billing.v1.common.v1.seer_billing_feature_pb2 import (
    SEER_BILLING_FEATURE_SEER_AGENT_SLACK,
)
from sentry_protos.billing.v1.services.seer_feature_billing.v1.endpoint_check_seer_credits_pb2 import (
    CheckSeerCreditsResponse,
)

from sentry.integrations.messaging.metrics import SeerSlackHaltReason
from sentry.notifications.platform.templates.seer import (
    AGENT_DAILY_LIMIT_MESSAGE,
    AGENT_OUT_OF_CREDITS_MESSAGE,
)
from sentry.seer.credits import SeerOperation
from sentry.seer.entrypoints.slack.analytics import (
    SlackSeerAgentConversation,
    SlackSeerAgentFeedback,
    SlackSeerAgentResponded,
)
from sentry.seer.entrypoints.slack.cache import (
    SlackSeerAgentMessageCache,
    SlackSeerAgentReplyCache,
)
from sentry.seer.entrypoints.slack.entrypoint import EntrypointSetupError
from sentry.seer.entrypoints.slack.metrics import (
    ProcessMentionFailureReason,
    ProcessMentionHaltReason,
    ProcessReactionFailureReason,
    ProcessReactionHaltReason,
)
from sentry.seer.entrypoints.slack.tasks import (
    _build_inaccessible_links_renderable,
    process_mention_for_slack,
    process_reaction_for_slack,
)
from sentry.shared_integrations.exceptions import IntegrationError
from sentry.testutils.asserts import assert_failure_metric, assert_halt_metric
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.analytics import (
    assert_any_analytics_event,
    assert_last_analytics_event,
    assert_not_analytics_event,
)

TASK_KWARGS: dict[str, Any] = {
    "integration_id": 123,
    "channel_id": "C1234567890",
    "ts": "1234567890.654321",
    "thread_ts": "1234567890.123456",
    "text": "<@U0BOT> What is causing this issue?",
    "slack_user_id": "U1234567890",
    "bot_user_id": "U0BOT",
    "conversation_type": SlackSeerAgentConversation.APP_MENTION,
}


_SEER_SLACK_FEATURES = {
    "organizations:seer-explorer": True,
}


class ProcessMentionForSlackTest(TestCase):
    def _run_task(self, **overrides: object) -> None:
        kwargs: dict[str, Any] = {
            **TASK_KWARGS,
            "organization_id": self.organization.id,
            **overrides,
        }
        process_mention_for_slack(**kwargs)

    @patch("sentry.analytics.record")
    @patch("sentry.seer.entrypoints.slack.tasks._count_linked_users")
    @patch("sentry.seer.entrypoints.slack.tasks.SeerAgentOperator")
    @patch("sentry.seer.entrypoints.slack.tasks.SlackAgentEntrypoint")
    @patch("sentry.seer.entrypoints.slack.tasks._resolve_user")
    def test_happy_path(
        self,
        mock_resolve_user: MagicMock,
        mock_agent_cls: MagicMock,
        mock_operator_cls: MagicMock,
        mock_count_linked: MagicMock,
        mock_record: MagicMock,
    ) -> None:
        mock_user = MagicMock(id=self.user.id, username="alice")
        mock_resolve_user.return_value = mock_user

        mock_operator_cls.has_access.return_value = True
        mock_entrypoint = MagicMock()
        mock_entrypoint.thread_ts = "1234567890.123456"
        mock_entrypoint.install.get_thread_history.return_value = []
        mock_agent_cls.return_value = mock_entrypoint

        mock_operator = MagicMock()
        mock_operator.trigger_agent.return_value = 42
        mock_operator_cls.return_value = mock_operator

        mock_count_linked.return_value = 0

        self._run_task()

        mock_operator.trigger_agent.assert_called_once()
        call_kwargs = mock_operator.trigger_agent.call_args[1]
        assert call_kwargs["organization"] == self.organization
        assert call_kwargs["user"] is mock_user
        assert call_kwargs["prompt"] == "What is causing this issue?"
        assert call_kwargs["on_page_context"] is None
        assert call_kwargs["category_key"] == "slack_thread"
        assert call_kwargs["category_value"] == "C1234567890:1234567890.123456"

        assert_last_analytics_event(
            mock_record,
            SlackSeerAgentResponded(
                organization_id=self.organization.id,
                org_slug=self.organization.slug,
                user_id=self.user.id,
                username="alice",
                thread_ts="1234567890.123456",
                prompt_length=len("What is causing this issue?"),
                run_id=42,
                integration_id=123,
                messages_in_thread=1,
                seer_msgs_in_thread=0,
                unique_users_in_thread=1,
                linked_users_in_thread=0,
                conversation_type=SlackSeerAgentConversation.APP_MENTION,
            ),
        )

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    @patch("sentry.seer.entrypoints.slack.tasks.SeerAgentOperator")
    @patch("sentry.seer.entrypoints.slack.tasks.SlackAgentEntrypoint")
    def test_org_not_found(
        self, mock_agent_cls: MagicMock, mock_operator_cls: MagicMock, mock_record: MagicMock
    ) -> None:
        self._run_task(organization_id=999999999)

        mock_operator_cls.has_access.assert_not_called()
        mock_agent_cls.assert_not_called()
        mock_operator_cls.assert_not_called()
        assert_failure_metric(mock_record, ProcessMentionFailureReason.ORG_NOT_FOUND)

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    @patch("sentry.seer.entrypoints.slack.tasks.SeerAgentOperator")
    @patch("sentry.seer.entrypoints.slack.tasks.SlackAgentEntrypoint")
    def test_no_agent_access(
        self, mock_agent_cls: MagicMock, mock_operator_cls: MagicMock, mock_record: MagicMock
    ) -> None:
        mock_operator_cls.has_access.return_value = False

        self._run_task()

        mock_agent_cls.assert_not_called()
        mock_operator_cls.assert_not_called()
        assert_failure_metric(mock_record, ProcessMentionFailureReason.NO_AGENT_ACCESS)

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    @patch("sentry.seer.entrypoints.slack.tasks.SeerAgentOperator")
    @patch("sentry.seer.entrypoints.slack.tasks.SlackAgentEntrypoint")
    def test_integration_not_found(
        self, mock_agent_cls: MagicMock, mock_operator_cls: MagicMock, mock_record: MagicMock
    ) -> None:
        mock_operator_cls.has_access.return_value = True
        mock_agent_cls.side_effect = EntrypointSetupError("not found")

        self._run_task()

        mock_operator_cls.assert_not_called()
        assert_failure_metric(mock_record, EntrypointSetupError("not found"))

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    @patch("sentry.seer.entrypoints.slack.tasks.send_halt_message")
    @patch("sentry.seer.entrypoints.slack.tasks.SeerAgentOperator")
    @patch("sentry.seer.entrypoints.slack.tasks.SlackAgentEntrypoint")
    @patch("sentry.seer.entrypoints.slack.tasks._resolve_user")
    def test_identity_not_linked(
        self,
        mock_resolve_user: MagicMock,
        mock_agent_cls: MagicMock,
        mock_operator_cls: MagicMock,
        mock_send_halt: MagicMock,
        mock_record: MagicMock,
    ) -> None:
        mock_resolve_user.return_value = None

        mock_operator_cls.has_access.return_value = True
        mock_entrypoint = MagicMock()
        mock_entrypoint.thread_ts = "1234567890.123456"
        mock_agent_cls.return_value = mock_entrypoint

        self._run_task()

        mock_send_halt.assert_called_once_with(
            integration=mock_entrypoint.integration,
            slack_user_id=mock_entrypoint.slack_user_id,
            channel_id=mock_entrypoint.channel_id,
            thread_ts="1234567890.123456",
            halt_reason=SeerSlackHaltReason.IDENTITY_NOT_LINKED,
        )
        mock_operator_cls.assert_not_called()
        assert_halt_metric(mock_record, ProcessMentionHaltReason.IDENTITY_NOT_LINKED)

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    @patch("sentry.seer.entrypoints.slack.tasks.send_not_org_member_message")
    @patch("sentry.seer.entrypoints.slack.tasks.SeerAgentOperator")
    @patch("sentry.seer.entrypoints.slack.tasks.SlackAgentEntrypoint")
    @patch("sentry.seer.entrypoints.slack.tasks._resolve_user")
    def test_user_not_org_member(
        self,
        mock_resolve_user: MagicMock,
        mock_agent_cls: MagicMock,
        mock_operator_cls: MagicMock,
        mock_send_not_member: MagicMock,
        mock_record: MagicMock,
    ) -> None:
        other_org = self.create_organization(name="Other Org")
        mock_user = MagicMock(id=self.create_user().id)
        mock_resolve_user.return_value = mock_user

        mock_operator_cls.has_access.return_value = True
        mock_entrypoint = MagicMock()
        mock_agent_cls.return_value = mock_entrypoint

        self._run_task(organization_id=other_org.id)

        mock_operator_cls.assert_not_called()
        mock_send_not_member.assert_called_once_with(
            integration_id=mock_entrypoint.integration.id,
            slack_user_id=mock_entrypoint.slack_user_id,
            channel_id=mock_entrypoint.channel_id,
            thread_ts="1234567890.123456",
            org_name="Other Org",
        )
        mock_entrypoint.install.set_thread_status.assert_called_once_with(
            channel_id="C1234567890",
            thread_ts="1234567890.123456",
            status="",
        )
        assert_halt_metric(mock_record, ProcessMentionHaltReason.USER_NOT_ORG_MEMBER)

    @patch("sentry.analytics.record")
    @patch("sentry.seer.entrypoints.slack.tasks._count_linked_users")
    @patch("sentry.seer.entrypoints.slack.tasks.SeerAgentOperator")
    @patch("sentry.seer.entrypoints.slack.tasks.SlackAgentEntrypoint")
    @patch("sentry.seer.entrypoints.slack.tasks._resolve_user")
    def test_with_thread_context(
        self,
        mock_resolve_user: MagicMock,
        mock_agent_cls: MagicMock,
        mock_operator_cls: MagicMock,
        mock_count_linked: MagicMock,
        mock_record: MagicMock,
    ) -> None:
        mock_resolve_user.return_value = MagicMock(id=self.user.id, username="alice")

        mock_operator_cls.has_access.return_value = True
        mock_entrypoint = MagicMock()
        mock_entrypoint.thread_ts = "1234567890.000001"
        mock_entrypoint.install.get_thread_history.return_value = [
            {"user": "U111", "text": "help me debug this"},
            {"user": "U0BOT", "text": "let me take a look", "ts": "1234567890.000002"},
            {"user": "U222", "text": "sure, what's the error?"},
            {"user": "U0BOT", "text": "I'm on it", "ts": "1234567890.000003"},
            {"user": "U1234567890", "text": "<@U0BOT> What is causing this issue?"},
        ]
        mock_agent_cls.return_value = mock_entrypoint

        mock_operator = MagicMock()
        mock_operator.trigger_agent.return_value = 99
        mock_operator_cls.return_value = mock_operator

        mock_count_linked.return_value = 1

        # Both replies came from Seer; only the second belongs to the run being continued.
        for ts, run_id in (("1234567890.000002", 6), ("1234567890.000003", 7)):
            SlackSeerAgentMessageCache.set(
                integration_id=123,
                channel_id="C1234567890",
                message_ts=ts,
                payload={"thread_ts": "1234567890.000001", "run_id": run_id},
            )
        SlackSeerAgentReplyCache.set(
            run_id=7, key="answer", reply={"message_ts": "1234567890.000003"}
        )

        self._run_task(
            thread_ts="1234567890.000001",
            conversation_type=SlackSeerAgentConversation.DIRECT_MESSAGE,
        )

        mock_entrypoint.install.get_thread_history.assert_called_once_with(
            channel_id="C1234567890",
            thread_ts="1234567890.000001",
        )
        call_kwargs = mock_operator.trigger_agent.call_args[1]
        on_page_context = call_kwargs["on_page_context"]
        assert on_page_context is not None
        assert "User <@U111>: help me debug this" in on_page_context
        assert "User <@U222>: sure, what's the error?" in on_page_context
        assert "Sentry (you), earlier reply: let me take a look" in on_page_context
        assert "Sentry (you), earlier reply: I'm on it" in on_page_context
        assert "User <@U1234567890>: @Sentry What is causing this issue?" in on_page_context

        continue_on_page_context = call_kwargs["continue_on_page_context"](7)
        assert "User <@U111>: help me debug this" in continue_on_page_context
        assert "Sentry (you), earlier reply: let me take a look" in continue_on_page_context
        assert "I'm on it" not in continue_on_page_context

        mock_count_linked.assert_called_once()
        assert mock_count_linked.call_args.kwargs["slack_user_ids"] == {
            "U111",
            "U222",
            "U1234567890",
        }

        assert_last_analytics_event(
            mock_record,
            SlackSeerAgentResponded(
                organization_id=self.organization.id,
                org_slug=self.organization.slug,
                user_id=self.user.id,
                username="alice",
                thread_ts="1234567890.000001",
                prompt_length=len("What is causing this issue?"),
                run_id=99,
                integration_id=123,
                messages_in_thread=5,
                seer_msgs_in_thread=2,
                unique_users_in_thread=3,
                linked_users_in_thread=1,
                conversation_type=SlackSeerAgentConversation.DIRECT_MESSAGE,
            ),
        )

    @patch("sentry.seer.entrypoints.slack.tasks._count_linked_users", return_value=0)
    @patch("sentry.seer.entrypoints.slack.tasks.SeerAgentOperator")
    @patch("sentry.seer.entrypoints.slack.tasks.SlackAgentEntrypoint")
    @patch("sentry.seer.entrypoints.slack.tasks._resolve_user")
    def test_alert_thread_lists_referenced_issues_from_the_org(
        self,
        mock_resolve_user: MagicMock,
        mock_agent_cls: MagicMock,
        mock_operator_cls: MagicMock,
        mock_count_linked: MagicMock,
    ) -> None:
        group = self.create_group(project=self.project)
        other_org_group = self.create_group(
            project=self.create_project(organization=self.create_organization())
        )
        mock_resolve_user.return_value = MagicMock(id=self.user.id, username="alice")
        mock_operator_cls.has_access.return_value = True
        mock_entrypoint = MagicMock()
        mock_entrypoint.thread_ts = "1234567890.123456"
        mock_entrypoint.install.get_thread_history.return_value = [
            {
                "user": "U0BOT",
                "blocks": [
                    {
                        "type": "section",
                        "block_id": f'{{"issue": {issue_id}}}',
                        "text": {"type": "mrkdwn", "text": "alert body"},
                    }
                ],
            }
            for issue_id in (group.id, other_org_group.id)
        ] + [{"user": "U1234567890", "text": "<@U0BOT> What is causing this issue?"}]
        mock_agent_cls.return_value = mock_entrypoint
        mock_operator = MagicMock()
        mock_operator.trigger_agent.return_value = 1
        mock_operator_cls.return_value = mock_operator

        self._run_task()

        call_kwargs = mock_operator.trigger_agent.call_args[1]
        for context in (call_kwargs["on_page_context"], call_kwargs["continue_on_page_context"](1)):
            assert context.startswith("Sentry issues referenced by alerts in this Slack thread")
            assert f"issue_id: {group.id}, short_id: {group.qualified_short_id}" in context
            assert f"issue_id: {other_org_group.id}" not in context
            assert "Sentry alert: alert body" in context

    @patch("sentry.seer.entrypoints.slack.tasks.build_investigation_thread_context")
    @patch("sentry.seer.entrypoints.slack.tasks.SeerAgentOperator")
    @patch("sentry.seer.entrypoints.slack.tasks.SlackAgentEntrypoint")
    @patch("sentry.seer.entrypoints.slack.tasks._resolve_user")
    def test_investigation_thread_context(
        self,
        mock_resolve_user: MagicMock,
        mock_agent_cls: MagicMock,
        mock_operator_cls: MagicMock,
        mock_investigation_context: MagicMock,
    ) -> None:
        mock_resolve_user.return_value = MagicMock(id=self.user.id, username="alice")
        mock_operator_cls.has_access.return_value = True
        mock_entrypoint = MagicMock()
        mock_entrypoint.thread_ts = "1234567890.000001"
        mock_entrypoint.install.get_thread_history.return_value = [
            {"user": "U0BOT", "text": "Checkout is slow"},
        ]
        mock_agent_cls.return_value = mock_entrypoint
        mock_operator = MagicMock()
        mock_operator.trigger_agent.return_value = 99
        mock_operator_cls.return_value = mock_operator
        mock_investigation_context.return_value = "This Slack thread is about Seer investigation 7"

        self._run_task(thread_ts="1234567890.000001")

        mock_investigation_context.assert_called_once_with(
            organization_id=self.organization.id,
            integration_id=123,
            channel_id="C1234567890",
            thread_ts="1234567890.000001",
        )
        on_page_context = mock_operator.trigger_agent.call_args[1]["on_page_context"]
        assert on_page_context.startswith("This Slack thread is about Seer investigation 7\n\n")
        assert on_page_context.endswith(
            "Sentry app message (may be one of your earlier replies): Checkout is slow"
        )

    @patch("sentry.seer.entrypoints.slack.tasks.SeerAgentOperator")
    @patch("sentry.seer.entrypoints.slack.tasks.SlackAgentEntrypoint")
    @patch("sentry.seer.entrypoints.slack.tasks._resolve_user")
    def test_without_thread_context(
        self, mock_resolve_user: MagicMock, mock_agent_cls: MagicMock, mock_operator_cls: MagicMock
    ) -> None:
        mock_resolve_user.return_value = MagicMock(id=self.user.id)

        mock_operator_cls.has_access.return_value = True
        mock_entrypoint = MagicMock()
        mock_entrypoint.thread_ts = "1234567890.123456"
        mock_agent_cls.return_value = mock_entrypoint

        mock_operator = MagicMock()
        mock_operator.trigger_agent.return_value = 1
        mock_operator_cls.return_value = mock_operator

        self._run_task(thread_ts=None)

        mock_entrypoint.install.get_thread_history.assert_not_called()
        call_kwargs = mock_operator.trigger_agent.call_args[1]
        assert call_kwargs["on_page_context"] is None

    @patch("sentry.analytics.record")
    @patch("sentry.seer.entrypoints.slack.tasks._count_linked_users")
    @patch("sentry.seer.entrypoints.slack.tasks.SeerAgentOperator")
    @patch("sentry.seer.entrypoints.slack.tasks.SlackAgentEntrypoint")
    @patch("sentry.seer.entrypoints.slack.tasks._resolve_user")
    def test_top_level_mention_analytics(
        self,
        mock_resolve_user: MagicMock,
        mock_agent_cls: MagicMock,
        mock_operator_cls: MagicMock,
        mock_count_linked: MagicMock,
        mock_record: MagicMock,
    ) -> None:
        mock_resolve_user.return_value = MagicMock(id=self.user.id, username="alice")

        mock_operator_cls.has_access.return_value = True
        mock_entrypoint = MagicMock()
        mock_entrypoint.thread_ts = "1234567890.654321"
        mock_agent_cls.return_value = mock_entrypoint

        mock_operator = MagicMock()
        mock_operator.trigger_agent.return_value = 7
        mock_operator_cls.return_value = mock_operator

        mock_count_linked.return_value = 1

        self._run_task(thread_ts=None)

        mock_count_linked.assert_called_once()
        assert mock_count_linked.call_args.kwargs["slack_user_ids"] == {"U1234567890"}

        assert_last_analytics_event(
            mock_record,
            SlackSeerAgentResponded(
                organization_id=self.organization.id,
                org_slug=self.organization.slug,
                user_id=self.user.id,
                username="alice",
                thread_ts="1234567890.654321",
                prompt_length=len("What is causing this issue?"),
                run_id=7,
                integration_id=123,
                messages_in_thread=1,
                seer_msgs_in_thread=0,
                unique_users_in_thread=1,
                linked_users_in_thread=1,
                conversation_type=SlackSeerAgentConversation.APP_MENTION,
            ),
        )

    @patch("sentry.analytics.record")
    @patch("sentry.seer.entrypoints.slack.tasks.SeerAgentOperator")
    @patch("sentry.seer.entrypoints.slack.tasks.SlackAgentEntrypoint")
    @patch("sentry.seer.entrypoints.slack.tasks._resolve_user")
    def test_skips_analytics_when_trigger_agent_fails(
        self,
        mock_resolve_user: MagicMock,
        mock_agent_cls: MagicMock,
        mock_operator_cls: MagicMock,
        mock_record: MagicMock,
    ) -> None:
        mock_resolve_user.return_value = MagicMock(id=self.user.id)

        mock_operator_cls.has_access.return_value = True
        mock_entrypoint = MagicMock()
        mock_entrypoint.thread_ts = "1234567890.123456"
        mock_agent_cls.return_value = mock_entrypoint

        mock_operator = MagicMock()
        mock_operator.trigger_agent.return_value = None
        mock_operator_cls.return_value = mock_operator

        self._run_task()

        assert_not_analytics_event(mock_record, SlackSeerAgentResponded)


class ProcessMentionSeerCreditsTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.mock_entrypoint = MagicMock()
        self.mock_entrypoint.thread_ts = "1234567890.123456"
        self.mock_entrypoint.install.get_thread_history.return_value = []

    def _run_task(
        self, *, user_id: int, mock_agent_cls: MagicMock, mock_resolve_user: MagicMock
    ) -> None:
        mock_resolve_user.return_value = MagicMock(id=user_id, username="alice")
        mock_agent_cls.return_value = self.mock_entrypoint
        process_mention_for_slack(**{**TASK_KWARGS, "organization_id": self.organization.id})

    def _sent_text(self, thread_ts: str = "1234567890.123456") -> str:
        self.mock_entrypoint.install.send_threaded_ephemeral_message.assert_not_called()
        send = self.mock_entrypoint.install.send_threaded_message
        send.assert_called_once()
        call_kwargs = send.call_args.kwargs
        assert call_kwargs["channel_id"] == self.mock_entrypoint.channel_id
        assert call_kwargs["thread_ts"] == thread_ts
        return call_kwargs["renderable"]["text"]

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    @patch(
        "sentry.seer.entrypoints.slack.tasks.check_seer_operation",
        return_value=CheckSeerCreditsResponse(has_enough_credits=False),
    )
    @patch("sentry.seer.entrypoints.slack.tasks.SeerAgentOperator")
    @patch("sentry.seer.entrypoints.slack.tasks.SlackAgentEntrypoint")
    @patch("sentry.seer.entrypoints.slack.tasks._resolve_user")
    def test_out_of_credits_replies_instead_of_running(
        self,
        mock_resolve_user: MagicMock,
        mock_agent_cls: MagicMock,
        mock_operator_cls: MagicMock,
        mock_check: MagicMock,
        mock_record: MagicMock,
    ) -> None:
        mock_operator_cls.has_access.return_value = True

        self._run_task(
            user_id=self.user.id, mock_agent_cls=mock_agent_cls, mock_resolve_user=mock_resolve_user
        )

        mock_check.assert_called_once_with(
            self.organization,
            SEER_BILLING_FEATURE_SEER_AGENT_SLACK,
            SeerOperation.AGENT_CHAT_MESSAGE,
        )
        mock_operator_cls.assert_not_called()
        self.mock_entrypoint.install.get_thread_history.assert_not_called()

        assert self._sent_text() == AGENT_OUT_OF_CREDITS_MESSAGE

        self.mock_entrypoint.install.set_thread_status.assert_called_once_with(
            channel_id="C1234567890",
            thread_ts="1234567890.123456",
            status="",
        )
        assert_halt_metric(mock_record, ProcessMentionHaltReason.OUT_OF_SEER_CREDITS)

    @patch(
        "sentry.seer.entrypoints.slack.tasks.check_seer_operation",
        return_value=CheckSeerCreditsResponse(has_enough_credits=False),
    )
    @patch("sentry.seer.entrypoints.slack.tasks.SeerAgentOperator")
    @patch("sentry.seer.entrypoints.slack.tasks.SlackAgentEntrypoint")
    @patch("sentry.seer.entrypoints.slack.tasks._resolve_user")
    def test_out_of_credits_top_level_mention_starts_a_thread(
        self,
        mock_resolve_user: MagicMock,
        mock_agent_cls: MagicMock,
        mock_operator_cls: MagicMock,
        _mock_check: MagicMock,
    ) -> None:
        mock_operator_cls.has_access.return_value = True
        mock_resolve_user.return_value = MagicMock(id=self.user.id, username="alice")
        mock_agent_cls.return_value = self.mock_entrypoint

        process_mention_for_slack(
            **{**TASK_KWARGS, "organization_id": self.organization.id, "thread_ts": None}
        )

        assert self._sent_text(thread_ts=TASK_KWARGS["ts"]) == AGENT_OUT_OF_CREDITS_MESSAGE

    @patch(
        "sentry.seer.entrypoints.slack.tasks.check_seer_operation",
        return_value=CheckSeerCreditsResponse(has_enough_credits=False),
    )
    @patch("sentry.seer.entrypoints.slack.tasks.SeerAgentOperator")
    @patch("sentry.seer.entrypoints.slack.tasks.SlackAgentEntrypoint")
    @patch("sentry.seer.entrypoints.slack.tasks._resolve_user")
    def test_out_of_credits_still_clears_status_when_reply_fails(
        self,
        mock_resolve_user: MagicMock,
        mock_agent_cls: MagicMock,
        mock_operator_cls: MagicMock,
        _mock_check: MagicMock,
    ) -> None:
        mock_operator_cls.has_access.return_value = True
        self.mock_entrypoint.install.send_threaded_message.side_effect = IntegrationError(
            "slack down"
        )

        self._run_task(
            user_id=self.user.id, mock_agent_cls=mock_agent_cls, mock_resolve_user=mock_resolve_user
        )

        mock_operator_cls.assert_not_called()
        self.mock_entrypoint.install.set_thread_status.assert_called_once_with(
            channel_id="C1234567890",
            thread_ts="1234567890.123456",
            status="",
        )

    @patch(
        "sentry.seer.entrypoints.slack.tasks.check_seer_operation",
        return_value=CheckSeerCreditsResponse(
            has_enough_credits=False,
            denial_reason=CheckSeerCreditsResponse.DENIAL_REASON_DAILY_CAP_EXCEEDED,
        ),
    )
    @patch("sentry.seer.entrypoints.slack.tasks.SeerAgentOperator")
    @patch("sentry.seer.entrypoints.slack.tasks.SlackAgentEntrypoint")
    @patch("sentry.seer.entrypoints.slack.tasks._resolve_user")
    def test_daily_limit_reply_says_the_limit_was_hit(
        self,
        mock_resolve_user: MagicMock,
        mock_agent_cls: MagicMock,
        mock_operator_cls: MagicMock,
        _mock_check: MagicMock,
    ) -> None:
        mock_operator_cls.has_access.return_value = True

        self._run_task(
            user_id=self.user.id, mock_agent_cls=mock_agent_cls, mock_resolve_user=mock_resolve_user
        )

        mock_operator_cls.assert_not_called()
        assert self._sent_text() == AGENT_DAILY_LIMIT_MESSAGE

    @patch("sentry.seer.credits.seer_credit.backend.check_seer_credits")
    @patch("sentry.seer.entrypoints.slack.tasks.SeerAgentOperator")
    @patch("sentry.seer.entrypoints.slack.tasks.SlackAgentEntrypoint")
    @patch("sentry.seer.entrypoints.slack.tasks._resolve_user")
    def test_token_billed_with_enough_credits_runs(
        self,
        mock_resolve_user: MagicMock,
        mock_agent_cls: MagicMock,
        mock_operator_cls: MagicMock,
        mock_check: MagicMock,
    ) -> None:
        mock_operator_cls.has_access.return_value = True
        mock_operator_cls.return_value.trigger_agent.return_value = None
        mock_check.return_value = MagicMock(has_enough_credits=True)

        with self.feature("organizations:token-billed-seer-enabled"):
            self._run_task(
                user_id=self.user.id,
                mock_agent_cls=mock_agent_cls,
                mock_resolve_user=mock_resolve_user,
            )

        mock_check.assert_called_once()
        mock_operator_cls.return_value.trigger_agent.assert_called_once()
        self.mock_entrypoint.install.send_threaded_message.assert_not_called()

    @patch("sentry.seer.credits.seer_credit.backend.check_seer_credits")
    @patch("sentry.seer.entrypoints.slack.tasks.SeerAgentOperator")
    @patch("sentry.seer.entrypoints.slack.tasks.SlackAgentEntrypoint")
    @patch("sentry.seer.entrypoints.slack.tasks._resolve_user")
    def test_token_billed_without_enough_credits_halts(
        self,
        mock_resolve_user: MagicMock,
        mock_agent_cls: MagicMock,
        mock_operator_cls: MagicMock,
        mock_check: MagicMock,
    ) -> None:
        mock_operator_cls.has_access.return_value = True
        mock_check.return_value = MagicMock(has_enough_credits=False)

        with self.feature("organizations:token-billed-seer-enabled"):
            self._run_task(
                user_id=self.user.id,
                mock_agent_cls=mock_agent_cls,
                mock_resolve_user=mock_resolve_user,
            )

        mock_operator_cls.assert_not_called()
        assert self._sent_text() == AGENT_OUT_OF_CREDITS_MESSAGE


class LinkedMessagesContextTest(TestCase):
    """Tests for the Slack-permalink → on_page_context wiring."""

    LINKED_PERMALINK = "https://acme.slack.com/archives/C9999LINKED/p1700000000222222"

    def setUp(self) -> None:
        super().setUp()
        self.mock_resolve_user = self._start_patch(
            patch("sentry.seer.entrypoints.slack.tasks._resolve_user")
        )
        self.mock_agent_cls = self._start_patch(
            patch("sentry.seer.entrypoints.slack.tasks.SlackAgentEntrypoint")
        )
        self.mock_operator_cls = self._start_patch(
            patch("sentry.seer.entrypoints.slack.tasks.SeerAgentOperator")
        )
        self.mock_count = self._start_patch(
            patch("sentry.seer.entrypoints.slack.tasks._count_linked_users", return_value=0)
        )
        self.mock_record = self._start_patch(patch("sentry.analytics.record"))

        self._build_mocks()

    def _start_patch(self, p: mock._patch[MagicMock]) -> MagicMock:
        mock = p.start()
        self.addCleanup(p.stop)
        return mock

    def _build_mocks(
        self,
        *,
        thread_history_side_effect: Callable[..., object] | None = None,
        conversations_info_side_effect: Callable[..., object] | None = None,
    ) -> None:
        self.mock_user = MagicMock(id=self.user.id, username="alice")
        self.mock_entrypoint = MagicMock()
        self.mock_entrypoint.thread_ts = "1234567890.123456"
        self.mock_entrypoint.channel_id = TASK_KWARGS["channel_id"]
        self.mock_entrypoint.slack_user_id = TASK_KWARGS["slack_user_id"]
        self.mock_entrypoint.integration.metadata = {"domain_name": "acme.slack.com"}
        self.mock_entrypoint.integration.external_id = "T0TEAM"
        self.mock_entrypoint.integration.id = TASK_KWARGS["integration_id"]

        # Default: every channel is public unless the test overrides this.
        self.mock_entrypoint.install.get_conversations_info.side_effect = (
            conversations_info_side_effect
            if conversations_info_side_effect is not None
            else lambda **_: {"channel": {"is_private": False}}
        )
        # ``get_thread_history`` covers both the permalink-resolution path
        # (with latest/oldest narrowing) and the in-thread context path.
        self.mock_entrypoint.install.get_thread_history.side_effect = (
            thread_history_side_effect if thread_history_side_effect is not None else lambda **_: []
        )

        self.mock_operator = MagicMock()
        self.mock_operator.trigger_agent.return_value = 42

        self.mock_resolve_user.return_value = self.mock_user
        self.mock_operator_cls.has_access.return_value = True
        self.mock_agent_cls.return_value = self.mock_entrypoint
        self.mock_operator_cls.return_value = self.mock_operator

    def _run(self, *, text: str, **overrides: object) -> None:
        kwargs: dict[str, Any] = {
            **TASK_KWARGS,
            "organization_id": self.organization.id,
            "text": text,
            **overrides,
        }
        process_mention_for_slack(**kwargs)

    def test_top_level_permalink_fetches_single_message(self) -> None:
        def history(*, channel_id: str, thread_ts: str, **kwargs: object) -> list[dict[str, str]]:
            if channel_id == "C9999LINKED":
                return [{"user": "ULINK", "text": "linked body", "ts": "1700000000.222222"}]
            return []

        self._build_mocks(thread_history_side_effect=history)

        self._run(text=f"<@U0BOT> what about <{self.LINKED_PERMALINK}>")

        # The fetch is narrowed to a single ts (latest=oldest, limit=1).
        self.mock_entrypoint.install.get_thread_history.assert_any_call(
            channel_id="C9999LINKED",
            thread_ts="1700000000.222222",
            latest="1700000000.222222",
            oldest="1700000000.222222",
            inclusive=True,
            limit=1,
        )

        on_page_context = self.mock_operator.trigger_agent.call_args[1]["on_page_context"]
        assert on_page_context is not None
        assert "User linked a Slack message in <#C9999LINKED>:" in on_page_context
        assert "<@ULINK>: linked body" in on_page_context

    def test_linked_seer_reply_is_labeled_as_own_reply(self) -> None:
        def history(*, channel_id: str, thread_ts: str, **kwargs: object) -> list[dict[str, str]]:
            if channel_id == "C9999LINKED":
                return [{"user": "U0BOT", "text": "earlier answer", "ts": "1700000000.222222"}]
            return []

        self._build_mocks(thread_history_side_effect=history)
        SlackSeerAgentMessageCache.set(
            integration_id=TASK_KWARGS["integration_id"],
            channel_id="C9999LINKED",
            message_ts="1700000000.222222",
            payload={"thread_ts": "1700000000.222222", "run_id": 3},
        )

        self._run(text=f"<@U0BOT> what about <{self.LINKED_PERMALINK}>", thread_ts=None)

        on_page_context = self.mock_operator.trigger_agent.call_args[1]["on_page_context"]
        assert "Sentry (you), earlier reply: earlier answer" in on_page_context

    def test_linked_alert_adds_its_issue_to_referenced_issues(self) -> None:
        group = self.create_group(project=self.project)

        def history(*, channel_id: str, thread_ts: str, **kwargs: object) -> list[dict[str, Any]]:
            if channel_id == "C9999LINKED":
                return [
                    {
                        "user": "U0BOT",
                        "blocks": [
                            {
                                "type": "section",
                                "block_id": f'{{"issue": {group.id}}}',
                                "text": {"type": "mrkdwn", "text": "alert body"},
                            }
                        ],
                        "ts": "1700000000.222222",
                    }
                ]
            return []

        self._build_mocks(thread_history_side_effect=history)

        self._run(text=f"<@U0BOT> what about <{self.LINKED_PERMALINK}>", thread_ts=None)

        on_page_context = self.mock_operator.trigger_agent.call_args[1]["on_page_context"]
        assert on_page_context.startswith("Sentry issues referenced by alerts")
        assert f"issue_id: {group.id}, short_id: {group.qualified_short_id}" in on_page_context
        assert "Sentry alert: alert body" in on_page_context

    def test_threaded_permalink_fetches_only_the_linked_reply(self) -> None:
        """A permalink into a thread reply must NOT pull the whole thread —
        we only ship the single targeted reply to Seer.

        ``conversations.replies`` always returns the parent even when narrowed,
        so we filter client-side.
        """

        def history(*, channel_id: str, thread_ts: str, **kwargs: object) -> list[dict[str, str]]:
            if channel_id == "C9999LINKED" and thread_ts == "1700000000.111111":
                # Slack returned the parent + the requested reply — we should
                # filter to the reply and drop the parent.
                return [
                    {"user": "UPARENT", "text": "parent", "ts": "1700000000.111111"},
                    {"user": "UREPLY", "text": "reply", "ts": "1700000000.222222"},
                ]
            return []

        self._build_mocks(thread_history_side_effect=history)

        url = (
            "https://acme.slack.com/archives/C9999LINKED/p1700000000222222"
            "?thread_ts=1700000000.111111&cid=C9999LINKED"
        )
        self._run(text=f"<@U0BOT> see <{url}>")

        self.mock_entrypoint.install.get_thread_history.assert_any_call(
            channel_id="C9999LINKED",
            thread_ts="1700000000.111111",
            latest="1700000000.222222",
            oldest="1700000000.222222",
            inclusive=True,
            limit=1,
        )
        on_page_context = self.mock_operator.trigger_agent.call_args[1]["on_page_context"]
        assert "User linked a Slack message in <#C9999LINKED>:" in on_page_context
        assert "<@UREPLY>: reply" in on_page_context
        # The thread parent must be filtered out client-side.
        assert "UPARENT" not in on_page_context

    def test_unfurl_attachment_short_circuits_api_call(self) -> None:
        """If the inbound app_mention event already includes the unfurled
        message as an attachment, we use it directly — no Slack API calls."""
        attachments = [
            {
                "is_msg_unfurl": True,
                "from_url": self.LINKED_PERMALINK,
                "channel_id": "C9999LINKED",
                "channel_name": "general",
                "ts": "1700000000.222222",
                "author_id": "ULINK",
                "author_subname": "linker",
                "text": "linked body",
                "fallback": "[date] linker: linked body",
            }
        ]

        self._run(text=f"<@U0BOT> what about <{self.LINKED_PERMALINK}>", attachments=attachments)

        # We did NOT need to call out to Slack to read the linked channel.
        self.mock_entrypoint.install.get_conversations_info.assert_not_called()
        history_calls = self.mock_entrypoint.install.get_thread_history.call_args_list
        assert all(call.kwargs["channel_id"] != "C9999LINKED" for call in history_calls)

        on_page_context = self.mock_operator.trigger_agent.call_args[1]["on_page_context"]
        assert on_page_context is not None
        assert "User linked a Slack message in <#C9999LINKED>:" in on_page_context
        assert "<@ULINK>: linked body" in on_page_context

    def test_unfurl_attachment_with_blocks_preserves_rich_text(self) -> None:
        """Rich-text blocks on the unfurl attachment are preferred over flat text."""
        attachments = [
            {
                "is_msg_unfurl": True,
                "from_url": self.LINKED_PERMALINK,
                "channel_id": "C9999LINKED",
                "ts": "1700000000.222222",
                "author_id": "ULINK",
                "text": "fallback flat text",
                "message_blocks": [
                    {
                        "team": "T0TEAM",
                        "channel": "C9999LINKED",
                        "ts": "1700000000.222222",
                        "message": {
                            "blocks": [
                                {
                                    "type": "rich_text",
                                    "elements": [
                                        {
                                            "type": "rich_text_section",
                                            "elements": [
                                                {"type": "text", "text": "rich body"},
                                            ],
                                        }
                                    ],
                                }
                            ]
                        },
                    }
                ],
            }
        ]

        self._run(text=f"<@U0BOT> what about <{self.LINKED_PERMALINK}>", attachments=attachments)

        on_page_context = self.mock_operator.trigger_agent.call_args[1]["on_page_context"]
        assert on_page_context is not None
        assert "<@ULINK>: rich body" in on_page_context
        assert "fallback flat text" not in on_page_context

    def _alert_unfurl(self, block_id: str) -> list[dict[str, Any]]:
        return [
            {
                "is_msg_unfurl": True,
                "channel_id": "C9999LINKED",
                "ts": "1700000000.222222",
                "author_id": "U0BOT",
                "message_blocks": [
                    {
                        "message": {
                            "blocks": [
                                {
                                    "type": "section",
                                    "block_id": block_id,
                                    "text": {"type": "mrkdwn", "text": "unfurled alert"},
                                }
                            ]
                        }
                    }
                ],
            }
        ]

    def test_alert_unfurl_is_fetched_for_trusted_metadata(self) -> None:
        group = self.create_group(project=self.project)

        def history(*, channel_id: str, thread_ts: str, **kwargs: object) -> list[dict[str, Any]]:
            if channel_id == "C9999LINKED":
                return [
                    {
                        "user": "U0BOT",
                        "blocks": [
                            {
                                "type": "section",
                                "block_id": f'{{"issue": {group.id}}}',
                                "text": {"type": "mrkdwn", "text": "fetched alert"},
                            }
                        ],
                        "ts": "1700000000.222222",
                    }
                ]
            return []

        self._build_mocks(thread_history_side_effect=history)
        # The unfurl's own block_id is never read; only the fetched message's is.
        attachments = self._alert_unfurl('{"issue": 999999}')

        self._run(text=f"<@U0BOT> what about <{self.LINKED_PERMALINK}>", attachments=attachments)

        on_page_context = self.mock_operator.trigger_agent.call_args[1]["on_page_context"]
        assert f"issue_id: {group.id}, short_id: {group.qualified_short_id}" in on_page_context
        assert "Sentry alert: fetched alert" in on_page_context
        assert "unfurled alert" not in on_page_context

    def test_alert_unfurl_in_private_channel_falls_back_to_its_text(self) -> None:
        self._build_mocks(
            conversations_info_side_effect=lambda **_: {"channel": {"is_private": True}}
        )
        attachments = self._alert_unfurl('{"issue": 999999}')

        self._run(text=f"<@U0BOT> what about <{self.LINKED_PERMALINK}>", attachments=attachments)

        on_page_context = self.mock_operator.trigger_agent.call_args[1]["on_page_context"]
        assert "unfurled alert" in on_page_context
        assert "Sentry issues referenced" not in on_page_context

    def test_attachment_for_other_link_falls_through_to_api(self) -> None:
        """When the attachment's (channel_id, ts) doesn't match any link in
        the message, we fall through to the API path."""

        def history(*, channel_id: str, thread_ts: str, **kwargs: object) -> list[dict[str, str]]:
            if channel_id == "C9999LINKED":
                return [{"user": "UFETCH", "text": "fetched body", "ts": "1700000000.222222"}]
            return []

        self._build_mocks(thread_history_side_effect=history)

        # Attachment for a totally different message — must not be used.
        attachments = [
            {
                "is_msg_unfurl": True,
                "channel_id": "C0OTHER",
                "ts": "1700000000.999999",
                "author_id": "UOTHER",
                "text": "irrelevant",
            }
        ]

        self._run(
            text=f"<@U0BOT> what about <{self.LINKED_PERMALINK}>",
            attachments=attachments,
        )

        self.mock_entrypoint.install.get_thread_history.assert_any_call(
            channel_id="C9999LINKED",
            thread_ts="1700000000.222222",
            latest="1700000000.222222",
            oldest="1700000000.222222",
            inclusive=True,
            limit=1,
        )
        on_page_context = self.mock_operator.trigger_agent.call_args[1]["on_page_context"]
        assert "<@UFETCH>: fetched body" in on_page_context
        assert "irrelevant" not in on_page_context

    def test_private_channel_skipped_and_user_notified(self) -> None:
        self._build_mocks(
            conversations_info_side_effect=lambda **_: {"channel": {"is_private": True}}
        )

        self._run(
            text=f"<@U0BOT> what about <{self.LINKED_PERMALINK}>",
            thread_ts=None,
        )

        # We didn't try to fetch the message from a private channel.
        self.mock_entrypoint.install.get_thread_history.assert_not_called()
        assert self.mock_operator.trigger_agent.call_args[1]["on_page_context"] is None

        renderable_text = self.mock_entrypoint.install.send_threaded_ephemeral_message.call_args[1][
            "renderable"
        ]["text"]
        assert "private channels" in renderable_text
        assert "<#C9999LINKED>" in renderable_text

    def test_unresolved_link_yields_no_block_and_sends_ephemeral(self) -> None:
        # get_thread_history returns [] → simulates missing scope or deleted message.
        self._run(
            text=f"<@U0BOT> what about <{self.LINKED_PERMALINK}>",
            thread_ts=None,
        )

        self.mock_entrypoint.install.get_thread_history.assert_called_once_with(
            channel_id="C9999LINKED",
            thread_ts="1700000000.222222",
            latest="1700000000.222222",
            oldest="1700000000.222222",
            inclusive=True,
            limit=1,
        )
        assert self.mock_operator.trigger_agent.call_args[1]["on_page_context"] is None

        self.mock_entrypoint.install.send_threaded_ephemeral_message.assert_called_once()
        call_kwargs = self.mock_entrypoint.install.send_threaded_ephemeral_message.call_args[1]
        assert call_kwargs["channel_id"] == TASK_KWARGS["channel_id"]
        assert call_kwargs["slack_user_id"] == TASK_KWARGS["slack_user_id"]
        renderable_text = call_kwargs["renderable"]["text"]
        assert "<#C9999LINKED>" in renderable_text
        assert "need to be invited" in renderable_text

    def test_partial_resolution_still_sends_ephemeral_for_unresolved(self) -> None:
        def history(*, channel_id: str, thread_ts: str, **kwargs: object) -> list[dict[str, str]]:
            if channel_id == "C0OK":
                return [{"user": "UOK", "text": "ok", "ts": "1700000000.111111"}]
            return []

        self._build_mocks(thread_history_side_effect=history)

        text = (
            "<@U0BOT> "
            "<https://acme.slack.com/archives/C0OK/p1700000000111111> and "
            "<https://acme.slack.com/archives/C0BAD/p1700000000222222>"
        )
        self._run(text=text, thread_ts=None)

        on_page_context = self.mock_operator.trigger_agent.call_args[1]["on_page_context"]
        assert "<@UOK>: ok" in on_page_context

        self.mock_entrypoint.install.send_threaded_ephemeral_message.assert_called_once()
        renderable_text = self.mock_entrypoint.install.send_threaded_ephemeral_message.call_args[1][
            "renderable"
        ]["text"]
        assert "C0BAD" in renderable_text
        assert "C0OK" not in renderable_text

    def test_multiple_unresolved_channels_listed_in_ephemeral(self) -> None:
        text = (
            "<@U0BOT> "
            "<https://acme.slack.com/archives/C0AAA/p1700000000111111> and "
            "<https://acme.slack.com/archives/C0BBB/p1700000000222222>"
        )
        self._run(text=text, thread_ts=None)

        renderable_text = self.mock_entrypoint.install.send_threaded_ephemeral_message.call_args[1][
            "renderable"
        ]["text"]
        assert "C0AAA" in renderable_text
        assert "C0BBB" in renderable_text

    def test_linked_block_precedes_in_thread_context(self) -> None:
        def history(*, channel_id: str, thread_ts: str, **kwargs: object) -> list[dict[str, str]]:
            # Permalink fetch (narrowed by latest/oldest)
            if channel_id == "C9999LINKED":
                return [{"user": "ULINK", "text": "linked body", "ts": "1700000000.222222"}]
            # In-thread context fetch (no latest/oldest)
            if (
                channel_id == "C1234567890"
                and thread_ts == "1234567890.123456"
                and "latest" not in kwargs
            ):
                return [{"user": "UTHREAD", "text": "earlier in thread", "ts": "1234567890.000001"}]
            return []

        self._build_mocks(thread_history_side_effect=history)

        self._run(text=f"<@U0BOT> see <{self.LINKED_PERMALINK}>")

        on_page_context = self.mock_operator.trigger_agent.call_args[1]["on_page_context"]
        assert on_page_context is not None
        linked_idx = on_page_context.index("User linked a Slack message")
        thread_idx = on_page_context.index("<@UTHREAD>")
        assert linked_idx < thread_idx
        assert "<@ULINK>: linked body" in on_page_context
        assert "<@UTHREAD>: earlier in thread" in on_page_context

    def test_other_workspace_link_is_skipped(self) -> None:
        # domain_name is "acme.slack.com"; this link targets "other.slack.com".
        url = "https://other.slack.com/archives/C9999OTHER/p1700000000222222"
        self._run(text=f"<@U0BOT> ignore <{url}>", thread_ts=None)

        self.mock_entrypoint.install.get_thread_history.assert_not_called()
        self.mock_entrypoint.install.send_threaded_ephemeral_message.assert_not_called()
        assert self.mock_operator.trigger_agent.call_args[1]["on_page_context"] is None


class BuildInaccessibleLinksRenderableTest(TestCase):
    def test_single_unresolved_channel(self) -> None:
        renderable = _build_inaccessible_links_renderable(
            unresolved_channel_ids=["C0AAA"],
            private_channel_ids=[],
        )
        assert "need to be invited" in renderable["text"]
        assert "<#C0AAA>" in renderable["text"]

    def test_multiple_unresolved_channels(self) -> None:
        renderable = _build_inaccessible_links_renderable(
            unresolved_channel_ids=["C0AAA", "C0BBB"],
            private_channel_ids=[],
        )
        assert "need to be invited" in renderable["text"]
        assert "<#C0AAA>" in renderable["text"]
        assert "<#C0BBB>" in renderable["text"]

    def test_single_private_channel(self) -> None:
        renderable = _build_inaccessible_links_renderable(
            unresolved_channel_ids=[],
            private_channel_ids=["C0PRIV"],
        )
        assert "private channels" in renderable["text"]
        assert "<#C0PRIV>" in renderable["text"]

    def test_multiple_private_channels(self) -> None:
        renderable = _build_inaccessible_links_renderable(
            unresolved_channel_ids=[],
            private_channel_ids=["C0PRIV1", "C0PRIV2"],
        )
        assert "private channels" in renderable["text"]
        assert "<#C0PRIV1>" in renderable["text"]
        assert "<#C0PRIV2>" in renderable["text"]

    def test_mixed_unresolved_and_private_renders_both_sections(self) -> None:
        renderable = _build_inaccessible_links_renderable(
            unresolved_channel_ids=["C0AAA"],
            private_channel_ids=["C0PRIV"],
        )
        assert "need to be invited" in renderable["text"]
        assert "<#C0AAA>" in renderable["text"]
        assert "private channels" in renderable["text"]
        assert "<#C0PRIV>" in renderable["text"]


REACTION_TASK_KWARGS: dict[str, Any] = {
    "channel_id": "C1234567890",
    "message_ts": "1234567890.654321",
    "reaction": "+1",
    "reactor_slack_user_id": "U1234567890",
}


@override_settings(SENTRY_SELF_HOSTED=False)
class ProcessReactionForSlackTest(TestCase):
    def setUp(self) -> None:
        super().setUp()

        self.integration = self.create_integration(
            organization=self.organization,
            external_id="TXXXXXXX1",
            provider="slack",
            metadata={"access_token": "xoxb-fake-token"},
        )
        self.idp = self.create_identity_provider(integration=self.integration)
        self.identity = self.create_identity(
            user=self.user,
            identity_provider=self.idp,
            external_id=REACTION_TASK_KWARGS["reactor_slack_user_id"],
        )
        self.defaults: dict[str, Any] = {
            **REACTION_TASK_KWARGS,
            "integration_id": self.integration.id,
            "organization_id": self.organization.id,
        }

    @patch("sentry.integrations.slack.sdk_client.SlackSdkClient.chat_postEphemeral")
    @patch("sentry.analytics.record")
    @patch(
        "sentry.seer.entrypoints.slack.tasks.SlackSeerAgentMessageCache.get",
        return_value={"thread_ts": "1234567890.000001", "run_id": 123},
    )
    def test_happy_path(
        self,
        mock_cache_get: MagicMock,
        mock_record: MagicMock,
        mock_chat_ephemeral: MagicMock,
    ) -> None:
        with self.feature(_SEER_SLACK_FEATURES):
            process_reaction_for_slack(**self.defaults)

        assert_any_analytics_event(
            mock_record,
            SlackSeerAgentFeedback(
                organization_id=self.organization.id,
                org_slug=self.organization.slug,
                user_id=self.user.id,
                username=self.user.username,
                feedback_type="positive",
                thread_ts="1234567890.000001",
                run_id=123,
                integration_id=self.integration.id,
            ),
        )

        mock_chat_ephemeral.assert_called_once_with(
            channel="C1234567890",
            blocks=ANY,
            attachments=None,
            text="Feedback received...",
            thread_ts="1234567890.000001",
            user="U1234567890",
        )

    @patch("sentry.integrations.slack.sdk_client.SlackSdkClient.chat_postEphemeral")
    @patch("sentry.analytics.record")
    @patch(
        "sentry.seer.entrypoints.slack.tasks.SlackSeerAgentMessageCache.get",
        return_value={"thread_ts": "1234567890.000001", "run_id": 123},
    )
    def test_thumbs_down_records_negative(
        self,
        mock_cache_get: MagicMock,
        mock_record: MagicMock,
        mock_chat_ephemeral: MagicMock,
    ) -> None:
        with self.feature(_SEER_SLACK_FEATURES):
            process_reaction_for_slack(**{**self.defaults, "reaction": "-1::skin-tone-5"})

        assert_any_analytics_event(
            mock_record,
            SlackSeerAgentFeedback(
                organization_id=self.organization.id,
                org_slug=self.organization.slug,
                user_id=self.user.id,
                username=self.user.username,
                feedback_type="negative",
                thread_ts="1234567890.000001",
                run_id=123,
                integration_id=self.integration.id,
            ),
        )

    @patch("sentry.seer.entrypoints.slack.tasks.SlackSeerAgentMessageCache.get", return_value=None)
    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    @patch("sentry.analytics.record")
    def test_thread_not_found_records_halt(
        self,
        mock_record: MagicMock,
        mock_lifecycle_record: MagicMock,
        mock_cache_get: MagicMock,
    ) -> None:
        with self.feature(_SEER_SLACK_FEATURES):
            process_reaction_for_slack(**self.defaults)

        assert_not_analytics_event(mock_record, SlackSeerAgentFeedback)
        assert_halt_metric(mock_lifecycle_record, ProcessReactionHaltReason.THREAD_NOT_FOUND)

    @patch(
        "sentry.seer.entrypoints.slack.tasks.SlackSeerAgentMessageCache.get",
        return_value={"thread_ts": "1234567890.000001", "run_id": 123},
    )
    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    @patch("sentry.analytics.record")
    def test_unlinked_identity_records_halt(
        self,
        mock_record: MagicMock,
        mock_lifecycle_record: MagicMock,
        mock_cache_get: MagicMock,
    ) -> None:
        with self.feature(_SEER_SLACK_FEATURES):
            process_reaction_for_slack(**{**self.defaults, "reactor_slack_user_id": "UXXXXXXX2"})

        mock_cache_get.assert_called()
        assert_not_analytics_event(mock_record, SlackSeerAgentFeedback)
        assert_halt_metric(mock_lifecycle_record, ProcessReactionHaltReason.IDENTITY_NOT_LINKED)

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    @patch("sentry.analytics.record")
    @override_settings(SENTRY_SELF_HOSTED=True)
    def test_no_agent_access_records_halt(
        self,
        mock_record: MagicMock,
        mock_lifecycle_record: MagicMock,
    ) -> None:
        process_reaction_for_slack(**self.defaults)

        assert_not_analytics_event(mock_record, SlackSeerAgentFeedback)
        assert_halt_metric(mock_lifecycle_record, ProcessReactionHaltReason.NO_AGENT_ACCESS)

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    @patch("sentry.analytics.record")
    def test_unsupported_reaction_records_halt(
        self,
        mock_record: MagicMock,
        mock_lifecycle_record: MagicMock,
    ) -> None:
        process_reaction_for_slack(**{**self.defaults, "reaction": "heart"})

        assert_not_analytics_event(mock_record, SlackSeerAgentFeedback)
        assert_halt_metric(mock_lifecycle_record, ProcessReactionHaltReason.UNSUPPORTED_REACTION)

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    @patch("sentry.analytics.record")
    def test_org_not_found_records_failure(
        self,
        mock_record: MagicMock,
        mock_lifecycle_record: MagicMock,
    ) -> None:
        process_reaction_for_slack(**{**self.defaults, "organization_id": -1})

        assert_not_analytics_event(mock_record, SlackSeerAgentFeedback)
        assert_failure_metric(mock_lifecycle_record, ProcessReactionFailureReason.ORG_NOT_FOUND)
