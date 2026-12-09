import uuid
from typing import Any
from unittest.mock import ANY, MagicMock, Mock, patch

import pytest
from django.test import override_settings
from sentry_protos.billing.v1.common.v1.seer_billing_feature_pb2 import (
    SEER_BILLING_FEATURE_AUTOFIX_AGENTIC_TRIAGE,
)
from sentry_protos.billing.v1.services.seer_feature_billing.v1.endpoint_check_seer_credits_pb2 import (
    CheckSeerCreditsResponse,
)

from sentry.analytics.events.seer_scm_connect_events import (
    SeerScmConnectResolvedEvent,
    SeerScmConnectShownEvent,
)
from sentry.notebooks.models.notebook import WorkflowEvidenceScope
from sentry.seer.agent.client_models import (
    MemoryBlock,
    Message,
    PendingUserInput,
    RepoPRState,
    SeerRunState,
    Usage,
    UsageAccumulator,
)
from sentry.seer.agent.client_utils import snapshot_to_markdown
from sentry.seer.agent.model_selection import (
    ModelSelection,
    get_last_chat_model_selection,
    set_last_chat_model_selection,
)
from sentry.seer.autofix.feature.models import SINGLE_RUN_FEATURE_ID
from sentry.seer.autofix.prompt_redaction import AUTOFIX_PROMPT_PLACEHOLDER
from sentry.seer.endpoints.organization_seer_agent_chat import SeerAgentChatSerializer
from sentry.seer.entrypoints.slack.analytics import SlackSeerAgentConversation
from sentry.seer.entrypoints.slack.investigation import announce_investigation
from sentry.seer.entrypoints.slack.tasks import process_mention_for_slack
from sentry.seer.models import SeerApiError
from sentry.seer.models.run import SeerAgentRun, SeerRun, SeerRunMirrorStatus, SeerRunType
from sentry.service_accounts.models import ServiceAccountToken
from sentry.service_accounts.tokens import generate_token as generate_service_account_token
from sentry.service_accounts.tokens import stored_token_fields
from sentry.silo.base import SiloMode
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.analytics import assert_analytics_events
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.helpers.options import override_options
from sentry.testutils.helpers.seer_chat_models import (
    CHAT_MODEL_OPTIONS,
    DEFAULT_CHAT_MODEL_SELECTION,
    PICK_MODEL_FEATURES,
)
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import assume_test_silo_mode
from sentry.utils import json
from sentry.utils.security.orgauthtoken_token import generate_token, hash_token
from tests.sentry.integrations.slack.utils.test_mock_slack_response import mock_slack_response

DENIAL_REASON_CASES = [
    (CheckSeerCreditsResponse.DENIAL_REASON_NOT_ENOUGH_CREDITS, "not_enough_credits"),
    (CheckSeerCreditsResponse.DENIAL_REASON_DAILY_CAP_EXCEEDED, "daily_cap_exceeded"),
    (CheckSeerCreditsResponse.DENIAL_REASON_UNSPECIFIED, None),
]


@with_feature("organizations:seer-explorer")
@override_settings(SENTRY_SELF_HOSTED=False)
class OrganizationSeerAgentChatEndpointTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.organization.flags.allow_joinleave = True
        self.organization.save()
        self.login_as(user=self.user)
        self.url = f"/api/0/organizations/{self.organization.slug}/seer/explorer-chat/"
        self.enterContext(override_options(CHAT_MODEL_OPTIONS))

    def test_get_without_run_id_returns_null_session(self) -> None:
        response = self.client.get(self.url)

        assert response.status_code == 404
        assert response.data == {"session": None}

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_get_with_run_id_calls_client(self, mock_client_class: MagicMock) -> None:
        # Mock client response
        mock_state = SeerRunState(
            run_id=123,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
        )
        mock_client = MagicMock()
        mock_client.get_run.return_value = mock_state
        mock_client_class.return_value = mock_client

        response = self.client.get(f"{self.url}123/")

        assert response.status_code == 200
        assert response.data["session"]["run_id"] == 123
        assert response.data["session"]["status"] == "completed"
        # No mirror row exists for this numeric run id, so there's no UUID to surface.
        assert response.data["sentry_run_id"] is None
        mock_client.get_run.assert_called_once_with(run_id=123)

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_get_reports_single_run_feature_id_and_billing_feature(
        self, mock_client_class: MagicMock
    ) -> None:
        mock_client_class.return_value.get_run.return_value = SeerRunState(
            run_id=123,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
            metadata={"feature_id": "autofix_single_run"},
            billing_feature=SEER_BILLING_FEATURE_AUTOFIX_AGENTIC_TRIAGE,
        )

        response = self.client.get(f"{self.url}123/")

        assert response.status_code == 200
        assert response.data["feature_id"] == "autofix_single_run"
        assert response.data["billing_feature"] == SEER_BILLING_FEATURE_AUTOFIX_AGENTIC_TRIAGE

    def _step_prompt_state(self) -> SeerRunState:
        return SeerRunState(
            run_id=123,
            blocks=[
                MemoryBlock(
                    id="b0",
                    message=Message(
                        role="user",
                        content="Analyze issue ABC-1 ...",
                        metadata={"step": "root_cause"},
                    ),
                    timestamp="2024-01-01T00:00:00Z",
                )
            ],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
        )

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_get_hides_the_autofix_prompt_from_customers(
        self, mock_client_class: MagicMock
    ) -> None:
        mock_client_class.return_value.get_run.return_value = self._step_prompt_state()

        response = self.client.get(f"{self.url}123/")

        assert response.status_code == 200, response.data
        content = response.data["session"]["blocks"][0]["message"]["content"]
        assert content == AUTOFIX_PROMPT_PLACEHOLDER

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_get_shows_the_autofix_prompt_to_superusers(self, mock_client_class: MagicMock) -> None:
        mock_client_class.return_value.get_run.return_value = self._step_prompt_state()
        superuser = self.create_user(is_superuser=True)
        self.create_member(organization=self.organization, user=superuser, role="owner")
        self.login_as(user=superuser, superuser=True)

        response = self.client.get(f"{self.url}123/")

        assert response.status_code == 200, response.data
        content = response.data["session"]["blocks"][0]["message"]["content"]
        assert content == "Analyze issue ABC-1 ..."

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_get_reports_no_feature_id_for_other_runs(self, mock_client_class: MagicMock) -> None:
        mock_client_class.return_value.get_run.return_value = SeerRunState(
            run_id=123, blocks=[], status="completed", updated_at="2024-01-01T00:00:00Z"
        )

        response = self.client.get(f"{self.url}123/")

        assert response.data["feature_id"] is None

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_get_includes_failure_reason(self, mock_client_class: MagicMock) -> None:
        mock_client = MagicMock()
        mock_client.get_run.return_value = SeerRunState(
            run_id=123,
            blocks=[],
            status="error",
            updated_at="2024-01-01T00:00:00Z",
            failure_reason="provider_unavailable",
        )
        mock_client_class.return_value = mock_client

        response = self.client.get(f"{self.url}123/")

        assert response.status_code == 200
        assert response.data["session"]["failure_reason"] == "provider_unavailable"

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_get_includes_input_revision(self, mock_client_class: MagicMock) -> None:
        seer_session = {
            "run_id": 123,
            "blocks": [],
            "status": "error",
            "updated_at": "2024-01-01T00:00:00Z",
        }
        for fields, expected in (
            ({"input_revision": 2}, 2),
            ({"input_revision": 0}, 0),
            ({}, None),
        ):
            with self.subTest(expected=expected):
                mock_client_class.return_value.get_run.return_value = SeerRunState.parse_obj(
                    {**seer_session, **fields}
                )

                response = self.client.get(f"{self.url}123/")

                assert response.status_code == 200
                assert response.json()["session"]["input_revision"] == expected

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_get_includes_credit_denial_reason(self, mock_client_class: MagicMock) -> None:
        mock_client_class.return_value.get_run.return_value = SeerRunState(
            run_id=123,
            blocks=[],
            status="error",
            updated_at="2024-01-01T00:00:00Z",
            failure_reason="out_of_credits",
            credit_denial_reason="daily_cap_exceeded",
            repo_pr_states={
                "owner/repo": RepoPRState(
                    repo_name="owner/repo", credit_denial_reason="not_enough_credits"
                )
            },
        )

        response = self.client.get(f"{self.url}123/")

        assert response.status_code == 200
        session = response.data["session"]
        assert session["credit_denial_reason"] == "daily_cap_exceeded"
        assert session["repo_pr_states"]["owner/repo"]["credit_denial_reason"] == (
            "not_enough_credits"
        )

    @with_feature("organizations:token-billed-seer-enabled")
    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_get_includes_model_selection(self, mock_client_class: MagicMock) -> None:
        mock_client_class.return_value.get_run.return_value = SeerRunState.parse_obj(
            {
                "run_id": 123,
                "blocks": [],
                "status": "completed",
                "updated_at": "2024-01-01T00:00:00Z",
                "model_selection": {"model": "opus-5.5", "reasoning_effort": "high"},
            }
        )

        response = self.client.get(f"{self.url}123/")

        assert response.status_code == 200
        assert response.data["session"]["model_selection"] == {
            "model": "opus-5.5",
            "reasoning_effort": "high",
        }

    @with_feature("organizations:token-billed-seer-enabled")
    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_get_marks_a_chat_run(self, mock_client_class: MagicMock) -> None:
        run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        self.create_seer_agent_run(run=run, source="")
        mock_client_class.return_value.get_run.return_value = SeerRunState(
            run_id=123, blocks=[], status="completed", updated_at="2024-01-01T00:00:00Z"
        )

        response = self.client.get(f"{self.url}123/")

        assert response.status_code == 200
        assert response.data["is_chat"] is True

    @with_feature("organizations:token-billed-seer-enabled")
    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_get_marks_an_investigation_as_not_a_chat(self, mock_client_class: MagicMock) -> None:
        run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        self.create_seer_agent_run(run=run, source="night_shift")
        mock_client_class.return_value.get_run.return_value = SeerRunState(
            run_id=123, blocks=[], status="completed", updated_at="2024-01-01T00:00:00Z"
        )

        response = self.client.get(f"{self.url}123/")

        assert response.status_code == 200
        assert response.data["is_chat"] is False

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_get_omits_model_fields_without_token_billing(
        self, mock_client_class: MagicMock
    ) -> None:
        run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        self.create_seer_agent_run(run=run, source="")
        mock_client_class.return_value.get_run.return_value = SeerRunState.parse_obj(
            {
                "run_id": 123,
                "blocks": [],
                "status": "completed",
                "updated_at": "2024-01-01T00:00:00Z",
                "model_selection": {"model": "opus-5.5", "reasoning_effort": "high"},
            }
        )

        response = self.client.get(f"{self.url}123/")

        assert response.status_code == 200
        assert "is_chat" not in response.data
        assert "model_selection" not in response.data["session"]
        assert response.data["session"]["status"] == "completed"

    @with_feature("organizations:token-billed-seer-enabled")
    @override_options({"seer.chat.models": [], "seer.chat.default-selection": {}})
    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_get_omits_model_fields_without_models(self, mock_client_class: MagicMock) -> None:
        run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        self.create_seer_agent_run(run=run, source="")
        mock_client_class.return_value.get_run.return_value = SeerRunState.parse_obj(
            {
                "run_id": 123,
                "blocks": [],
                "status": "completed",
                "updated_at": "2024-01-01T00:00:00Z",
                "model_selection": {"model": "opus-5.5", "reasoning_effort": "high"},
            }
        )

        response = self.client.get(f"{self.url}123/")

        assert response.status_code == 200
        assert "is_chat" not in response.data
        assert "model_selection" not in response.data["session"]

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_get_excludes_private_fields(self, mock_client_class: MagicMock) -> None:
        mock_state = SeerRunState(
            run_id=123,
            blocks=[
                MemoryBlock(
                    id="b1",
                    message=Message(role="assistant", content="hello"),
                    timestamp="2024-01-01T00:00:00Z",
                ),
            ],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
            usage=UsageAccumulator(
                usages=[Usage(dollar_cost=0.42, model="claude", total_tokens=1000)]
            ),
            metadata={"internal": "data"},
        )
        mock_client = MagicMock()
        mock_client.get_run.return_value = mock_state
        mock_client_class.return_value = mock_client

        response = self.client.get(f"{self.url}123/")

        assert response.status_code == 200
        session = response.data["session"]
        assert "usage" not in session
        assert "metadata" not in session
        assert "coding_agents" not in session
        assert session["blocks"][0]["id"] == "b1"
        assert session["blocks"][0]["message"]["content"] == "hello"

    def test_post_without_query_returns_400(self) -> None:
        data: dict[str, Any] = {}
        response = self.client.post(self.url, data, format="json")

        assert response.status_code == 400

    def test_post_with_empty_query_returns_400(self) -> None:
        data = {"query": ""}
        response = self.client.post(self.url, data, format="json")

        assert response.status_code == 400

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_selects_code_mode_only(self, mock_client_class: MagicMock) -> None:
        mock_client = MagicMock()
        mock_client.start_run.return_value = MagicMock(seer_run_state_id=456, uuid=uuid.uuid4())
        mock_client_class.return_value = mock_client

        response = self.client.post(self.url, {"query": "hi"}, format="json")

        assert response.status_code == 200
        assert mock_client_class.call_args.kwargs["enable_code_mode_tools"] == "only"

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_frontend_override_turns_code_mode_off(self, mock_client_class: MagicMock) -> None:
        mock_client = MagicMock()
        mock_client.start_run.return_value = MagicMock(seer_run_state_id=456, uuid=uuid.uuid4())
        mock_client_class.return_value = mock_client

        response = self.client.post(
            self.url, {"query": "hi", "override_code_mode_enable": "off"}, format="json"
        )

        assert response.status_code == 200
        assert mock_client_class.call_args.kwargs["enable_code_mode_tools"] == "off"

    @with_feature("organizations:ask-seer-create-pr")
    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_create_pr_flag_enables_pr_tools(self, mock_client_class: MagicMock) -> None:
        self.organization.update_option("sentry:enable_seer_coding", True)
        mock_client = MagicMock()
        mock_client.start_run.return_value = MagicMock(seer_run_state_id=456, uuid=uuid.uuid4())
        mock_client_class.return_value = mock_client

        response = self.client.post(self.url, {"query": "hi"}, format="json")

        assert response.status_code == 200
        assert mock_client_class.call_args.kwargs["enable_coding"] is True
        assert mock_client_class.call_args.kwargs["enable_write_pull_request"] is True

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_requests_investigation_tools(self, mock_client_class: MagicMock) -> None:
        mock_client = MagicMock()
        mock_client.start_run.return_value = MagicMock(seer_run_state_id=456, uuid=uuid.uuid4())
        mock_client_class.return_value = mock_client

        response = self.client.post(self.url, {"query": "hi"}, format="json")

        assert response.status_code == 200
        # The client applies the investigations feature and open-membership gate.
        assert mock_client_class.call_args.kwargs["enable_investigation_tools"] is True

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_requests_inbox_tools(self, mock_client_class: MagicMock) -> None:
        mock_client = MagicMock()
        mock_client.start_run.return_value = MagicMock(seer_run_state_id=456, uuid=uuid.uuid4())
        mock_client_class.return_value = mock_client

        response = self.client.post(self.url, {"query": "hi"}, format="json")

        assert response.status_code == 200
        # The client applies the universal-inbox feature gate.
        assert mock_client_class.call_args.kwargs["enable_inbox_tools"] is True

    @with_feature("organizations:ask-seer-scm-connect-prompt")
    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_scm_connect_prompt_with_flag(self, mock_client_class: MagicMock) -> None:
        mock_client = MagicMock()
        mock_client.start_run.return_value = MagicMock(seer_run_state_id=456, uuid=uuid.uuid4())
        mock_client_class.return_value = mock_client

        response = self.client.post(self.url, {"query": "hi"}, format="json")

        assert response.status_code == 200
        assert mock_client_class.call_args.kwargs["enable_scm_connect_prompt"] is True

    @with_feature("organizations:ask-seer-scm-connect-prompt")
    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_scm_connect_prompt_for_members(self, mock_client_class: MagicMock) -> None:
        mock_client = MagicMock()
        mock_client.start_run.return_value = MagicMock(seer_run_state_id=456, uuid=uuid.uuid4())
        mock_client_class.return_value = mock_client
        member = self.create_user()
        self.create_member(user=member, organization=self.organization, role="member")
        self.login_as(member)

        response = self.client.post(self.url, {"query": "hi"}, format="json")

        assert response.status_code == 200
        assert mock_client_class.call_args.kwargs["enable_scm_connect_prompt"] is True

    @with_feature("organizations:ask-seer-scm-connect-prompt")
    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_scm_connect_prompt_refuses_org_ci_user_token(
        self, mock_client_class: MagicMock
    ) -> None:
        token = self.create_user_auth_token(user=self.user, scope_list=["org:ci"])

        response = self.client.post(
            self.url,
            {"query": "hi"},
            format="json",
            HTTP_AUTHORIZATION=f"Bearer {token.token}",
        )

        assert response.status_code == 403
        mock_client_class.assert_not_called()

    @with_feature("organizations:ask-seer-scm-connect-prompt")
    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_scm_connect_prompt_refuses_org_ci_org_auth_token(
        self, mock_client_class: MagicMock
    ) -> None:
        token = generate_token(self.organization.slug, "")
        self.create_org_auth_token(
            name="org-auth-token",
            token_hashed=hash_token(token),
            organization_id=self.organization.id,
            scope_list=["org:ci"],
        )

        response = self.client.post(
            self.url,
            {"query": "hi"},
            format="json",
            HTTP_AUTHORIZATION=f"Bearer {token}",
        )

        assert response.status_code == 403
        mock_client_class.assert_not_called()

    @with_feature("organizations:ask-seer-create-pr")
    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_create_pr_flag_respects_seer_coding_option(self, mock_client_class: MagicMock) -> None:
        self.organization.update_option("sentry:enable_seer_coding", False)
        mock_client = MagicMock()
        mock_client.start_run.return_value = MagicMock(seer_run_state_id=456, uuid=uuid.uuid4())
        mock_client_class.return_value = mock_client

        response = self.client.post(self.url, {"query": "hi"}, format="json")

        assert response.status_code == 200
        assert mock_client_class.call_args.kwargs["enable_coding"] is False

    @with_feature("organizations:ask-seer-create-pr")
    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_create_pr_flag_enables_coding_when_option_unset(
        self, mock_client_class: MagicMock
    ) -> None:
        mock_client = MagicMock()
        mock_client.start_run.return_value = MagicMock(seer_run_state_id=456, uuid=uuid.uuid4())
        mock_client_class.return_value = mock_client

        response = self.client.post(self.url, {"query": "hi"}, format="json")

        assert response.status_code == 200
        assert mock_client_class.call_args.kwargs["enable_coding"] is True

    @patch("sentry.seer.endpoints.utils.sentry_sdk.metrics.count")
    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_post_new_conversation_calls_client(
        self, mock_client_class: MagicMock, mock_count: MagicMock
    ) -> None:
        run_uuid = uuid.uuid4()
        mock_client = MagicMock()
        mock_client.start_run.return_value = MagicMock(seer_run_state_id=456, uuid=run_uuid)
        mock_client_class.return_value = mock_client

        data = {"query": "What is this error about?"}
        response = self.client.post(self.url, data, format="json")

        assert response.status_code == 200
        assert response.data == {"run_id": 456, "sentry_run_id": str(run_uuid)}
        assert not any(
            c.args[0] == "seer.run.manual_continuation" for c in mock_count.call_args_list
        )
        mock_client_class.assert_called_once_with(
            self.organization,
            ANY,
            is_interactive=True,
            enable_coding=False,
            enable_write_pull_request=False,
            enable_code_mode_tools="only",
            enable_investigation_tools=True,
            enable_inbox_tools=True,
            enable_scm_connect_prompt=False,
            reasoning_effort="medium",
        )
        mock_client.start_run.assert_called_once_with(
            prompt="What is this error about?",
            prompt_metadata=None,
            on_page_context=None,
            page_name=None,
            page_location=None,
            sent_at=None,
            ui_tools=None,
            override_ce_enable=True,
            metadata=None,
            request=ANY,
            enable_turn_queue=False,
            model_selection=None,
        )

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_post_new_conversation_records_referrer(self, mock_client_class: MagicMock) -> None:
        mock_client = MagicMock()
        mock_client.start_run.return_value = MagicMock(seer_run_state_id=456, uuid=uuid.uuid4())
        mock_client_class.return_value = mock_client

        response = self.client.post(
            self.url, {"query": "dsn", "referrer": "autofix.ask_seer"}, format="json"
        )

        assert response.status_code == 200
        assert mock_client.start_run.call_args.kwargs["metadata"] == {
            "referrer": "autofix.ask_seer"
        }

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_post_new_conversation_drops_malformed_referrer(
        self, mock_client_class: MagicMock
    ) -> None:
        mock_client = MagicMock()
        mock_client.start_run.return_value = MagicMock(seer_run_state_id=456, uuid=uuid.uuid4())
        mock_client_class.return_value = mock_client

        response = self.client.post(
            self.url, {"query": "dsn", "referrer": "Command Palette!"}, format="json"
        )

        assert response.status_code == 200
        assert mock_client.start_run.call_args.kwargs["metadata"] is None

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_post_forwards_page_location(self, mock_client_class: MagicMock) -> None:
        mock_client = MagicMock()
        mock_client.start_run.return_value = MagicMock(seer_run_state_id=456, uuid=uuid.uuid4())
        mock_client_class.return_value = mock_client

        page_location = {
            "url": "https://sentry.io/issues/42/?statsPeriod=14d",
            "name": "/issues/:groupId/",
            "params": {"groupId": "42"},
            "query": {"statsPeriod": "14d"},
        }
        response = self.client.post(
            self.url,
            {"query": "Why is this failing?", "page_location": page_location},
            format="json",
        )

        assert response.status_code == 200
        assert mock_client.start_run.call_args.kwargs["page_location"] == page_location

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_post_forwards_sent_at(self, mock_client_class: MagicMock) -> None:
        mock_client = MagicMock()
        mock_client.start_run.return_value = MagicMock(seer_run_state_id=1, uuid=uuid.uuid4())
        mock_client_class.return_value = mock_client

        sent_at = ["2026-08-11T10:30:00-07:00[America/Los_Angeles]", "2026-08-11T17:30:00Z"]
        response = self.client.post(
            self.url,
            {"query": "when did this start?", "sent_at": sent_at},
            format="json",
        )

        assert response.status_code == 200
        assert mock_client.start_run.call_args.kwargs["sent_at"] == sent_at

    @with_feature("organizations:seer-explorer-chat-prompts")
    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_post_chat_prompt_is_stored_and_appended_to_page_context(
        self, mock_client_class: MagicMock
    ) -> None:
        mock_client = MagicMock()
        mock_client.start_run.return_value = MagicMock(seer_run_state_id=1, uuid=uuid.uuid4())
        mock_client_class.return_value = mock_client

        snapshot = {"version": 1, "nodes": [{"nodeType": "dashboard", "data": {"title": "Web"}}]}
        chat_prompt_context = json.dumps({"title": "p95 latency", "display": "line"})
        response = self.client.post(
            self.url,
            {
                "query": "why did it jump?",
                "on_page_context": json.dumps(snapshot),
                "chat_prompt": "What would you like to know about this widget?",
                "chat_prompt_context": chat_prompt_context,
            },
            format="json",
        )

        assert response.status_code == 200
        kwargs = mock_client.start_run.call_args.kwargs
        assert kwargs["prompt"] == "why did it jump?"
        assert kwargs["prompt_metadata"] == {
            "chat_prompt": "What would you like to know about this widget?",
            "chat_prompt_context": chat_prompt_context,
        }
        assert kwargs["on_page_context"] == (
            snapshot_to_markdown(snapshot)
            + "\n\n## Chat Prompt\n"
            + "The user was shown this question in the UI and is replying to it:\n"
            + "> What would you like to know about this widget?\n"
            + "### Chat prompt context\n"
            + '- **title**: "p95 latency"\n'
            + '- **display**: "line"'
        )

    @with_feature("organizations:seer-explorer-chat-prompts")
    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_post_chat_prompt_continues_run_without_page_context(
        self, mock_client_class: MagicMock
    ) -> None:
        run = self.create_seer_run(
            organization=self.organization, seer_run_state_id=789, user_id=self.user.id
        )
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client

        response = self.client.post(
            f"{self.url}{run.seer_run_state_id}/",
            {"query": "the second one", "chat_prompt": "Which step should I rethink?"},
            format="json",
        )

        assert response.status_code == 200
        kwargs = mock_client.continue_run.call_args.kwargs
        assert kwargs["prompt_metadata"] == {"chat_prompt": "Which step should I rethink?"}
        assert kwargs["on_page_context"] == (
            "## Chat Prompt\n"
            "The user was shown this question in the UI and is replying to it:\n"
            "> Which step should I rethink?"
        )

    @with_feature(["organizations:seer-explorer-chat-prompts", "organizations:investigations"])
    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_completed_investigation_uses_saved_context_in_open_chat(
        self, mock_client_class: MagicMock
    ) -> None:
        notebook = self.create_notebook(
            organization=self.organization,
            summary="Saved headline",
            summary_description="Saved detailed findings.",
            workflow_evidence_scope=WorkflowEvidenceScope.ORGANIZATION,
        )
        workflow = self.create_workflow_run(self.organization, self.user, status="succeeded")
        self.create_notebook_workflow_run(notebook, workflow)
        conversation = self.create_seer_run(
            organization=self.organization, seer_run_state_id=789, user_id=self.user.id
        )
        stale_node = {
            "nodeType": "investigation",
            "data": {"id": str(notebook.id), "summary": "Stale browser headline"},
        }

        response = self.client.post(
            f"{self.url}{conversation.seer_run_state_id}/",
            {
                "query": "What did we find?",
                "investigation_id": str(notebook.id),
                "on_page_context": json.dumps(
                    {"nodes": [stale_node, {"nodeType": "dashboard", "data": {"title": "Web"}}]}
                ),
                "chat_prompt": "What would you like to know?",
                "chat_prompt_context": json.dumps(stale_node),
            },
            format="json",
        )

        assert response.status_code == 200
        kwargs = mock_client_class.return_value.continue_run.call_args.kwargs
        context = kwargs["on_page_context"]
        assert "Saved headline" in context
        assert "Saved detailed findings." in context
        assert "Stale browser headline" not in context
        assert '# Dashboard\n- **title**: "Web"' in context
        assert "> What would you like to know?" in context
        assert context.count("# Investigation") == 1
        assert kwargs["prompt_metadata"] == {
            "chat_prompt": "What would you like to know?",
            "chat_prompt_investigation_id": str(notebook.id),
        }

    @with_feature(["organizations:seer-explorer-chat-prompts", "organizations:investigations"])
    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_post_rejects_investigation_from_another_organization(
        self, mock_client_class: MagicMock
    ) -> None:
        notebook = self.create_notebook(
            organization=self.create_organization(), summary_description="Another org's report"
        )

        response = self.client.post(
            self.url,
            {
                "query": "What did we find?",
                "investigation_id": str(notebook.id),
                "chat_prompt": "What would you like to know?",
            },
            format="json",
        )

        assert response.status_code == 404
        mock_client_class.assert_not_called()

    @with_feature(
        [
            "organizations:seer-explorer-chat-prompts",
            "organizations:investigations",
            "organizations:investigations-first-class-slack",
        ]
    )
    @patch(
        "sentry.integrations.slack.integration.SlackIntegration.get_thread_history",
        return_value=[{"user": "U_SENDER", "text": "A Slack-only reply"}],
    )
    @patch("sentry.seer.entrypoints.slack.tasks.SeerAgentOperator")
    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_web_and_slack_send_the_same_investigation_context_after_recheck(
        self, mock_client_class: MagicMock, mock_operator: MagicMock, mock_thread_history: MagicMock
    ) -> None:
        notebook = self.create_notebook(
            organization=self.organization,
            title="Checkout latency",
            summary="The initial regression",
            summary_description="The first run found a slow query.",
            workflow_evidence_scope=WorkflowEvidenceScope.ORGANIZATION,
        )
        first_run = self.create_workflow_run(self.organization, self.user, status="succeeded")
        self.create_notebook_workflow_run(notebook, first_run)
        self.create_notebook_block(notebook, content="Checkout latency by release")
        integration = self.create_integration(
            organization=self.organization,
            external_id="T_WORKSPACE",
            provider="slack_staging",
            metadata={"access_token": "xoxb-test"},
        )
        self.create_identity(
            user=self.user,
            identity_provider=self.create_identity_provider(integration=integration),
            external_id="U_SENDER",
        )
        channel_id, thread_ts = "C_CHANNEL", "1712345678.111111"
        with mock_slack_response("chat_postMessage", body={"ok": True, "ts": thread_ts}):
            announce_investigation(
                investigation=notebook,
                headline=notebook.title,
                summary=notebook.summary,
                workflow_run_id=str(first_run.uuid),
                integration_id=integration.id,
                channel_id=channel_id,
            )

        mock_client = mock_client_class.return_value
        mock_client.start_run.return_value = MagicMock(seer_run_state_id=1, uuid=uuid.uuid4())
        slack_agent = mock_operator.return_value
        slack_agent.trigger_agent.return_value = None
        prompt = "What should I check first?"

        def assert_shared_context(run_id: uuid.UUID, description: str) -> None:
            response = self.client.post(
                self.url,
                {
                    "query": prompt,
                    "investigation_id": str(notebook.id),
                    "chat_prompt": "What would you like to know about this investigation?",
                },
                format="json",
            )
            assert response.status_code == 200
            web_context = mock_client.start_run.call_args.kwargs["on_page_context"]

            process_mention_for_slack(
                organization_id=self.organization.id,
                integration_id=integration.id,
                channel_id=channel_id,
                thread_ts=thread_ts,
                ts="1712345680.111111",
                text=f"<@U_BOT> {prompt}",
                slack_user_id="U_SENDER",
                bot_user_id="U_BOT",
                conversation_type=SlackSeerAgentConversation.APP_MENTION,
            )
            slack_context = slack_agent.trigger_agent.call_args.kwargs["on_page_context"]
            saved_context, slack_history = slack_context.split("\n\n", 1)
            assert web_context.endswith(saved_context)
            assert "> What would you like to know about this investigation?" in web_context
            assert slack_history == "<@U_SENDER>: A Slack-only reply"
            assert description in saved_context
            assert "Checkout latency by release" in saved_context
            assert f'- **runId**: "{run_id}"' in saved_context

        assert_shared_context(first_run.uuid, "The first run found a slow query.")

        recheck = self.create_workflow_run(self.organization, self.user, status="succeeded")
        self.create_notebook_workflow_run(notebook, recheck)
        notebook.update(
            summary="The recheck found another bottleneck",
            summary_description="The recheck found an upstream timeout.",
            version=notebook.version + 1,
        )

        assert_shared_context(recheck.uuid, "The recheck found an upstream timeout.")

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_post_rejects_oversized_sent_at(self, mock_client_class: MagicMock) -> None:
        """Unparsed passthrough values are bounded at the edge."""
        mock_client = MagicMock()
        mock_client.start_run.return_value = MagicMock(seer_run_state_id=1, uuid=uuid.uuid4())
        mock_client_class.return_value = mock_client

        response = self.client.post(
            self.url, {"query": "hi", "sent_at": ["x" * 200]}, format="json"
        )

        assert response.status_code == 400

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_post_new_conversation_coding_requires_create_pr_flag(
        self, mock_client_class: MagicMock
    ) -> None:
        self.organization.update_option("sentry:enable_seer_coding", True)
        mock_client = MagicMock()
        mock_client.start_run.return_value = MagicMock(seer_run_state_id=456)
        mock_client_class.return_value = mock_client

        response = self.client.post(self.url, {"query": "What is this error about?"}, format="json")

        assert response.status_code == 200
        assert mock_client_class.call_args.kwargs["enable_coding"] is False

    @patch("sentry.seer.endpoints.utils.sentry_sdk.metrics.count")
    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_post_continue_conversation_calls_client(
        self, mock_client_class: MagicMock, mock_count: MagicMock
    ) -> None:
        run = self.create_seer_run(
            organization=self.organization, seer_run_state_id=789, user_id=self.user.id
        )
        mock_client = MagicMock()
        mock_client.continue_run.return_value = 789
        mock_client_class.return_value = mock_client

        data = {
            "query": "Follow up question",
            "insert_index": 2,
            "retry_input_revision": None,
        }
        response = self.client.post(f"{self.url}{run.seer_run_state_id}/", data, format="json")

        assert response.status_code == 200
        assert response.data == {"run_id": 789, "sentry_run_id": str(run.uuid)}
        mock_count.assert_any_call(
            "seer.run.manual_continuation",
            1,
            attributes={"org_id": str(self.organization.id), "run_id": "789"},
        )
        mock_client_class.assert_called_once_with(
            self.organization,
            ANY,
            is_interactive=True,
            enable_coding=False,
            enable_write_pull_request=False,
            enable_code_mode_tools="only",
            enable_investigation_tools=True,
            enable_inbox_tools=True,
            enable_scm_connect_prompt=False,
            reasoning_effort="medium",
        )
        mock_client.continue_run.assert_called_once_with(
            run_id=789,
            prompt="Follow up question",
            prompt_metadata=None,
            insert_index=None,
            retry_block_id=None,
            retry_input_revision=None,
            on_page_context=None,
            page_name=None,
            page_location=None,
            sent_at=None,
            ui_tools=None,
            request=ANY,
            model_selection=None,
        )

    def _single_run(self, *, user_id: int | None, project: Any = None) -> SeerRun:
        project = project or self.project
        group = self.create_group(project=project)
        run = self.create_seer_run(
            organization=self.organization, seer_run_state_id=901, user_id=user_id
        )
        self.create_seer_agent_run(
            run=run, source=SINGLE_RUN_FEATURE_ID, group=group, project=project
        )
        return run

    @patch("sentry.seer.endpoints.utils.sentry_sdk.metrics.count")
    @patch("sentry.seer.endpoints.organization_seer_agent_chat.continue_single_run")
    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_reply_to_single_run_uses_autofix_continue(
        self, mock_client_class: MagicMock, mock_continue: MagicMock, mock_count: MagicMock
    ) -> None:
        run = self._single_run(user_id=self.user.id)

        response = self.client.post(
            f"{self.url}{run.seer_run_state_id}/",
            {"query": "make a code fix", "insert_index": 4},
            format="json",
        )

        assert response.status_code == 200
        assert response.data == {"run_id": 901, "sentry_run_id": str(run.uuid)}
        mock_count.assert_any_call(
            "seer.run.manual_continuation",
            1,
            attributes={"org_id": str(self.organization.id), "run_id": "901"},
        )
        args, kwargs = mock_continue.call_args
        assert args[0].run == run
        assert args[2] == "make a code fix"
        assert kwargs["can_publish"] is True
        mock_client_class.return_value.continue_run.assert_not_called()

    @with_feature(["organizations:seer-explorer-chat-prompts", "organizations:investigations"])
    @patch("sentry.seer.endpoints.organization_seer_agent_chat.continue_single_run")
    def test_investigation_prompt_does_not_enter_an_autofix_run(
        self, mock_continue: MagicMock
    ) -> None:
        run = self._single_run(user_id=self.user.id)
        notebook = self.create_notebook(organization=self.organization)

        response = self.client.post(
            f"{self.url}{run.seer_run_state_id}/",
            {
                "query": "Explain the investigation findings",
                "investigation_id": str(notebook.id),
                "chat_prompt": "What would you like to know?",
            },
            format="json",
        )

        assert response.status_code == 409
        mock_continue.assert_not_called()

    @patch("sentry.seer.endpoints.utils.sentry_sdk.metrics.count")
    @patch("sentry.seer.endpoints.organization_seer_agent_chat.continue_single_run")
    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_reply_to_single_run_while_it_is_processing_is_409(
        self, mock_client_class: MagicMock, mock_continue: MagicMock, mock_count: MagicMock
    ) -> None:
        run = self._single_run(user_id=self.user.id)
        mock_client_class.return_value.get_run.return_value.status = "processing"

        response = self.client.post(
            f"{self.url}{run.seer_run_state_id}/", {"query": "make a code fix"}, format="json"
        )

        assert response.status_code == 409
        assert response.data["code"] == "run_in_flight"
        mock_continue.assert_not_called()
        assert not any(
            c.args[0] == "seer.run.manual_continuation" for c in mock_count.call_args_list
        )

    @patch("sentry.seer.autofix.feature.dispatch.SeerAgentClient")
    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_retry_of_single_run_reply_sends_the_retry_to_seer(
        self, mock_client_class: MagicMock, mock_dispatch_client_class: MagicMock
    ) -> None:
        run = self._single_run(user_id=self.user.id)

        response = self.client.post(
            f"{self.url}{run.seer_run_state_id}/",
            {
                "query": "make a code fix",
                "insert_index": 2,
                "retry_block_id": "reply",
                "retry_input_revision": 3,
            },
            format="json",
        )

        assert response.status_code == 200
        payload = mock_dispatch_client_class.return_value.continue_feature_run.call_args.kwargs[
            "payload"
        ]
        assert payload["reply"] == "make a code fix"
        assert payload["retry_block_id"] == "reply"
        assert payload["retry_input_revision"] == 3

    @patch("sentry.seer.autofix.feature.dispatch.SeerAgentClient")
    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_stale_retry_of_single_run_reply_is_409(
        self, mock_client_class: MagicMock, mock_dispatch_client_class: MagicMock
    ) -> None:
        run = self._single_run(user_id=self.user.id)
        mock_dispatch_client_class.return_value.continue_feature_run.side_effect = SeerApiError(
            "Seer request failed", 409
        )

        response = self.client.post(
            f"{self.url}{run.seer_run_state_id}/",
            {"query": "make a code fix", "retry_block_id": "reply"},
            format="json",
        )

        assert response.status_code == 409
        assert response.data == {"detail": "This message can't be retried."}

    @with_feature("organizations:token-billed-seer-enabled")
    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_reply_to_single_run_without_credits_is_402(self, mock_client_class: MagicMock) -> None:
        run = self._single_run(user_id=self.user.id)

        for denial_reason, expected in DENIAL_REASON_CASES:
            with (
                self.subTest(denial_reason=expected),
                patch(
                    "sentry.seer_credit.backend.check_seer_credits",
                    return_value=CheckSeerCreditsResponse(
                        has_enough_credits=False, denial_reason=denial_reason
                    ),
                ),
            ):
                response = self.client.post(
                    f"{self.url}{run.seer_run_state_id}/",
                    {"query": "make a code fix"},
                    format="json",
                )

                assert response.status_code == 402
                assert response.data == {
                    "detail": "Your organization does not have enough credit left for you to message Seer.",
                    "code": "seer_out_of_credits",
                    "denialReason": expected,
                }

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.continue_single_run")
    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_reply_to_single_run_with_no_seer_session_is_404(
        self, mock_client_class: MagicMock, mock_continue: MagicMock
    ) -> None:
        run = self._single_run(user_id=self.user.id)
        mock_client_class.return_value.get_run.side_effect = ValueError("No session")

        response = self.client.post(
            f"{self.url}{run.seer_run_state_id}/", {"query": "make a code fix"}, format="json"
        )

        assert response.status_code == 404
        mock_continue.assert_not_called()

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.continue_single_run")
    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_reply_to_single_run_seer_does_not_know_is_404(
        self, mock_client_class: MagicMock, mock_continue: MagicMock
    ) -> None:
        run = self._single_run(user_id=self.user.id)
        mock_client_class.return_value.get_run.side_effect = SeerApiError("Not found", 404)

        response = self.client.post(
            f"{self.url}{run.seer_run_state_id}/", {"query": "make a code fix"}, format="json"
        )

        assert response.status_code == 404
        mock_continue.assert_not_called()

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.continue_single_run")
    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_teammate_can_reply_to_single_run(
        self, mock_client_class: MagicMock, mock_continue: MagicMock
    ) -> None:
        run = self._single_run(user_id=self.create_user().id)

        response = self.client.post(
            f"{self.url}{run.seer_run_state_id}/", {"query": "hi"}, format="json"
        )

        assert response.status_code == 200
        assert mock_continue.call_args.kwargs["user"].id == self.user.id

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.continue_single_run")
    def test_reply_to_single_run_without_project_access_is_403(
        self, mock_continue: MagicMock
    ) -> None:
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        member = self.create_user()
        self.create_member(user=member, organization=self.organization, role="member", teams=[])
        other_project = self.create_project(
            teams=[self.create_team(organization=self.organization)]
        )
        run = self._single_run(user_id=member.id, project=other_project)
        self.login_as(user=member)

        response = self.client.post(
            f"{self.url}{run.seer_run_state_id}/", {"query": "make a fix"}, format="json"
        )

        assert response.status_code == 403
        mock_continue.assert_not_called()

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_get_with_uuid_resolves_to_seer_run_state_id(
        self, mock_client_class: MagicMock
    ) -> None:
        run = self.create_seer_run(organization=self.organization, seer_run_state_id=555)
        mock_client = MagicMock()
        mock_client.get_run.return_value = SeerRunState(
            run_id=555,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
        )
        mock_client_class.return_value = mock_client

        response = self.client.get(f"{self.url}{run.uuid}/")

        assert response.status_code == 200
        assert response.data["sentry_run_id"] == str(run.uuid)
        mock_client.get_run.assert_called_once_with(run_id=555)

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_get_allows_reading_another_users_conversation(
        self, mock_client_class: MagicMock
    ) -> None:
        run = self.create_seer_run(
            organization=self.organization, seer_run_state_id=555, user_id=self.user.id
        )
        member = self.create_user()
        self.create_member(user=member, organization=self.organization, role="member")
        self.login_as(user=member)
        mock_client = MagicMock()
        mock_client.get_run.return_value = SeerRunState(
            run_id=555,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
        )
        mock_client_class.return_value = mock_client

        response = self.client.get(f"{self.url}{run.uuid}/")

        assert response.status_code == 200
        assert response.data["owner_only"] is True
        mock_client.get_run.assert_called_once_with(run_id=555)

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_get_reports_issue_run_is_not_owner_only(self, mock_client_class: MagicMock) -> None:
        run = self._single_run(user_id=self.create_user().id)
        mock_client_class.return_value.get_run.return_value = SeerRunState(
            run_id=run.seer_run_state_id,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
        )

        response = self.client.get(f"{self.url}{run.seer_run_state_id}/")

        assert response.status_code == 200
        assert response.data["owner_only"] is False

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_get_with_unknown_uuid_returns_null_session(self, mock_client_class: MagicMock) -> None:
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client

        response = self.client.get(f"{self.url}{uuid.uuid4()}/")

        assert response.status_code == 404
        assert response.data == {"session": None}
        mock_client.get_run.assert_not_called()

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_get_with_uuid_from_other_org_is_not_resolved(
        self, mock_client_class: MagicMock
    ) -> None:
        other_org = self.create_organization()
        run = self.create_seer_run(organization=other_org, seer_run_state_id=555)
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client

        response = self.client.get(f"{self.url}{run.uuid}/")

        assert response.status_code == 404
        assert response.data == {"session": None}
        mock_client.get_run.assert_not_called()

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_post_stale_retry_returns_409(self, mock_client_class: MagicMock) -> None:
        run = self.create_seer_run(
            organization=self.organization, seer_run_state_id=555, user_id=self.user.id
        )
        mock_continue = mock_client_class.return_value.continue_run
        mock_continue.side_effect = SeerApiError("Seer request failed", 409)

        response = self.client.post(
            f"{self.url}{run.uuid}/",
            {
                "query": "again",
                "insert_index": 0,
                "retry_block_id": "user-1",
                "retry_input_revision": 0,
            },
            format="json",
        )

        assert response.status_code == 409
        assert mock_continue.call_args.kwargs["insert_index"] == 0
        assert mock_continue.call_args.kwargs["retry_block_id"] == "user-1"
        assert mock_continue.call_args.kwargs["retry_input_revision"] == 0

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_post_continue_with_uuid_resolves(self, mock_client_class: MagicMock) -> None:
        run = self.create_seer_run(
            organization=self.organization, seer_run_state_id=555, user_id=self.user.id
        )
        mock_client = MagicMock()
        mock_client.continue_run.return_value = 555
        mock_client_class.return_value = mock_client

        response = self.client.post(f"{self.url}{run.uuid}/", {"query": "More"}, format="json")

        assert response.status_code == 200
        assert response.data == {"run_id": 555, "sentry_run_id": str(run.uuid)}
        assert mock_client.continue_run.call_args.kwargs["run_id"] == 555

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_post_continuing_another_users_conversation_is_denied(
        self, mock_client_class: MagicMock
    ) -> None:
        run = self.create_seer_run(
            organization=self.organization, seer_run_state_id=555, user_id=self.user.id
        )
        member = self.create_user()
        self.create_member(user=member, organization=self.organization, role="member")
        self.login_as(user=member)

        response = self.client.post(
            f"{self.url}{run.seer_run_state_id}/", {"query": "More"}, format="json"
        )

        assert response.status_code == 403
        assert response.data == {"detail": "You do not have access to this run."}
        mock_client_class.assert_not_called()

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_post_continue_with_org_auth_token_is_denied(
        self, mock_client_class: MagicMock
    ) -> None:
        run = self.create_seer_run(
            organization=self.organization, seer_run_state_id=555, user_id=self.user.id
        )
        token = generate_token(self.organization.slug, "")
        self.create_org_auth_token(
            name="org-auth-token",
            token_hashed=hash_token(token),
            organization_id=self.organization.id,
            scope_list=["org:read"],
        )

        response = self.client.post(
            f"{self.url}{run.seer_run_state_id}/",
            {"query": "More"},
            format="json",
            HTTP_AUTHORIZATION=f"Bearer {token}",
        )

        assert response.status_code == 403
        assert response.data == {"detail": "A user account is required to continue a conversation."}
        mock_client_class.assert_not_called()

    @with_feature("organizations:service-accounts")
    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_post_with_service_account_token_is_user_required(
        self, mock_client_class: MagicMock
    ) -> None:
        service_account = self.create_service_account(
            organization=self.organization, scope_list=["org:read"]
        )
        token_str = generate_service_account_token(
            self.organization.slug, "https://test-region.sentry.io"
        )
        stored = stored_token_fields(token_str)
        with assume_test_silo_mode(SiloMode.CONTROL), outbox_runner():
            ServiceAccountToken.objects.create(
                service_account=service_account,
                organization_id=self.organization.id,
                name="ci",
                token_hashed=stored.token_hashed,
                token_last_characters=stored.token_last_characters,
                scope_list=["org:read"],
                created_by=self.user,
            )

        response = self.client.post(
            self.url,
            {"query": "What is this error about?"},
            format="json",
            HTTP_AUTHORIZATION=f"Bearer {token_str}",
        )

        assert response.status_code == 403, response.data
        assert response.data["detail"]["code"] == "user-required"
        mock_client_class.assert_not_called()

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_post_continue_with_unknown_uuid_returns_404(
        self, mock_client_class: MagicMock
    ) -> None:
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client

        response = self.client.post(f"{self.url}{uuid.uuid4()}/", {"query": "More"}, format="json")

        assert response.status_code == 404
        assert response.data == {"session": None}
        mock_client.continue_run.assert_not_called()

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_post_continue_with_garbage_run_id_returns_400(
        self, mock_client_class: MagicMock
    ) -> None:
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client

        response = self.client.post(f"{self.url}not-a-real-id/", {"query": "More"}, format="json")

        assert response.status_code == 400
        mock_client.continue_run.assert_not_called()

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_post_continue_conversation_coding_requires_create_pr_flag(
        self, mock_client_class: MagicMock
    ) -> None:
        run = self.create_seer_run(
            organization=self.organization, seer_run_state_id=789, user_id=self.user.id
        )
        self.organization.update_option("sentry:enable_seer_coding", True)
        mock_client = MagicMock()
        mock_client.continue_run.return_value = 789
        mock_client_class.return_value = mock_client

        response = self.client.post(
            f"{self.url}{run.seer_run_state_id}/",
            {"query": "Follow up question", "insert_index": 2},
            format="json",
        )

        assert response.status_code == 200
        assert mock_client_class.call_args.kwargs["enable_coding"] is False

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_get_run_allowed_with_dashboards_ai_generate_flag(
        self, mock_client_class: MagicMock
    ) -> None:
        """GET of a dashboard generation run succeeds without seer-explorer."""
        run = self.create_seer_run(
            organization=self.organization, seer_run_state_id=123, user_id=self.user.id
        )
        self.create_seer_agent_run(run=run, source="dashboard_generate")
        mock_state = SeerRunState(
            run_id=123,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
        )
        mock_client = MagicMock()
        mock_client.get_run.return_value = mock_state
        mock_client_class.return_value = mock_client

        with self.feature({"organizations:seer-explorer": False}):
            response = self.client.get(f"{self.url}{run.seer_run_state_id}/")

        assert response.status_code == 200
        assert response.data["session"]["run_id"] == 123

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_get_explorer_run_denied_without_seer_explorer_flag(
        self, mock_client_class: MagicMock
    ) -> None:
        """A saved explorer run is not readable just because the org has Seer."""
        run = self.create_seer_run(
            organization=self.organization, seer_run_state_id=123, user_id=self.user.id
        )
        self.create_seer_agent_run(run=run, source="")

        with self.feature({"organizations:seer-explorer": False}):
            response = self.client.get(f"{self.url}{run.seer_run_state_id}/")

        assert response.status_code == 403
        mock_client_class.assert_not_called()

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_continue_run_allowed_with_dashboards_ai_generate_flag(
        self, mock_client_class: MagicMock
    ) -> None:
        """POST continues a dashboard generation run without seer-explorer."""
        run = self.create_seer_run(
            organization=self.organization, seer_run_state_id=789, user_id=self.user.id
        )
        self.create_seer_agent_run(run=run, source="dashboard_generate")
        mock_client = MagicMock()
        mock_client.continue_run.return_value = 789
        mock_client_class.return_value = mock_client

        data = {"query": "Follow up question"}
        with self.feature({"organizations:seer-explorer": False}):
            response = self.client.post(f"{self.url}{run.seer_run_state_id}/", data, format="json")

        assert response.status_code == 200
        assert response.data == {"run_id": 789, "sentry_run_id": str(run.uuid)}

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_continue_explorer_run_denied_without_seer_explorer_flag(
        self, mock_client_class: MagicMock
    ) -> None:
        run = self.create_seer_run(
            organization=self.organization, seer_run_state_id=789, user_id=self.user.id
        )
        self.create_seer_agent_run(run=run, source="")

        with self.feature({"organizations:seer-explorer": False}):
            response = self.client.post(
                f"{self.url}{run.seer_run_state_id}/",
                {"query": "Follow up question"},
                format="json",
            )

        assert response.status_code == 403
        mock_client_class.assert_not_called()

    def _close_open_membership(self) -> None:
        self.organization.flags.allow_joinleave = False
        self.organization.save()

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_get_denied_after_open_membership_disabled(self, mock_client_class: MagicMock) -> None:
        run = self.create_seer_run(
            organization=self.organization, seer_run_state_id=123, user_id=self.user.id
        )
        self.create_seer_agent_run(run=run, source="")
        self._close_open_membership()

        response = self.client.get(f"{self.url}{run.seer_run_state_id}/")

        assert response.status_code == 403
        assert "open team membership" in response.data["detail"]
        mock_client_class.assert_not_called()

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_continue_denied_after_open_membership_disabled(
        self, mock_client_class: MagicMock
    ) -> None:
        run = self.create_seer_run(
            organization=self.organization, seer_run_state_id=789, user_id=self.user.id
        )
        self.create_seer_agent_run(run=run, source="")
        self._close_open_membership()

        response = self.client.post(
            f"{self.url}{run.seer_run_state_id}/",
            {"query": "what is inside the private project"},
            format="json",
        )

        assert response.status_code == 403
        assert "open team membership" in response.data["detail"]
        mock_client_class.assert_not_called()

    def test_new_run_denied_after_open_membership_disabled(self) -> None:
        self._close_open_membership()

        response = self.client.post(self.url, {"query": "Start a new conversation"}, format="json")

        assert response.status_code == 403
        assert "open team membership" in response.data["detail"]

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_dashboard_run_still_readable_after_open_membership_disabled(
        self, mock_client_class: MagicMock
    ) -> None:
        run = self.create_seer_run(
            organization=self.organization, seer_run_state_id=456, user_id=self.user.id
        )
        self.create_seer_agent_run(run=run, source="dashboard_generate")
        self._close_open_membership()
        mock_state = SeerRunState(
            run_id=456,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
        )
        mock_client = MagicMock()
        mock_client.get_run.return_value = mock_state
        mock_client_class.return_value = mock_client

        response = self.client.get(f"{self.url}{run.seer_run_state_id}/")

        assert response.status_code == 200
        assert response.data["session"]["run_id"] == 456

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_dashboard_run_still_continuable_after_open_membership_disabled(
        self, mock_client_class: MagicMock
    ) -> None:
        run = self.create_seer_run(
            organization=self.organization, seer_run_state_id=456, user_id=self.user.id
        )
        self.create_seer_agent_run(run=run, source="dashboard_generate")
        self._close_open_membership()
        mock_client = MagicMock()
        mock_client.continue_run.return_value = 456
        mock_client_class.return_value = mock_client

        response = self.client.post(
            f"{self.url}{run.seer_run_state_id}/",
            {"query": "Add an error rate widget"},
            format="json",
        )

        assert response.status_code == 200
        assert response.data == {"run_id": 456, "sentry_run_id": str(run.uuid)}

    def test_new_run_denied_without_seer_explorer_flag(self) -> None:
        """POST without run_id should be denied for orgs without seer-explorer, even with Seer access."""
        data = {"query": "Start a new conversation"}
        with self.feature({"organizations:seer-explorer": False}):
            response = self.client.post(self.url, data, format="json")

        assert response.status_code == 403

    @override_settings(SENTRY_SELF_HOSTED=True)
    def test_get_denied_without_seer_access(self) -> None:
        """GET should be denied when the org has neither seer-explorer nor base Seer access."""
        with self.feature({"organizations:seer-explorer": False}):
            response = self.client.get(self.url)

        assert response.status_code == 403

    @with_feature("organizations:token-billed-seer-enabled")
    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_post_new_conversation_without_credits_returns_402(
        self, mock_client_class: MagicMock
    ) -> None:
        for denial_reason, expected in DENIAL_REASON_CASES:
            with (
                self.subTest(denial_reason=expected),
                patch(
                    "sentry.seer_credit.backend.check_seer_credits",
                    return_value=CheckSeerCreditsResponse(
                        has_enough_credits=False, denial_reason=denial_reason
                    ),
                ),
            ):
                response = self.client.post(
                    self.url, {"query": "What is this error about?"}, format="json"
                )

                assert response.status_code == 402
                assert response.data == {
                    "detail": "Your organization does not have enough credit left for you to message Seer.",
                    "code": "seer_out_of_credits",
                    "denialReason": expected,
                }
        mock_client_class.assert_not_called()

    @with_feature("organizations:token-billed-seer-enabled")
    @patch(
        "sentry.seer_credit.backend.check_seer_credits",
        return_value=CheckSeerCreditsResponse(has_enough_credits=True),
    )
    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_post_new_conversation_with_enough_credits_calls_client(
        self, mock_client_class: MagicMock, mock_check_seer_credits: MagicMock
    ) -> None:
        mock_client = MagicMock()
        mock_client.start_run.return_value = MagicMock(seer_run_state_id=456, uuid=uuid.uuid4())
        mock_client_class.return_value = mock_client

        response = self.client.post(self.url, {"query": "What is this error about?"}, format="json")

        assert response.status_code == 200
        mock_client.start_run.assert_called_once()

    @with_feature("organizations:token-billed-seer-enabled")
    @patch(
        "sentry.seer_credit.backend.check_seer_credits",
        return_value=CheckSeerCreditsResponse(has_enough_credits=False),
    )
    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_post_continue_without_credits_returns_402(
        self, mock_client_class: MagicMock, mock_check_seer_credits: MagicMock
    ) -> None:
        run = self.create_seer_run(
            organization=self.organization, seer_run_state_id=789, user_id=self.user.id
        )

        response = self.client.post(
            f"{self.url}{run.seer_run_state_id}/", {"query": "Follow up question"}, format="json"
        )

        assert response.status_code == 402
        assert response.data == {
            "detail": "Your organization does not have enough credit left for you to message Seer.",
            "code": "seer_out_of_credits",
            "denialReason": None,
        }
        mock_client_class.assert_not_called()

    @with_feature("organizations:token-billed-seer-enabled")
    @patch(
        "sentry.seer_credit.backend.check_seer_credits",
        return_value=CheckSeerCreditsResponse(has_enough_credits=False),
    )
    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_post_continue_dashboard_run_without_credits_calls_client(
        self, mock_client_class: MagicMock, mock_check_seer_credits: MagicMock
    ) -> None:
        """Dashboard generation isn't gated on credits, so its follow-ups aren't either."""
        run = self.create_seer_run(
            organization=self.organization, seer_run_state_id=789, user_id=self.user.id
        )
        self.create_seer_agent_run(run=run, source="dashboard_generate")
        mock_client = MagicMock()
        mock_client.continue_run.return_value = 789
        mock_client_class.return_value = mock_client

        response = self.client.post(
            f"{self.url}{run.seer_run_state_id}/", {"query": "Follow up question"}, format="json"
        )

        assert response.status_code == 200
        assert response.data == {"run_id": 789, "sentry_run_id": str(run.uuid)}
        mock_check_seer_credits.assert_not_called()

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_post_json_on_page_context_converted_to_markdown(
        self, mock_client_class: MagicMock
    ) -> None:
        mock_client = MagicMock()
        mock_client.start_run.return_value = MagicMock(seer_run_state_id=456)
        mock_client_class.return_value = mock_client

        snapshot = {
            "version": 1,
            "nodes": [
                {
                    "nodeType": "dashboard",
                    "data": {"title": "My Dashboard", "widgetCount": 2},
                    "children": [],
                }
            ],
        }
        data = {"query": "Help me", "on_page_context": json.dumps(snapshot)}
        response = self.client.post(self.url, data, format="json")

        assert response.status_code == 200
        call_kwargs = mock_client.start_run.call_args[1]
        context = call_kwargs["on_page_context"]
        assert "# Dashboard" in context
        assert '- **title**: "My Dashboard"' in context

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_post_ascii_on_page_context_passed_through(self, mock_client_class: MagicMock) -> None:
        mock_client = MagicMock()
        mock_client.start_run.return_value = MagicMock(seer_run_state_id=456)
        mock_client_class.return_value = mock_client

        ascii_screenshot = "+--------+\n| chart  |\n+--------+"
        data = {"query": "Help me", "on_page_context": ascii_screenshot}
        response = self.client.post(self.url, data, format="json")

        assert response.status_code == 200
        call_kwargs = mock_client.start_run.call_args[1]
        assert call_kwargs["on_page_context"] == ascii_screenshot

    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.seer.agent.client.collect_user_org_context")
    def test_outbox_path_creates_run_and_returns_run_id(
        self, mock_collect_context: MagicMock, mock_access: MagicMock, mock_request: Mock
    ) -> None:
        mock_access.return_value = (True, None)
        mock_collect_context.return_value = {}
        mock_request.return_value = Mock(status=200, json=Mock(return_value={"run_id": 99}))

        from sentry.seer.agent.client import SeerAgentClient

        client = SeerAgentClient(
            self.organization, self.user, is_interactive=True, reasoning_effort="medium"
        )

        run_id = client.start_run(
            prompt="What happened?",
        ).seer_run_state_id

        assert run_id == 99

        run = SeerRun.objects.get(organization_id=self.organization.id)
        assert run.type == SeerRunType.EXPLORER
        assert run.mirror_status == SeerRunMirrorStatus.LIVE
        assert run.seer_run_state_id == 99
        assert run.user_id == self.user.id

        agent_run = SeerAgentRun.objects.get(run=run)
        assert agent_run.title == "What happened?"
        assert agent_run.source == ""
        assert agent_run.project is None
        assert agent_run.extras == {}

        sent_body = mock_request.call_args[0][0]
        assert sent_body["query"] == "What happened?"
        assert sent_body["organization_id"] == self.organization.id
        assert "external_idempotency_key" in sent_body
        assert sent_body["external_idempotency_key"] == str(run.uuid)
        assert sent_body["enable_turn_queue"] is False

    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.seer.agent.client.collect_user_org_context")
    def test_new_chat_enables_turn_queue_with_flag(
        self, mock_collect_context: MagicMock, mock_access: MagicMock, mock_chat_request: MagicMock
    ) -> None:
        mock_access.return_value = (True, None)
        mock_collect_context.return_value = {}
        mock_response = MagicMock()
        mock_response.status = 200
        mock_response.json.return_value = {"run_id": 123}
        mock_chat_request.return_value = mock_response

        with self.feature("organizations:seer-explorer-turn-queue"):
            response = self.client.post(
                self.url, {"query": "What is this error about?"}, format="json"
            )

        assert response.status_code == 200
        body = mock_chat_request.call_args[0][0]
        assert body["enable_turn_queue"] is True

    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.seer.agent.client.collect_user_org_context")
    def test_outbox_path_flush_error_marks_failed_and_raises(
        self, mock_collect_context: MagicMock, mock_access: MagicMock, mock_request: Mock
    ) -> None:
        mock_access.return_value = (True, None)
        mock_collect_context.return_value = {}
        mock_request.side_effect = Exception("Seer exploded")

        from sentry.seer.agent.client import SeerAgentClient
        from sentry.seer.models import SeerApiError

        client = SeerAgentClient(
            self.organization, self.user, is_interactive=True, reasoning_effort="medium"
        )

        with pytest.raises(SeerApiError, match="Outbox flush failed"):
            client.start_run(
                prompt="What happened?",
            )

        run = SeerRun.objects.get(organization_id=self.organization.id)
        assert run.mirror_status == SeerRunMirrorStatus.FAILED
        # SeerAgentRun commits with SeerRun before the outbox drain runs, so
        # it persists even when the drain fails.
        assert SeerAgentRun.objects.filter(run=run).exists()

    @patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
    def test_scm_connect_popup_is_recorded_when_shown_and_when_a_message_closes_it(
        self, mock_client_class: MagicMock
    ) -> None:
        self.create_seer_run(
            organization=self.organization, seer_run_state_id=789, user_id=self.user.id
        )
        mock_client_class.return_value.get_run.return_value = SeerRunState(
            run_id=789,
            blocks=[],
            status="awaiting_user_input",
            updated_at="2024-01-01T00:00:00Z",
            owner_user_id=self.user.id,
            pending_user_input=PendingUserInput(
                id="input-1",
                input_type="connect_scm",
                data={"repo_name": "acme-labs/app", "failure_reason": "no_scm_integration"},
            ),
        )

        with assert_analytics_events(
            [
                SeerScmConnectShownEvent(
                    organization_id=self.organization.id,
                    user_id=self.user.id,
                    run_id=789,
                    input_id="input-1",
                    failure_reason="no_scm_integration",
                    can_install_integrations=True,
                ),
                SeerScmConnectResolvedEvent(
                    organization_id=self.organization.id,
                    user_id=self.user.id,
                    run_id=789,
                    input_id="input-1",
                    failure_reason="no_scm_integration",
                    resolution="new_message",
                    repo_status="no_scm_integration",
                    seconds_open=0,
                ),
            ],
            exclude_fields=["seconds_open"],
        ):
            # The chat polls its state; only the first fetch counts as shown.
            get_response = self.client.get(f"{self.url}789/")
            self.client.get(f"{self.url}789/")
            post_response = self.client.post(
                f"{self.url}789/", {"query": "Skip the code"}, format="json"
            )

        assert get_response.status_code == 200
        assert post_response.status_code == 200


@with_feature("organizations:seer-explorer")
@override_settings(SENTRY_SELF_HOSTED=False)
@patch("sentry.seer.endpoints.organization_seer_agent_chat.SeerAgentClient")
class OrganizationSeerAgentChatModelSelectionTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.organization.flags.allow_joinleave = True
        self.organization.save()
        self.login_as(user=self.user)
        self.url = f"/api/0/organizations/{self.organization.slug}/seer/explorer-chat/"
        self.enterContext(override_options(CHAT_MODEL_OPTIONS))

    def _start(self, mock_client_class: MagicMock, data: dict[str, Any]) -> Any:
        mock_client_class.return_value.start_run.return_value = MagicMock(
            seer_run_state_id=456, uuid=uuid.uuid4()
        )
        return self.client.post(self.url, data, format="json")

    def test_ignores_pick_of_model_chat_does_not_offer_without_token_billing(
        self, mock_client_class: MagicMock
    ) -> None:
        response = self._start(
            mock_client_class,
            {"query": "q", "model_selection": {"model": "gpt-6", "reasoning_effort": "low"}},
        )

        assert response.status_code == 200, response.data
        assert mock_client_class.return_value.start_run.call_args.kwargs["model_selection"] is None

    def test_ignores_pick_without_token_billing(self, mock_client_class: MagicMock) -> None:
        response = self._start(
            mock_client_class,
            {"query": "q", "model_selection": {"model": "opus-5.5", "reasoning_effort": "max"}},
        )

        assert response.status_code == 200, response.data
        assert mock_client_class.return_value.start_run.call_args.kwargs["model_selection"] is None
        assert mock_client_class.call_args.kwargs["reasoning_effort"] == "medium"
        assert get_last_chat_model_selection(self.organization.id, self.user.id) is None

    @with_feature(PICK_MODEL_FEATURES)
    def test_start_forwards_pick_without_storing_it(self, mock_client_class: MagicMock) -> None:
        pick = {"model": "opus-5.5", "reasoning_effort": "xhigh"}

        response = self._start(mock_client_class, {"query": "q", "model_selection": pick})

        assert response.status_code == 200, response.data
        assert mock_client_class.return_value.start_run.call_args.kwargs["model_selection"] == pick
        assert mock_client_class.call_args.kwargs["reasoning_effort"] == "medium"
        assert get_last_chat_model_selection(self.organization.id, self.user.id) is None

    @with_feature(PICK_MODEL_FEATURES)
    def test_start_without_pick_uses_last_pick(self, mock_client_class: MagicMock) -> None:
        last_pick: ModelSelection = {"model": "haiku-5.5", "reasoning_effort": "low"}
        set_last_chat_model_selection(self.organization.id, self.user.id, last_pick)

        response = self._start(mock_client_class, {"query": "q"})

        assert response.status_code == 200, response.data
        assert (
            mock_client_class.return_value.start_run.call_args.kwargs["model_selection"]
            == last_pick
        )

    @with_feature("organizations:token-billed-seer-enabled")
    def test_start_without_rollout_flag_ignores_picks(self, mock_client_class: MagicMock) -> None:
        set_last_chat_model_selection(
            self.organization.id, self.user.id, {"model": "haiku-5.5", "reasoning_effort": "low"}
        )

        response = self._start(
            mock_client_class,
            {"query": "q", "model_selection": {"model": "opus-5.5", "reasoning_effort": "max"}},
        )

        assert response.status_code == 200, response.data
        assert mock_client_class.return_value.start_run.call_args.kwargs["model_selection"] is None

    @with_feature(PICK_MODEL_FEATURES)
    def test_start_without_any_pick_uses_default(self, mock_client_class: MagicMock) -> None:
        response = self._start(mock_client_class, {"query": "q"})

        assert response.status_code == 200, response.data
        assert mock_client_class.return_value.start_run.call_args.kwargs["model_selection"] == (
            DEFAULT_CHAT_MODEL_SELECTION
        )
        assert get_last_chat_model_selection(self.organization.id, self.user.id) is None

    @with_feature(PICK_MODEL_FEATURES)
    @override_options({"seer.chat.models": [], "seer.chat.default-selection": {}})
    def test_start_without_models_ignores_picks(self, mock_client_class: MagicMock) -> None:
        set_last_chat_model_selection(
            self.organization.id, self.user.id, {"model": "haiku-5.5", "reasoning_effort": "low"}
        )

        response = self._start(
            mock_client_class,
            {"query": "q", "model_selection": {"model": "opus-5.5", "reasoning_effort": "max"}},
        )

        assert response.status_code == 200, response.data
        assert mock_client_class.return_value.start_run.call_args.kwargs["model_selection"] is None

    @with_feature(PICK_MODEL_FEATURES)
    @override_options({"seer.chat.models": [], "seer.chat.default-selection": {}})
    def test_continue_without_models_ignores_picks(self, mock_client_class: MagicMock) -> None:
        run = self.create_seer_run(
            organization=self.organization, seer_run_state_id=789, user_id=self.user.id
        )
        self.create_seer_agent_run(run=run, source="")

        response = self.client.post(
            f"{self.url}{run.seer_run_state_id}/",
            {
                "query": "Follow up",
                "model_selection": {"model": "opus-5.5", "reasoning_effort": "max"},
            },
            format="json",
        )

        assert response.status_code == 200, response.data
        continue_kwargs = mock_client_class.return_value.continue_run.call_args.kwargs
        assert continue_kwargs["model_selection"] is None

    # Token billing alone: a started chat takes a pick even without the rollout flag, so it can
    # move off a retired model.
    @with_feature("organizations:token-billed-seer-enabled")
    def test_continue_switches_model_mid_chat(self, mock_client_class: MagicMock) -> None:
        last_pick: ModelSelection = {"model": "sonnet-5.5", "reasoning_effort": "low"}
        set_last_chat_model_selection(self.organization.id, self.user.id, last_pick)
        run = self.create_seer_run(
            organization=self.organization, seer_run_state_id=789, user_id=self.user.id
        )
        self.create_seer_agent_run(run=run, source="")
        pick = {"model": "opus-5.5", "reasoning_effort": "max"}

        response = self.client.post(
            f"{self.url}{run.seer_run_state_id}/",
            {"query": "Follow up", "model_selection": pick},
            format="json",
        )

        assert response.status_code == 200, response.data
        mock_client_class.return_value.continue_run.assert_called_once()
        continue_kwargs = mock_client_class.return_value.continue_run.call_args.kwargs
        assert continue_kwargs["model_selection"] == pick
        assert get_last_chat_model_selection(self.organization.id, self.user.id) == last_pick

    @with_feature("organizations:token-billed-seer-enabled")
    def test_continue_slack_thread_from_ui_switches_model(
        self, mock_client_class: MagicMock
    ) -> None:
        run = self.create_seer_run(
            organization=self.organization, seer_run_state_id=789, user_id=self.user.id
        )
        self.create_seer_agent_run(run=run, source="slack_thread")
        pick = {"model": "opus-5.5", "reasoning_effort": "max"}

        response = self.client.post(
            f"{self.url}{run.seer_run_state_id}/",
            {"query": "Follow up", "model_selection": pick},
            format="json",
        )

        assert response.status_code == 200, response.data
        continue_kwargs = mock_client_class.return_value.continue_run.call_args.kwargs
        assert continue_kwargs["model_selection"] == pick

    @with_feature("organizations:token-billed-seer-enabled")
    def test_continue_run_that_is_not_a_chat_keeps_its_model(
        self, mock_client_class: MagicMock
    ) -> None:
        run = self.create_seer_run(
            organization=self.organization, seer_run_state_id=789, user_id=self.user.id
        )
        self.create_seer_agent_run(run=run, source="autofix")

        response = self.client.post(
            f"{self.url}{run.seer_run_state_id}/",
            {
                "query": "Follow up",
                "model_selection": {"model": "opus-5.5", "reasoning_effort": "max"},
            },
            format="json",
        )

        assert response.status_code == 200, response.data
        continue_kwargs = mock_client_class.return_value.continue_run.call_args.kwargs
        assert continue_kwargs["model_selection"] is None
        assert get_last_chat_model_selection(self.organization.id, self.user.id) is None

    @with_feature("organizations:token-billed-seer-enabled")
    @patch("sentry.seer.agent.model_selection.get_last_chat_model_selection")
    def test_continue_without_pick_keeps_the_runs_model(
        self, mock_get_last: MagicMock, mock_client_class: MagicMock
    ) -> None:
        run = self.create_seer_run(
            organization=self.organization, seer_run_state_id=789, user_id=self.user.id
        )
        self.create_seer_agent_run(run=run, source="")

        response = self.client.post(
            f"{self.url}{run.seer_run_state_id}/", {"query": "Follow up"}, format="json"
        )

        assert response.status_code == 200, response.data
        continue_kwargs = mock_client_class.return_value.continue_run.call_args.kwargs
        assert continue_kwargs["model_selection"] is None
        mock_get_last.assert_not_called()

    @with_feature(PICK_MODEL_FEATURES)
    @patch(
        "sentry.seer.agent.model_selection.get_last_chat_model_selection",
        side_effect=RuntimeError("control silo unavailable"),
    )
    def test_message_succeeds_when_reading_last_pick_fails(
        self, mock_get_last: MagicMock, mock_client_class: MagicMock
    ) -> None:
        response = self._start(mock_client_class, {"query": "q"})

        assert response.status_code == 200, response.data
        mock_get_last.assert_called_once()
        assert mock_client_class.return_value.start_run.call_args.kwargs["model_selection"] == (
            DEFAULT_CHAT_MODEL_SELECTION
        )

    @with_feature(PICK_MODEL_FEATURES)
    def test_rejects_model_chat_does_not_offer(self, mock_client_class: MagicMock) -> None:
        response = self._start(
            mock_client_class,
            {"query": "q", "model_selection": {"model": "gpt-6", "reasoning_effort": "low"}},
        )

        assert response.status_code == 400
        assert "model" in response.data["model_selection"]
        mock_client_class.assert_not_called()

    @with_feature(PICK_MODEL_FEATURES)
    @override_options(
        {
            "seer.chat.models": [
                {"alias": "tiny-1", "label": "Tiny", "efforts": ["low"], "default_effort": "low"}
            ]
        }
    )
    def test_rejects_effort_the_model_does_not_support(self, mock_client_class: MagicMock) -> None:
        response = self._start(
            mock_client_class,
            {"query": "q", "model_selection": {"model": "tiny-1", "reasoning_effort": "max"}},
        )

        assert response.status_code == 400
        assert "reasoning_effort" in response.data["model_selection"]
        mock_client_class.assert_not_called()

    @with_feature(PICK_MODEL_FEATURES)
    def test_rejects_unknown_effort(self, mock_client_class: MagicMock) -> None:
        response = self._start(
            mock_client_class,
            {"query": "q", "model_selection": {"model": "opus-5.5", "reasoning_effort": "turbo"}},
        )

        assert response.status_code == 400
        assert "reasoning_effort" in response.data["model_selection"]


@with_feature("organizations:seer-explorer")
@override_settings(SENTRY_SELF_HOSTED=False)
class OrganizationSeerAgentChatContextEngineTest(APITestCase):
    """End-to-end tests verifying is_context_engine_enabled reaches make_agent_chat_request."""

    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)
        self.url = f"/api/0/organizations/{self.organization.slug}/seer/explorer-chat/"

    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.seer.agent.client.collect_user_org_context")
    def test_override_ce_enable_false_sets_context_engine_disabled(
        self, mock_collect_context: MagicMock, mock_access: MagicMock, mock_chat_request: MagicMock
    ) -> None:
        mock_access.return_value = (True, None)
        mock_collect_context.return_value = {}
        mock_response = MagicMock()
        mock_response.status = 200
        mock_response.json.return_value = {"run_id": 123}
        mock_chat_request.return_value = mock_response

        data = {"query": "What is this error about?", "override_ce_enable": False}
        with self.feature("organizations:seer-explorer-context-engine-allow-fe-override"):
            response = self.client.post(self.url, data, format="json")

        assert response.status_code == 200
        body = mock_chat_request.call_args[0][0]
        assert body["agent_run_options"]["is_context_engine_enabled"] is False

    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.seer.agent.client.collect_user_org_context")
    def test_override_ce_enable_true_sets_context_engine_enabled(
        self, mock_collect_context: MagicMock, mock_access: MagicMock, mock_chat_request: MagicMock
    ) -> None:
        mock_access.return_value = (True, None)
        mock_collect_context.return_value = {}
        mock_response = MagicMock()
        mock_response.status = 200
        mock_response.json.return_value = {"run_id": 123}
        mock_chat_request.return_value = mock_response

        data = {"query": "What is this error about?", "override_ce_enable": True}
        with self.feature("organizations:seer-explorer-context-engine-allow-fe-override"):
            response = self.client.post(self.url, data, format="json")

        assert response.status_code == 200
        body = mock_chat_request.call_args[0][0]
        assert body["agent_run_options"]["is_context_engine_enabled"] is True

    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.seer.agent.client.collect_user_org_context")
    def test_override_ce_enable_ignored_without_feature_flag(
        self, mock_collect_context: MagicMock, mock_access: MagicMock, mock_chat_request: MagicMock
    ) -> None:
        mock_access.return_value = (True, None)
        mock_collect_context.return_value = {}
        mock_response = MagicMock()
        mock_response.status = 200
        mock_response.json.return_value = {"run_id": 123}
        mock_chat_request.return_value = mock_response

        data = {"query": "What is this error about?", "override_ce_enable": False}
        response = self.client.post(self.url, data, format="json")

        assert response.status_code == 200
        body = mock_chat_request.call_args[0][0]
        assert body.get("agent_run_options", {}).get("is_context_engine_enabled") is not False


class TestCodeModeSerializerField:
    """Test the override_code_mode_enable serializer field accepts all valid inputs."""

    @pytest.mark.parametrize(
        "input_val,expected",
        [
            ("off", "off"),
            ("on", "only"),
            ("only", "only"),
            (True, "only"),
            (False, "off"),
            ("true", "only"),
            ("false", "off"),
            (None, None),
        ],
    )
    def test_valid_values(self, input_val: object, expected: object) -> None:
        data = {"query": "test", "override_code_mode_enable": input_val}
        serializer = SeerAgentChatSerializer(data=data)
        assert serializer.is_valid(), serializer.errors
        assert serializer.validated_data["override_code_mode_enable"] == expected

    def test_omitted_defaults_to_none(self) -> None:
        data = {"query": "test"}
        serializer = SeerAgentChatSerializer(data=data)
        assert serializer.is_valid(), serializer.errors
        assert serializer.validated_data["override_code_mode_enable"] is None

    def test_invalid_string_rejected(self) -> None:
        data = {"query": "test", "override_code_mode_enable": "invalid"}
        serializer = SeerAgentChatSerializer(data=data)
        assert not serializer.is_valid()
        assert "override_code_mode_enable" in serializer.errors
