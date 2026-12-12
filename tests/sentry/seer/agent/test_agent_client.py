from datetime import timedelta
from typing import Any
from unittest.mock import MagicMock, Mock, patch

import pytest
from django.test import override_settings
from django.utils import timezone
from pydantic import BaseModel
from sentry_protos.billing.v1.common.v1 import seer_billing_feature_pb2 as billing
from sentry_protos.billing.v1.common.v1.seer_billing_feature_pb2 import (
    SEER_BILLING_FEATURE_AUTOFIX_AGENTIC_TRIAGE,
    SEER_BILLING_FEATURE_SEER_AGENT_SLACK,
)

from sentry.hybridcloud.models.outbox import CellOutbox
from sentry.hybridcloud.outbox.category import OutboxCategory
from sentry.models.promptsactivity import PromptsActivity
from sentry.seer.agent.client import (
    SeerAgentClient,
    get_available_monitoring_providers,
)
from sentry.seer.agent.client_models import (
    AgentFilePatch,
    FilePatch,
    MemoryBlock,
    Message,
    RepoPRState,
    SeerRunState,
)
from sentry.seer.agent.client_utils import AgentRunOptions, UserOrgContext
from sentry.seer.autofix.commit_author import SeerCommitAuthor
from sentry.seer.models import SeerApiError, SeerPermissionError
from sentry.seer.models.run import SeerAgentRun, SeerRun, SeerRunMirrorStatus, SeerRunType
from sentry.seer.sentry_data_models import HeaderAuthConnectionData
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers import override_options, with_feature
from sentry.testutils.requests import drf_request_from_request, make_request
from sentry.users.services.user.serial import serialize_rpc_user
from sentry.users.services.user_option import user_option_service
from sentry.utils.prompts import seer_monitoring_provider_dont_ask_feature
from sentry.viewer_context import Actor, ActorType, ViewerContext, viewer_context_scope


class TestSeerAgentClient(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.user = self.create_user()
        self.organization = self.create_organization(owner=self.user)

    def _mock_run_response(self, run_id: int = 123) -> MagicMock:
        mock_response = MagicMock()
        mock_response.json.return_value = {"run_id": run_id}
        mock_response.status = 200
        return mock_response

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    def test_client_init_checks_access(self, mock_access: MagicMock) -> None:
        """Test that client initialization checks base Seer access and raises on denial"""
        mock_access.return_value = (False, "Feature flag not enabled")

        with pytest.raises(SeerPermissionError) as exc_info:
            SeerAgentClient(self.organization, self.user)
        assert "Feature flag not enabled" in str(exc_info.value)

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    def test_client_init_succeeds_with_access(self, mock_access: MagicMock) -> None:
        """Test that client initialization succeeds with proper access"""
        mock_access.return_value = (True, None)

        client = SeerAgentClient(self.organization, self.user)
        assert client.organization == self.organization
        assert client.user == self.user

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    def test_client_init_raises_when_coding_option_disabled(self, mock_access: MagicMock) -> None:
        """Test that client initialization raises SeerPermissionError when enable_coding is True but org option is disabled"""
        mock_access.return_value = (True, None)
        self.organization.update_option("sentry:enable_seer_coding", False)

        with pytest.raises(SeerPermissionError):
            SeerAgentClient(self.organization, self.user, enable_coding=True)

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    def test_client_init_succeeds_when_coding_option_not_set(self, mock_access: MagicMock) -> None:
        """Test that client initialization succeeds when enable_coding is True and org option is not set (interpreted as True by default)"""
        mock_access.return_value = (True, None)
        client = SeerAgentClient(self.organization, self.user, enable_coding=True)
        assert client.enable_coding is True

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    @patch("sentry.seer.agent.client.collect_user_org_context")
    def test_start_run_basic(
        self, mock_collect_context: MagicMock, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        """Test starting a new run collects user context"""
        mock_access.return_value = (True, None)
        mock_collect_context.return_value = {"user_id": self.user.id}
        mock_post.return_value = self._mock_run_response()

        project = self.create_project(organization=self.organization)
        group = self.create_group(project=project)

        client = SeerAgentClient(self.organization, self.user, project=project, group=group)
        run = client.start_run("Test query")

        assert run.seer_run_state_id == 123
        mock_collect_context.assert_called_once_with(self.user, self.organization, request=None)
        assert mock_post.called
        body = mock_post.call_args[0][0]
        assert body["agent_run_options"]["enable_assisted_query_code_mode"] is False
        assert "enable_frontend_code_search" not in body["agent_run_options"]
        assert body["metadata"]["group_id"] == group.id

        agent_run = SeerAgentRun.objects.get(run=run)
        assert agent_run.project_id == project.id
        assert agent_run.group_id == group.id

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    def test_start_run_records_metadata_referrer(
        self, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        mock_access.return_value = (True, None)
        mock_post.return_value = self._mock_run_response()

        client = SeerAgentClient(self.organization, self.user)
        run = client.start_run("dsn", metadata={"referrer": "command_palette.tab"})

        run.refresh_from_db()
        assert run.referrer == "command_palette.tab"

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    @with_feature("organizations:seer-agent-enable-assisted-query-code-mode")
    def test_start_run_enables_assisted_query_code_mode(
        self, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        mock_access.return_value = (True, None)
        mock_post.return_value = self._mock_run_response()

        client = SeerAgentClient(self.organization, self.user)
        client.start_run("Test query")

        body = mock_post.call_args[0][0]
        assert body["agent_run_options"]["enable_assisted_query_code_mode"] is True

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    @with_feature("organizations:investigations")
    def test_start_run_enables_investigation_tools(
        self, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        mock_access.return_value = (True, None)
        mock_post.return_value = self._mock_run_response()
        self.organization.flags.allow_joinleave = True
        self.organization.save()

        client = SeerAgentClient(self.organization, self.user, enable_investigation_tools=True)
        client.start_run("Test query")

        body = mock_post.call_args[0][0]
        assert body["agent_run_options"]["enable_investigation_tools"] is True

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    def test_start_run_withholds_investigation_tools_without_feature(
        self, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        mock_access.return_value = (True, None)
        mock_post.return_value = self._mock_run_response()
        self.organization.flags.allow_joinleave = True
        self.organization.save()

        client = SeerAgentClient(self.organization, self.user, enable_investigation_tools=True)
        client.start_run("Test query")

        body = mock_post.call_args[0][0]
        assert body["agent_run_options"]["enable_investigation_tools"] is False

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    @with_feature("organizations:investigations")
    def test_start_run_withholds_investigation_tools_without_open_membership(
        self, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        mock_access.return_value = (True, None)
        mock_post.return_value = self._mock_run_response()
        self.organization.flags.allow_joinleave = False
        self.organization.save()

        client = SeerAgentClient(self.organization, self.user, enable_investigation_tools=True)
        client.start_run("Test query")

        body = mock_post.call_args[0][0]
        assert body["agent_run_options"]["enable_investigation_tools"] is False

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    @with_feature("organizations:investigations")
    def test_start_run_investigation_tools_are_opt_in(
        self, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        mock_access.return_value = (True, None)
        mock_post.return_value = self._mock_run_response()
        self.organization.flags.allow_joinleave = True
        self.organization.save()

        client = SeerAgentClient(self.organization, self.user)
        client.start_run("Test query")

        body = mock_post.call_args[0][0]
        assert body["agent_run_options"]["enable_investigation_tools"] is False

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    @with_feature("organizations:universal-inbox")
    def test_start_run_enables_inbox_tools(
        self, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        mock_access.return_value = (True, None)
        mock_post.return_value = self._mock_run_response()

        client = SeerAgentClient(self.organization, self.user, enable_inbox_tools=True)
        client.start_run("Test query")

        body = mock_post.call_args[0][0]
        assert body["agent_run_options"]["enable_inbox_tools"] is True

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    def test_start_run_withholds_inbox_tools_without_feature(
        self, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        mock_access.return_value = (True, None)
        mock_post.return_value = self._mock_run_response()

        client = SeerAgentClient(self.organization, self.user, enable_inbox_tools=True)
        client.start_run("Test query")

        body = mock_post.call_args[0][0]
        assert body["agent_run_options"]["enable_inbox_tools"] is False

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    @with_feature("organizations:universal-inbox")
    def test_start_run_withholds_inbox_tools_without_user(
        self, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        mock_access.return_value = (True, None)
        mock_post.return_value = self._mock_run_response()

        client = SeerAgentClient(self.organization, None, enable_inbox_tools=True)
        client.start_run("Test query")

        body = mock_post.call_args[0][0]
        assert "user_id" not in body["user_org_context"]
        assert "user_name" not in body["user_org_context"]
        assert body["agent_run_options"]["enable_inbox_tools"] is False

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    def test_start_run_gates_automation_tools(
        self, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        mock_access.return_value = (True, None)
        mock_post.side_effect = [self._mock_run_response(1), self._mock_run_response(2)]

        for flags, expected in (
            (["organizations:seer-automations", "organizations:service-accounts"], True),
            (["organizations:seer-automations"], False),
        ):
            with self.feature(flags):
                client = SeerAgentClient(self.organization, self.user, enable_automation_tools=True)
                client.start_run("Test query")

            body = mock_post.call_args[0][0]
            assert body["agent_run_options"]["enable_automation_tools"] is expected

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    @with_feature("organizations:universal-inbox")
    def test_start_run_inbox_tools_are_opt_in(
        self, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        mock_access.return_value = (True, None)
        mock_post.return_value = self._mock_run_response()

        client = SeerAgentClient(self.organization, self.user)
        client.start_run("Test query")

        body = mock_post.call_args[0][0]
        assert body["agent_run_options"]["enable_inbox_tools"] is False

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    @override_options({"seer.explorer.context-engine-rollout": 1.0})
    def test_start_run_context_engine_follows_rollout(
        self, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        mock_access.return_value = (True, None)
        mock_post.return_value = self._mock_run_response()

        client = SeerAgentClient(self.organization, self.user)
        client.start_run("Test query")

        body = mock_post.call_args[0][0]
        assert body["agent_run_options"]["is_context_engine_enabled"] is True

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    @override_options({"seer.explorer.context-engine-rollout": 1.0})
    def test_start_run_force_ce_overrides_rollout(
        self, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        """force_ce=False keeps the context engine off even at full rollout."""
        mock_access.return_value = (True, None)
        mock_post.return_value = self._mock_run_response()

        client = SeerAgentClient(self.organization, self.user)
        client.start_run("Test query", force_ce=False)

        body = mock_post.call_args[0][0]
        assert body["agent_run_options"]["is_context_engine_enabled"] is False

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    @patch("sentry.seer.agent.client.collect_user_org_context")
    def test_start_run_with_request(
        self, mock_collect_context: MagicMock, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        """Test starting a new run passes request object to collect_user_org_context"""
        mock_access.return_value = (True, None)
        mock_collect_context.return_value = {"user_id": self.user.id}
        mock_post.return_value = self._mock_run_response()

        client = SeerAgentClient(self.organization, self.user)
        request, _ = make_request()
        run_id = client.start_run("Test query", request=request).seer_run_state_id

        assert run_id == 123
        mock_collect_context.assert_called_once_with(self.user, self.organization, request=request)
        assert mock_post.called

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    def test_start_run_with_optional_params(
        self, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        """Test starting a run with optional parameters"""
        mock_access.return_value = (True, None)
        mock_post.return_value = self._mock_run_response(run_id=789)

        client = SeerAgentClient(self.organization, self.user)
        run_id = client.start_run(
            "Query",
            on_page_context="some context",
            billing_feature=SEER_BILLING_FEATURE_SEER_AGENT_SLACK,
        ).seer_run_state_id

        assert run_id == 789
        call_args = mock_post.call_args
        assert call_args is not None
        assert call_args.args[0]["billing_feature"] == SEER_BILLING_FEATURE_SEER_AGENT_SLACK

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    def test_start_run_sends_model_selection(
        self, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        mock_access.return_value = (True, None)
        mock_post.return_value = self._mock_run_response()

        client = SeerAgentClient(self.organization, self.user, reasoning_effort="medium")
        client.start_run("Query", model_selection={"model": "haiku-5.5", "reasoning_effort": "low"})

        body = mock_post.call_args.args[0]
        assert body["model_selection"] == {"model": "haiku-5.5", "reasoning_effort": "low"}
        assert body["reasoning_effort"] == "medium"

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    def test_start_run_omits_model_selection_by_default(
        self, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        mock_access.return_value = (True, None)
        mock_post.return_value = self._mock_run_response()

        client = SeerAgentClient(self.organization, self.user, reasoning_effort="medium")
        client.start_run("Query")

        body = mock_post.call_args.args[0]
        assert "model_selection" not in body
        assert body["reasoning_effort"] == "medium"

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    def test_start_run_http_error(self, mock_post: MagicMock, mock_access: MagicMock) -> None:
        """Test that HTTP errors are propagated"""
        mock_access.return_value = (True, None)
        mock_post.return_value.status = 500

        client = SeerAgentClient(self.organization, self.user)
        with pytest.raises(SeerApiError):
            client.start_run("Test query")

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    def test_start_run_raises_when_seer_rejects_creation(
        self, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        """A 4xx from Seer marks the run FAILED during the synchronous drain, so
        start_run raises instead of returning an unmirrored run."""
        mock_access.return_value = (True, None)
        mock_post.return_value = MagicMock(status=400)

        client = SeerAgentClient(self.organization, self.user)
        with pytest.raises(SeerApiError, match="failed during outbox drain"):
            client.start_run("Test query")

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    @patch("sentry.seer.agent.client.collect_user_org_context")
    def test_start_run_with_categories(
        self, mock_collect_context: MagicMock, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        """Test starting a run with category fields"""
        mock_access.return_value = (True, None)
        mock_collect_context.return_value = {"user_id": self.user.id}
        mock_post.return_value = self._mock_run_response(run_id=999)

        client = SeerAgentClient(
            self.organization, self.user, category_key="bug-fixer", category_value="issue-123"
        )
        with self.feature("organizations:seer-agent-source-code-search"):
            run_id = client.start_run("Fix bug").seer_run_state_id

        assert run_id == 999
        body = mock_post.call_args[0][0]
        assert body["category_key"] == "bug-fixer"
        assert body["category_value"] == "issue-123"
        assert body["agent_run_options"]["enable_frontend_code_search"] is True

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    @patch("sentry.seer.agent.client.collect_user_org_context")
    def test_start_run_defaults_code_review_disabled(
        self, mock_collect_context: MagicMock, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        mock_access.return_value = (True, None)
        mock_collect_context.return_value = {"user_id": self.user.id}
        mock_post.return_value = self._mock_run_response()

        client = SeerAgentClient(self.organization, self.user)
        client.start_run("Test query")

        body = mock_post.call_args[0][0]
        assert body["agent_run_options"]["code_review_enabled"] is False

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    @patch("sentry.seer.agent.client.collect_user_org_context")
    def test_start_run_passes_code_review_enabled(
        self, mock_collect_context: MagicMock, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        mock_access.return_value = (True, None)
        mock_collect_context.return_value = {"user_id": self.user.id}
        mock_post.return_value = self._mock_run_response()

        client = SeerAgentClient(self.organization, self.user, code_review_enabled=True)
        client.start_run("Test query")

        body = mock_post.call_args[0][0]
        assert body["agent_run_options"]["code_review_enabled"] is True

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    @patch("sentry.seer.agent.client.collect_user_org_context")
    def test_start_run_defaults_code_mode_read_only_off(
        self, mock_collect_context: MagicMock, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        mock_access.return_value = (True, None)
        mock_collect_context.return_value = {"user_id": self.user.id}
        mock_post.return_value = self._mock_run_response()

        client = SeerAgentClient(self.organization, self.user)
        client.start_run("Test query")

        body = mock_post.call_args[0][0]
        assert body["agent_run_options"]["code_mode_read_only"] is False

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    @patch("sentry.seer.agent.client.collect_user_org_context")
    def test_start_run_passes_code_mode_read_only(
        self, mock_collect_context: MagicMock, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        mock_access.return_value = (True, None)
        mock_collect_context.return_value = {"user_id": self.user.id}
        mock_post.return_value = self._mock_run_response()

        client = SeerAgentClient(self.organization, self.user, code_mode_read_only=True)
        client.start_run("Test query")

        body = mock_post.call_args[0][0]
        assert body["agent_run_options"]["code_mode_read_only"] is True

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    @patch("sentry.seer.agent.client.collect_user_org_context")
    @with_feature("organizations:seer-explorer-embeds")
    def test_start_run_includes_embed_widgets_by_default(
        self, mock_collect_context: MagicMock, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        mock_access.return_value = (True, None)
        mock_collect_context.return_value = {"user_id": self.user.id}
        mock_post.return_value = self._mock_run_response()

        client = SeerAgentClient(self.organization, self.user)
        client.start_run("Test query")

        body = mock_post.call_args[0][0]
        assert "embed_widgets" in body["agent_run_options"]

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    @patch("sentry.seer.agent.client.collect_user_org_context")
    @with_feature("organizations:seer-explorer-embeds")
    def test_start_run_excludes_embed_widgets_when_disabled(
        self, mock_collect_context: MagicMock, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        mock_access.return_value = (True, None)
        mock_collect_context.return_value = {"user_id": self.user.id}
        mock_post.return_value = self._mock_run_response()

        client = SeerAgentClient(self.organization, self.user, enable_embeds=False)
        client.start_run("Test query")

        body = mock_post.call_args[0][0]
        assert "embed_widgets" not in body["agent_run_options"]

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    @patch("sentry.seer.agent.client.collect_user_org_context")
    def test_code_mode_grants_embed_widgets_without_the_embeds_flag(
        self, mock_collect_context: MagicMock, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        """Code Mode ships the embed surface, so a run using it renders widgets whether
        or not the org holds the embeds flag. Gating on the flag alone would leave those
        runs emitting plain text where the rest of the product shows a widget."""
        mock_access.return_value = (True, None)
        mock_collect_context.return_value = {"user_id": self.user.id}
        mock_post.return_value = self._mock_run_response()

        client = SeerAgentClient(self.organization, self.user, enable_code_mode_tools="only")
        client.start_run("Test query")

        body = mock_post.call_args[0][0]
        assert "embed_widgets" in body["agent_run_options"]

    @override_settings(SEER_API_SHARED_SECRET="test-secret-must-be-at-least-32-bytes-long")
    @patch("sentry.seer.agent.client.has_seer_access_with_detail", return_value=(True, None))
    @patch("sentry.seer.agent.client.make_agent_chat_request")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    def test_code_mode_bodies_omit_proxy_headers(
        self, mock_start: MagicMock, mock_continue: MagicMock, _mock_access: MagicMock
    ) -> None:
        mock_start.return_value = self._mock_run_response()
        mock_continue.return_value = self._mock_run_response()
        self.create_seer_run(organization=self.organization, seer_run_state_id=456)
        client = SeerAgentClient(self.organization, self.user, enable_code_mode_tools="only")

        with viewer_context_scope(
            ViewerContext(
                actor=Actor(type=ActorType.USER, actor_id=self.user.id),
                organization_id=self.organization.id,
            )
        ):
            client.start_run("Test query")
            client.continue_run(
                456, "Follow-up query", billing_feature=billing.SEER_BILLING_FEATURE_SEER_AGENT
            )

        for mock_request in (mock_start, mock_continue):
            body = mock_request.call_args.args[0]
            assert body["agent_run_options"]["enable_code_mode_tools"] == "only"
            assert "proxy_headers" not in body

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    @patch("sentry.seer.agent.client.collect_user_org_context")
    def test_no_embed_widgets_without_code_mode_or_the_flag(
        self, mock_collect_context: MagicMock, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        mock_access.return_value = (True, None)
        mock_collect_context.return_value = {"user_id": self.user.id}
        mock_post.return_value = self._mock_run_response()

        client = SeerAgentClient(self.organization, self.user, enable_code_mode_tools="off")
        client.start_run("Test query")

        body = mock_post.call_args[0][0]
        assert "embed_widgets" not in body["agent_run_options"]

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    @patch("sentry.seer.agent.client.collect_user_org_context")
    def test_enable_embeds_false_still_wins_over_code_mode(
        self, mock_collect_context: MagicMock, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        """`enable_embeds=False` is the hard opt-out for surfaces that cannot render
        Markdoc, such as Slack, where the tags would leak as raw text."""
        mock_access.return_value = (True, None)
        mock_collect_context.return_value = {"user_id": self.user.id}
        mock_post.return_value = self._mock_run_response()

        client = SeerAgentClient(
            self.organization,
            self.user,
            enable_code_mode_tools="only",
            enable_embeds=False,
        )
        client.start_run("Test query")

        body = mock_post.call_args[0][0]
        assert "embed_widgets" not in body["agent_run_options"]

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.seer.agent.client.make_agent_chat_request")
    @with_feature("organizations:seer-explorer-embeds")
    def test_continue_run_includes_embed_widgets_by_default(
        self, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        mock_access.return_value = (True, None)
        mock_post.return_value = self._mock_run_response()
        self.create_seer_run(organization=self.organization, seer_run_state_id=123)

        client = SeerAgentClient(self.organization, self.user)
        client.continue_run(
            123, "Follow-up query", billing_feature=billing.SEER_BILLING_FEATURE_SEER_AGENT
        )

        body = mock_post.call_args[0][0]
        assert "embed_widgets" in body["agent_run_options"]

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.seer.agent.client.make_agent_chat_request")
    @with_feature("organizations:seer-explorer-embeds")
    def test_continue_run_excludes_embed_widgets_when_disabled(
        self, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        mock_access.return_value = (True, None)
        mock_post.return_value = self._mock_run_response()
        self.create_seer_run(organization=self.organization, seer_run_state_id=123)

        client = SeerAgentClient(self.organization, self.user, enable_embeds=False)
        client.continue_run(
            123, "Follow-up query", billing_feature=billing.SEER_BILLING_FEATURE_SEER_AGENT
        )

        body = mock_post.call_args[0][0]
        assert "embed_widgets" not in body["agent_run_options"]

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    def test_init_category_key_only_raises_error(self, mock_access: MagicMock) -> None:
        """Test that ValueError is raised when only category_key is provided"""
        mock_access.return_value = (True, None)

        with pytest.raises(
            ValueError, match="category_key and category_value must be provided together"
        ):
            SeerAgentClient(self.organization, self.user, category_key="bug-fixer")

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    def test_init_category_value_only_raises_error(self, mock_access: MagicMock) -> None:
        """Test that ValueError is raised when only category_value is provided"""
        mock_access.return_value = (True, None)

        with pytest.raises(
            ValueError, match="category_key and category_value must be provided together"
        ):
            SeerAgentClient(self.organization, self.user, category_value="issue-123")

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    def test_client_init_with_intelligence_level(self, mock_access: MagicMock) -> None:
        """Test that intelligence_level is stored"""
        mock_access.return_value = (True, None)

        client = SeerAgentClient(self.organization, self.user, intelligence_level="high")
        assert client.intelligence_level == "high"

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    def test_client_init_default_intelligence_level(self, mock_access: MagicMock) -> None:
        """Test that intelligence_level defaults to 'medium'"""
        mock_access.return_value = (True, None)

        client = SeerAgentClient(self.organization, self.user)
        assert client.intelligence_level == "medium"

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    @patch("sentry.seer.agent.client.collect_user_org_context")
    def test_start_run_includes_intelligence_level(
        self, mock_collect_context: MagicMock, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        """Test that intelligence_level is included in the payload"""
        mock_access.return_value = (True, None)
        mock_collect_context.return_value = {"user_id": self.user.id}
        mock_post.return_value = self._mock_run_response(run_id=555)

        client = SeerAgentClient(self.organization, self.user, intelligence_level="low")
        run_id = client.start_run("Test query").seer_run_state_id

        assert run_id == 555
        body = mock_post.call_args[0][0]
        assert body["intelligence_level"] == "low"

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    def test_client_init_with_max_iterations(self, mock_access: MagicMock) -> None:
        """Test that max_iterations is stored"""
        mock_access.return_value = (True, None)

        client = SeerAgentClient(self.organization, self.user, max_iterations=3)
        assert client.max_iterations == 3

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    def test_client_init_default_max_iterations(self, mock_access: MagicMock) -> None:
        """Test that max_iterations defaults to None"""
        mock_access.return_value = (True, None)

        client = SeerAgentClient(self.organization, self.user)
        assert client.max_iterations is None

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    @patch("sentry.seer.agent.client.collect_user_org_context")
    def test_start_run_includes_max_iterations(
        self, mock_collect_context: MagicMock, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        """Test that max_iterations is included in the payload when set"""
        mock_access.return_value = (True, None)
        mock_collect_context.return_value = {"user_id": self.user.id}
        mock_post.return_value = self._mock_run_response(run_id=444)

        client = SeerAgentClient(self.organization, self.user, max_iterations=3)
        run_id = client.start_run("Test query").seer_run_state_id

        assert run_id == 444
        body = mock_post.call_args[0][0]
        assert body["max_iterations"] == 3

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    @patch("sentry.seer.agent.client.collect_user_org_context")
    def test_start_run_excludes_max_iterations_when_none(
        self, mock_collect_context: MagicMock, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        """Test that max_iterations is not included in the payload when None"""
        mock_access.return_value = (True, None)
        mock_collect_context.return_value = {"user_id": self.user.id}
        mock_post.return_value = self._mock_run_response(run_id=445)

        client = SeerAgentClient(self.organization, self.user)
        run_id = client.start_run("Test query").seer_run_state_id

        assert run_id == 445
        body = mock_post.call_args[0][0]
        assert "max_iterations" not in body

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    @patch("sentry.seer.agent.client.make_agent_chat_request")
    def test_continue_run_attributes_each_message_to_its_sender(
        self, mock_continue: MagicMock, mock_start: MagicMock, mock_access: MagicMock
    ) -> None:
        mock_access.return_value = (True, None)
        mock_start.return_value = mock_continue.return_value = self._mock_run_response()
        alice = self.create_user(name="Alice")
        self.create_member(organization=self.organization, user=alice)
        run = SeerAgentClient(self.organization, alice).start_run("Opening question")
        assert run.seer_run_state_id is not None
        opening_context = mock_start.call_args.args[0]["user_org_context"]
        assert opening_context["user_id"] == alice.id
        assert opening_context["user_name"] == "Alice"

        bob = self.create_user(name="Bob")
        other_bob = serialize_rpc_user(self.create_user(name="Bob"))
        user_option_service.set_option(user_id=bob.id, key="timezone", value="America/Toronto")
        http_request, _ = make_request()
        request = drf_request_from_request(http_request)
        for sender, timezone_name in ((bob, "America/Toronto"), (other_bob, None)):
            SeerAgentClient(self.organization, sender).continue_run(
                run.seer_run_state_id,
                "Follow up",
                billing_feature=billing.SEER_BILLING_FEATURE_SEER_AGENT,
                request=request,
            )
            assert mock_continue.call_args.args[0]["user_org_context"] == {
                "org_slug": self.organization.slug,
                "user_id": sender.id,
                "user_name": "Bob",
                "user_email": sender.email,
                "user_timezone": timezone_name,
                "user_ip": request.META["REMOTE_ADDR"],
            }
            assert mock_continue.call_args.kwargs["viewer_context"] == {
                "organization_id": self.organization.id,
                "user_id": sender.id,
            }

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    @patch("sentry.seer.agent.client.make_agent_chat_request")
    def test_start_run_and_continue_run_omit_blank_profile_name(
        self, mock_continue: MagicMock, mock_start: MagicMock, mock_access: MagicMock
    ) -> None:
        mock_access.return_value = (True, None)
        mock_start.side_effect = [self._mock_run_response(123), self._mock_run_response(124)]
        mock_continue.return_value = self._mock_run_response()

        for name in ("", "  "):
            sender = self.create_user(name=name)
            self.create_member(organization=self.organization, user=sender)
            client = SeerAgentClient(self.organization, sender)
            run = client.start_run("Opening question")
            opening_context = mock_start.call_args.args[0]["user_org_context"]
            assert opening_context["user_id"] == sender.id
            assert "user_name" not in opening_context

            assert run.seer_run_state_id is not None
            client.continue_run(
                run.seer_run_state_id,
                "Follow up",
                billing_feature=billing.SEER_BILLING_FEATURE_SEER_AGENT,
            )
            assert mock_continue.call_args.args[0]["user_org_context"] == {
                "org_slug": self.organization.slug,
                "user_id": sender.id,
                "user_email": sender.email,
                "user_timezone": None,
                "user_ip": None,
            }

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.seer.agent.client.make_agent_chat_request")
    def test_continue_run_basic(self, mock_post: MagicMock, mock_access: MagicMock) -> None:
        """Test continuing an existing run"""
        mock_access.return_value = (True, None)
        mock_post.return_value = self._mock_run_response(run_id=456)
        self.create_seer_run(organization=self.organization, seer_run_state_id=456)

        client = SeerAgentClient(self.organization, self.user)
        run = client.continue_run(
            456, "Follow up query", billing_feature=billing.SEER_BILLING_FEATURE_SEER_AGENT
        )

        assert run.seer_run_state_id == 456
        assert mock_post.called
        body = mock_post.call_args[0][0]
        assert "retry_input_revision" not in body
        assert body["agent_run_options"]["enable_assisted_query_code_mode"] is False
        assert "enable_frontend_code_search" not in body["agent_run_options"]

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.seer.agent.client.make_agent_chat_request")
    def test_continue_run_sends_model_selection(
        self, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        mock_access.return_value = (True, None)
        mock_post.return_value = self._mock_run_response(run_id=456)
        self.create_seer_run(organization=self.organization, seer_run_state_id=456)

        client = SeerAgentClient(self.organization, self.user, reasoning_effort="medium")
        client.continue_run(
            456,
            "Follow up query",
            billing_feature=billing.SEER_BILLING_FEATURE_SEER_AGENT,
            model_selection={"model": "opus-5.5", "reasoning_effort": "xhigh"},
        )

        body = mock_post.call_args[0][0]
        assert body["model_selection"] == {"model": "opus-5.5", "reasoning_effort": "xhigh"}
        # The legacy effort only applies when a run starts.
        assert "reasoning_effort" not in body

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.seer.agent.client.make_agent_chat_request")
    def test_continue_run_omits_model_selection_by_default(
        self, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        mock_access.return_value = (True, None)
        mock_post.return_value = self._mock_run_response(run_id=456)
        self.create_seer_run(organization=self.organization, seer_run_state_id=456)

        client = SeerAgentClient(self.organization, self.user, reasoning_effort="medium")
        client.continue_run(
            456, "Follow up query", billing_feature=billing.SEER_BILLING_FEATURE_SEER_AGENT
        )

        body = mock_post.call_args[0][0]
        assert "model_selection" not in body
        assert "reasoning_effort" not in body

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.seer.agent.client.make_agent_chat_request")
    @with_feature("organizations:seer-agent-enable-assisted-query-code-mode")
    def test_continue_run_enables_assisted_query_code_mode(
        self, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        mock_access.return_value = (True, None)
        mock_post.return_value = self._mock_run_response(run_id=456)
        self.create_seer_run(organization=self.organization, seer_run_state_id=456)

        client = SeerAgentClient(self.organization, self.user)
        client.continue_run(
            456, "Follow up query", billing_feature=billing.SEER_BILLING_FEATURE_SEER_AGENT
        )

        body = mock_post.call_args[0][0]
        assert body["agent_run_options"]["enable_assisted_query_code_mode"] is True

    @patch("sentry.seer.agent.client.get_available_monitoring_providers")
    @patch("sentry.seer.agent.client.get_monitoring_provider_connections")
    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.seer.agent.client.make_agent_chat_request")
    def test_continue_run_attaches_org_connections_without_user(
        self,
        mock_post: MagicMock,
        mock_access: MagicMock,
        mock_conns: MagicMock,
        mock_available: MagicMock,
    ) -> None:
        mock_access.return_value = (True, None)
        mock_post.return_value = self._mock_run_response(run_id=1)
        mock_conns.return_value = [
            HeaderAuthConnectionData(
                provider_key="datadog",
                url="https://mcp.datadoghq.com/api/unstable/mcp-server/mcp",
                encrypted_auth_headers={"DD-API-KEY": "x", "DD-APPLICATION-KEY": "y"},
                identity_id=None,
                auth_method="api_key",
                refreshable=False,
            )
        ]

        creator = self.create_user(name="Alice")
        self.create_seer_run(
            organization=self.organization, seer_run_state_id=1, user_id=creator.id
        )
        client = SeerAgentClient(self.organization, user=None)
        client.continue_run(1, "Follow up", billing_feature=billing.SEER_BILLING_FEATURE_SEER_AGENT)

        mock_conns.assert_called_once_with(self.organization, None)
        mock_available.assert_not_called()
        body = mock_post.call_args[0][0]
        assert body["user_org_context"] == {"org_slug": self.organization.slug}
        assert body["monitoring_providers"][0]["provider_key"] == "datadog"

    @patch("sentry.seer.agent.client.get_monitoring_provider_connections", return_value=[])
    @patch("sentry.seer.agent.client.has_seer_access_with_detail", return_value=(True, None))
    @patch("sentry.seer.agent.client.make_agent_chat_request")
    def test_continue_run_sends_empty_connections(
        self, mock_post: MagicMock, mock_access: MagicMock, mock_conns: MagicMock
    ) -> None:
        mock_post.return_value = self._mock_run_response(run_id=1)
        owner = self.create_user()
        self.create_seer_run(organization=self.organization, seer_run_state_id=1, user_id=owner.id)

        SeerAgentClient(self.organization, self.user).continue_run(
            1, "Follow up", billing_feature=billing.SEER_BILLING_FEATURE_SEER_AGENT
        )

        mock_conns.assert_called_once_with(self.organization, self.user.id)
        assert mock_post.call_args.args[0]["monitoring_providers"] == []

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.seer.agent.client.make_agent_chat_request")
    def test_continue_run_with_all_params(
        self, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        """Test continuing a run with all optional parameters"""
        mock_access.return_value = (True, None)
        mock_post.return_value = self._mock_run_response(run_id=789)
        self.create_seer_run(organization=self.organization, seer_run_state_id=789)

        client = SeerAgentClient(self.organization, self.user)
        with self.feature("organizations:seer-agent-source-code-search"):
            run = client.continue_run(
                789,
                "Follow up",
                billing_feature=billing.SEER_BILLING_FEATURE_SEER_AGENT,
                insert_index=2,
                retry_block_id="user-1",
                retry_input_revision=0,
                on_page_context="context",
            )

        assert run.seer_run_state_id == 789
        body = mock_post.call_args[0][0]
        assert body["retry_block_id"] == "user-1"
        assert body["retry_input_revision"] == 0
        assert body["agent_run_options"]["enable_frontend_code_search"] is True

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.seer.agent.client.make_agent_chat_request")
    def test_continue_run_passes_write_pull_request(
        self, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        mock_access.return_value = (True, None)
        mock_post.return_value = self._mock_run_response(run_id=789)
        self.create_seer_run(organization=self.organization, seer_run_state_id=789)

        client = SeerAgentClient(
            self.organization,
            self.user,
            enable_coding=True,
            enable_write_pull_request=True,
        )
        client.continue_run(
            789, "Follow up", billing_feature=billing.SEER_BILLING_FEATURE_SEER_AGENT
        )

        body = mock_post.call_args[0][0]
        assert body["agent_run_options"]["enable_write_pull_request"] is True

    @with_feature("organizations:investigations")
    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.seer.agent.client.make_agent_chat_request")
    def test_continue_run_passes_investigation_tools(
        self, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        mock_access.return_value = (True, None)
        mock_post.return_value = self._mock_run_response(run_id=789)
        self.create_seer_run(organization=self.organization, seer_run_state_id=789)
        self.organization.flags.allow_joinleave = True
        self.organization.save()

        client = SeerAgentClient(self.organization, self.user, enable_investigation_tools=True)
        client.continue_run(
            789, "Follow up", billing_feature=billing.SEER_BILLING_FEATURE_SEER_AGENT
        )

        body = mock_post.call_args[0][0]
        assert body["agent_run_options"]["enable_investigation_tools"] is True

    @with_feature("organizations:universal-inbox")
    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.seer.agent.client.make_agent_chat_request")
    def test_continue_run_passes_inbox_tools(
        self, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        mock_access.return_value = (True, None)
        mock_post.return_value = self._mock_run_response(run_id=789)
        self.create_seer_run(organization=self.organization, seer_run_state_id=789)

        client = SeerAgentClient(self.organization, self.user, enable_inbox_tools=True)
        client.continue_run(
            789, "Follow up", billing_feature=billing.SEER_BILLING_FEATURE_SEER_AGENT
        )

        body = mock_post.call_args[0][0]
        assert body["agent_run_options"]["enable_inbox_tools"] is True

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.seer.agent.client.make_agent_chat_request")
    def test_continue_run_passes_code_mode_read_only(
        self, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        mock_access.return_value = (True, None)
        mock_post.return_value = self._mock_run_response(run_id=789)
        self.create_seer_run(organization=self.organization, seer_run_state_id=789)

        client = SeerAgentClient(self.organization, self.user, code_mode_read_only=True)
        client.continue_run(789, "Follow up")

        body = mock_post.call_args[0][0]
        assert body["agent_run_options"]["code_mode_read_only"] is True

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.seer.agent.client.make_agent_chat_request")
    def test_continue_run_http_error(self, mock_post: MagicMock, mock_access: MagicMock) -> None:
        """Test that HTTP errors are propagated"""
        mock_access.return_value = (True, None)
        mock_post.return_value.status = 500
        self.create_seer_run(organization=self.organization, seer_run_state_id=123)

        client = SeerAgentClient(self.organization, self.user)
        with pytest.raises(SeerApiError):
            client.continue_run(
                123, "Test query", billing_feature=billing.SEER_BILLING_FEATURE_SEER_AGENT
            )

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.seer.agent.client.make_agent_chat_request")
    def test_continue_run_missing_mirror_raises(
        self, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        mock_access.return_value = (True, None)
        mock_post.return_value = self._mock_run_response(run_id=999)

        client = SeerAgentClient(self.organization, self.user)
        with pytest.raises(SeerPermissionError):
            client.continue_run(
                999, "Follow up query", billing_feature=billing.SEER_BILLING_FEATURE_SEER_AGENT
            )

        # Fail closed: a missing mirror must not advance the run on Seer's side.
        mock_post.assert_not_called()

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.seer.agent.client.make_agent_chat_request")
    def test_continue_run_bumps_last_triggered_at(
        self, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        mock_access.return_value = (True, None)
        mock_post.return_value = self._mock_run_response(run_id=456)

        stale = timezone.now() - timedelta(days=10)
        run = self.create_seer_run(seer_run_state_id=456, last_triggered_at=stale)

        client = SeerAgentClient(self.organization, self.user)
        client.continue_run(
            456, "Follow up query", billing_feature=billing.SEER_BILLING_FEATURE_SEER_AGENT
        )

        run.refresh_from_db()
        assert run.last_triggered_at > stale

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.seer.agent.client.fetch_run_status")
    def test_get_run_immediate(self, mock_fetch: MagicMock, mock_access: MagicMock) -> None:
        """Test getting run status without waiting"""
        mock_access.return_value = (True, None)
        mock_state = SeerRunState(
            run_id=123,
            blocks=[],
            status="processing",
            updated_at="2024-01-01T00:00:00Z",
        )
        mock_fetch.return_value = mock_state

        client = SeerAgentClient(self.organization, self.user)
        result = client.get_run(123)

        assert result.run_id == 123
        assert result.status == "processing"
        mock_fetch.assert_called_once_with(
            123, self.organization, viewer_context=client.viewer_context
        )

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.seer.agent.client.poll_until_done")
    def test_get_run_with_blocking(self, mock_poll: MagicMock, mock_access: MagicMock) -> None:
        """Test getting run status with polling"""
        mock_access.return_value = (True, None)
        mock_state = SeerRunState(
            run_id=123,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
        )
        mock_poll.return_value = mock_state

        client = SeerAgentClient(self.organization, self.user)
        result = client.get_run(123, blocking=True, poll_interval=1.0, poll_timeout=30.0)

        assert result.run_id == 123
        assert result.status == "completed"
        mock_poll.assert_called_once_with(
            123, self.organization, 1.0, 30.0, viewer_context=client.viewer_context
        )

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.seer.agent.client.fetch_run_status")
    def test_get_run_http_error(self, mock_fetch: MagicMock, mock_access: MagicMock) -> None:
        """Test that HTTP errors are propagated"""
        mock_access.return_value = (True, None)
        mock_fetch.side_effect = SeerApiError("API Error", 500)

        client = SeerAgentClient(self.organization, self.user)
        with pytest.raises(SeerApiError):
            client.get_run(123)


class SeerAgentClientGetRunsTest(TestCase):
    def test_scopes_to_accessible_projects(self) -> None:
        accessible = self.create_project(organization=self.organization)
        hidden = self.create_project(organization=self.organization)

        run_accessible = self.create_seer_run(organization=self.organization)
        self.create_seer_agent_run(run=run_accessible, project=accessible)
        run_hidden = self.create_seer_run(organization=self.organization)
        self.create_seer_agent_run(run=run_hidden, project=hidden)
        # No project (agent row with null project) and no agent row at all are
        # both kept regardless of project access.
        run_null_project = self.create_seer_run(organization=self.organization)
        self.create_seer_agent_run(run=run_null_project, project=None)
        run_no_agent = self.create_seer_run(organization=self.organization)

        with patch(
            "sentry.seer.agent.client.has_seer_access_with_detail", return_value=(True, None)
        ):
            client = SeerAgentClient(self.organization)

        queryset = client.get_runs(accessible_project_ids={accessible.id})

        assert {r.id for r in queryset} == {
            run_accessible.id,
            run_null_project.id,
            run_no_agent.id,
        }
        assert run_hidden.id not in {r.id for r in queryset}


class TestSeerAgentClientArtifacts(TestCase):
    """Test artifact schema passing and retrieval"""

    def setUp(self) -> None:
        super().setUp()
        self.user = self.create_user()
        self.organization = self.create_organization(owner=self.user)

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    @patch("sentry.seer.agent.client.collect_user_org_context")
    def test_start_run_with_artifact_schema(
        self, mock_collect_context: MagicMock, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        """Test that artifact key and schema are serialized and sent to API"""
        mock_access.return_value = (True, None)
        mock_collect_context.return_value = {"user_id": self.user.id}
        mock_response = MagicMock()
        mock_response.json.return_value = {"run_id": 123}
        mock_response.status = 200
        mock_post.return_value = mock_response

        class IssueAnalysis(BaseModel):
            issue_count: int
            severity: str

        client = SeerAgentClient(self.organization, self.user)
        run_id = client.start_run(
            "Analyze errors", artifact_key="analysis", artifact_schema=IssueAnalysis
        ).seer_run_state_id

        assert run_id == 123

        # Verify artifact_key and artifact_schema were included in payload
        body = mock_post.call_args[0][0]
        assert body["artifact_key"] == "analysis"
        assert "artifact_schema" in body
        assert body["artifact_schema"]["type"] == "object"
        assert "issue_count" in body["artifact_schema"]["properties"]
        assert "severity" in body["artifact_schema"]["properties"]

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    def test_start_run_artifact_schema_requires_key(
        self, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        """Test that artifact_schema without artifact_key raises ValueError"""
        mock_access.return_value = (True, None)

        class IssueAnalysis(BaseModel):
            issue_count: int

        client = SeerAgentClient(self.organization, self.user)
        with pytest.raises(
            ValueError, match="artifact_key and artifact_schema must be provided together"
        ):
            client.start_run("Analyze", artifact_schema=IssueAnalysis)

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.seer.agent.client.make_agent_chat_request")
    @patch("sentry.seer.agent.client.collect_user_org_context")
    def test_continue_run_with_artifact_schema(
        self, mock_collect_context: MagicMock, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        """Test continuing a run with a new artifact key and schema"""
        mock_access.return_value = (True, None)
        mock_collect_context.return_value = {"user_id": self.user.id}
        mock_response = MagicMock()
        mock_response.json.return_value = {"run_id": 123}
        mock_response.status = 200
        mock_post.return_value = mock_response
        self.create_seer_run(organization=self.organization, seer_run_state_id=123)

        class Solution(BaseModel):
            description: str
            steps: list[str]

        client = SeerAgentClient(self.organization, self.user)
        run = client.continue_run(
            123,
            "Propose a fix",
            billing_feature=billing.SEER_BILLING_FEATURE_SEER_AGENT,
            artifact_key="solution",
            artifact_schema=Solution,
        )

        assert run.seer_run_state_id == 123

        body = mock_post.call_args[0][0]
        assert body["artifact_key"] == "solution"
        assert "artifact_schema" in body
        assert body["artifact_schema"]["type"] == "object"
        assert "description" in body["artifact_schema"]["properties"]

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.seer.agent.client.make_agent_chat_request")
    def test_continue_run_artifact_schema_requires_key(
        self, mock_post: MagicMock, mock_access: MagicMock
    ) -> None:
        """Test that artifact_schema without artifact_key raises ValueError"""
        mock_access.return_value = (True, None)

        class Solution(BaseModel):
            description: str

        client = SeerAgentClient(self.organization, self.user)
        with pytest.raises(
            ValueError, match="artifact_key and artifact_schema must be provided together"
        ):
            client.continue_run(
                123,
                "Fix it",
                billing_feature=billing.SEER_BILLING_FEATURE_SEER_AGENT,
                artifact_schema=Solution,
            )

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.seer.agent.client.fetch_run_status")
    def test_get_run_with_artifacts_on_blocks(
        self, mock_fetch: MagicMock, mock_access: MagicMock
    ) -> None:
        """Test that artifacts on blocks are returned and can be retrieved typed"""
        from sentry.seer.agent.client_models import Artifact, MemoryBlock, Message

        mock_access.return_value = (True, None)

        class BugReport(BaseModel):
            bug_count: int
            severity: str

        # Mock API returns blocks with artifacts attached
        mock_state = SeerRunState(
            run_id=123,
            blocks=[
                MemoryBlock(
                    id="block-1",
                    message=Message(role="assistant", content="Found the issue"),
                    timestamp="2024-01-01T00:00:00Z",
                    artifacts=[
                        Artifact(
                            key="root_cause",
                            data={"bug_count": 5, "severity": "high"},
                            reason="Successfully generated",
                        )
                    ],
                )
            ],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
        )
        mock_fetch.return_value = mock_state

        client = SeerAgentClient(self.organization, self.user)
        result = client.get_run(123)

        # Verify artifacts can be retrieved via get_artifacts()
        artifacts = result.get_artifacts()
        assert "root_cause" in artifacts
        assert artifacts["root_cause"].data == {"bug_count": 5, "severity": "high"}

        # Verify typed retrieval via get_artifact helper
        artifact = result.get_artifact("root_cause", BugReport)
        assert isinstance(artifact, BugReport)
        assert artifact.bug_count == 5
        assert artifact.severity == "high"

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.seer.agent.client.fetch_run_status")
    def test_get_artifact_returns_none_when_missing(
        self, mock_fetch: MagicMock, mock_access: MagicMock
    ) -> None:
        """Test that get_artifact returns None for missing or pending artifacts"""
        from sentry.seer.agent.client_models import Artifact, MemoryBlock, Message

        mock_access.return_value = (True, None)

        class MySchema(BaseModel):
            field: str

        # Mock API returns block with artifact that has no data (pending)
        mock_state = SeerRunState(
            run_id=123,
            blocks=[
                MemoryBlock(
                    id="block-1",
                    message=Message(role="assistant", content="Working..."),
                    timestamp="2024-01-01T00:00:00Z",
                    artifacts=[
                        Artifact(
                            key="pending",
                            data=None,  # Not yet generated
                            reason="Waiting for more info",
                        )
                    ],
                )
            ],
            status="processing",
            updated_at="2024-01-01T00:00:00Z",
        )
        mock_fetch.return_value = mock_state

        client = SeerAgentClient(self.organization, self.user)
        result = client.get_run(123)

        # Missing key returns None
        assert result.get_artifact("nonexistent", MySchema) is None
        # Pending artifact (data=None) returns None
        assert result.get_artifact("pending", MySchema) is None

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.seer.agent.client.fetch_run_status")
    def test_get_run_with_multiple_artifacts_on_blocks(
        self, mock_fetch: MagicMock, mock_access: MagicMock
    ) -> None:
        """Test retrieving multiple artifacts from blocks in a multi-step run"""
        from sentry.seer.agent.client_models import Artifact, MemoryBlock, Message

        mock_access.return_value = (True, None)

        class RootCause(BaseModel):
            cause: str
            confidence: float

        class Solution(BaseModel):
            description: str
            steps: list[str]

        # Mock API returns blocks with artifacts attached at different points
        mock_state = SeerRunState(
            run_id=123,
            blocks=[
                MemoryBlock(
                    id="block-1",
                    message=Message(role="assistant", content="Found root cause"),
                    timestamp="2024-01-01T00:00:00Z",
                    artifacts=[
                        Artifact(
                            key="root_cause",
                            data={"cause": "Memory leak", "confidence": 0.95},
                            reason="Found the issue",
                        )
                    ],
                ),
                MemoryBlock(
                    id="block-2",
                    message=Message(role="assistant", content="Here's the solution"),
                    timestamp="2024-01-01T00:01:00Z",
                    artifacts=[
                        Artifact(
                            key="solution",
                            data={"description": "Fix the leak", "steps": ["Step 1", "Step 2"]},
                            reason="Generated fix",
                        )
                    ],
                ),
            ],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
        )
        mock_fetch.return_value = mock_state

        client = SeerAgentClient(self.organization, self.user)
        result = client.get_run(123)

        # Retrieve both artifacts typed
        root_cause = result.get_artifact("root_cause", RootCause)
        solution = result.get_artifact("solution", Solution)

        assert root_cause is not None
        assert root_cause.cause == "Memory leak"
        assert root_cause.confidence == 0.95

        assert solution is not None
        assert solution.description == "Fix the leak"
        assert solution.steps == ["Step 1", "Step 2"]

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.seer.agent.client.fetch_run_status")
    def test_get_artifacts_returns_latest_version(
        self, mock_fetch: MagicMock, mock_access: MagicMock
    ) -> None:
        """Test that get_artifacts returns the latest version when artifact is updated"""
        from sentry.seer.agent.client_models import Artifact, MemoryBlock, Message

        mock_access.return_value = (True, None)

        class RootCause(BaseModel):
            cause: str

        # Mock API returns blocks with same artifact updated in later block
        mock_state = SeerRunState(
            run_id=123,
            blocks=[
                MemoryBlock(
                    id="block-1",
                    message=Message(role="assistant", content="Initial analysis"),
                    timestamp="2024-01-01T00:00:00Z",
                    artifacts=[
                        Artifact(
                            key="root_cause",
                            data={"cause": "Old cause"},
                            reason="Initial analysis",
                        )
                    ],
                ),
                MemoryBlock(
                    id="block-2",
                    message=Message(role="assistant", content="Updated analysis"),
                    timestamp="2024-01-01T00:01:00Z",
                    artifacts=[
                        Artifact(
                            key="root_cause",
                            data={"cause": "New cause"},
                            reason="Updated after feedback",
                        )
                    ],
                ),
            ],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
        )
        mock_fetch.return_value = mock_state

        client = SeerAgentClient(self.organization, self.user)
        result = client.get_run(123)

        # Should get the latest version
        root_cause = result.get_artifact("root_cause", RootCause)
        assert root_cause is not None
        assert root_cause.cause == "New cause"


class TestSeerAgentClientPushChanges(TestCase):
    """Test push_changes method"""

    def setUp(self) -> None:
        super().setUp()
        self.user = self.create_user()
        self.organization = self.create_organization(owner=self.user)

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.seer.agent.client.fetch_run_status")
    @patch("sentry.seer.agent.client.make_agent_update_request")
    def test_push_changes_sends_correct_payload(
        self, mock_post: MagicMock, mock_fetch: MagicMock, mock_access: MagicMock
    ) -> None:
        """Test that push_changes sends correct payload"""
        mock_access.return_value = (True, None)
        mock_post.return_value = MagicMock(status=200)
        mock_fetch.return_value = SeerRunState(
            run_id=123,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
            repo_pr_states={
                "owner/repo": RepoPRState(
                    repo_name="owner/repo",
                    pr_creation_status="completed",
                    pr_url="https://github.com/owner/repo/pull/1",
                )
            },
        )

        client = SeerAgentClient(self.organization, self.user, enable_coding=True)
        result = client.push_changes(
            123,
            billing_feature=billing.SEER_BILLING_FEATURE_AUTOFIX_HEADLESS,
            repo_name="owner/repo",
        )

        body = mock_post.call_args[0][0]
        assert body["run_id"] == 123
        assert body["payload"]["type"] == "create_pr"
        assert body["payload"]["source"] is None
        assert body["payload"]["repo_name"] == "owner/repo"
        assert "author" not in body["payload"]
        assert body["payload"]["allow_force_push"] is True
        assert result is not None
        assert result.repo_pr_states["owner/repo"].pr_url == "https://github.com/owner/repo/pull/1"

        author = SeerCommitAuthor(name="Mona", email="1+octocat@users.noreply.github.com")
        client.push_changes(
            123, billing_feature=billing.SEER_BILLING_FEATURE_AUTOFIX_HEADLESS, author=author
        )
        assert mock_post.call_args[0][0]["payload"]["author"] == author

        client.push_changes(
            123,
            billing_feature=billing.SEER_BILLING_FEATURE_AUTOFIX_HEADLESS,
            allow_force_push=False,
        )
        assert mock_post.call_args[0][0]["payload"]["allow_force_push"] is False

    @patch("sentry.seer.agent.client.has_seer_access_with_detail", return_value=(True, None))
    @patch("sentry.seer.agent.client.make_agent_update_request")
    def test_push_changes_forwards_caller_source(
        self, mock_post: MagicMock, _mock_access: MagicMock
    ) -> None:
        mock_post.return_value = MagicMock(status=200)
        client = SeerAgentClient(self.organization, self.user, enable_coding=True)

        client.push_changes(
            123,
            billing_feature=billing.SEER_BILLING_FEATURE_AUTOFIX_HEADLESS,
            blocking=False,
            source="custom_push_flow",
        )
        assert mock_post.call_args[0][0]["payload"]["source"] == "custom_push_flow"

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.seer.agent.client.fetch_run_status")
    @patch("sentry.seer.agent.client.make_agent_update_request")
    @patch("sentry.seer.agent.client.time.sleep")
    def test_push_changes_polls_until_complete(
        self,
        mock_sleep: MagicMock,
        mock_post: MagicMock,
        mock_fetch: MagicMock,
        mock_access: MagicMock,
    ) -> None:
        """Test that push_changes polls until PR creation completes"""
        mock_access.return_value = (True, None)
        mock_post.return_value = MagicMock(status=200)

        creating_state = SeerRunState(
            run_id=123,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
            repo_pr_states={
                "owner/repo": RepoPRState(repo_name="owner/repo", pr_creation_status="creating")
            },
        )
        completed_state = SeerRunState(
            run_id=123,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
            repo_pr_states={
                "owner/repo": RepoPRState(repo_name="owner/repo", pr_creation_status="completed")
            },
        )
        mock_fetch.side_effect = [creating_state, completed_state]

        client = SeerAgentClient(self.organization, self.user, enable_coding=True)
        result = client.push_changes(
            123, billing_feature=billing.SEER_BILLING_FEATURE_AUTOFIX_HEADLESS
        )

        assert mock_fetch.call_count == 2
        assert mock_sleep.call_count == 1
        assert result is not None
        assert result.repo_pr_states["owner/repo"].pr_creation_status == "completed"

    @patch("sentry.seer.agent.client.has_seer_access_with_detail")
    @patch("sentry.seer.agent.client.fetch_run_status")
    @patch("sentry.seer.agent.client.make_agent_update_request")
    @patch("sentry.seer.agent.client.time.sleep")
    @patch("sentry.seer.agent.client.time.time")
    def test_push_changes_timeout(
        self,
        mock_time: MagicMock,
        mock_sleep: MagicMock,
        mock_post: MagicMock,
        mock_fetch: MagicMock,
        mock_access: MagicMock,
    ) -> None:
        """Test that push_changes raises TimeoutError after timeout"""
        mock_access.return_value = (True, None)
        mock_post.return_value = MagicMock(status=200)
        mock_fetch.return_value = SeerRunState(
            run_id=123,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
            repo_pr_states={
                "owner/repo": RepoPRState(repo_name="owner/repo", pr_creation_status="creating")
            },
        )
        mock_time.side_effect = [0, 0, 200]  # Exceeds 120s timeout

        # get_option call in client init interferes with the mock time.time() - patch it
        with patch.object(self.organization, "get_option", return_value=True):
            client = SeerAgentClient(self.organization, self.user, enable_coding=True)

            with pytest.raises(TimeoutError, match="PR creation timed out"):
                client.push_changes(
                    123,
                    billing_feature=billing.SEER_BILLING_FEATURE_AUTOFIX_HEADLESS,
                    poll_timeout=120.0,
                )


class TestSeerRunStateCodeChanges(TestCase):
    """Test SeerRunState helper methods for code changes"""

    def test_has_code_changes_no_patches(self) -> None:
        """Test has_code_changes with no patches returns (False, True)"""
        state = SeerRunState(
            run_id=123,
            blocks=[
                MemoryBlock(
                    id="block-1",
                    message=Message(role="assistant", content="Hello"),
                    timestamp="2024-01-01T00:00:00Z",
                )
            ],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
        )

        has_changes, is_synced = state.has_code_changes()
        assert has_changes is False
        assert is_synced is True

    def test_has_code_changes_unsynced(self) -> None:
        """Test has_code_changes with patches but no PR"""
        state = SeerRunState(
            run_id=123,
            blocks=[
                MemoryBlock(
                    id="block-1",
                    message=Message(role="assistant", content="Fixed"),
                    timestamp="2024-01-01T00:00:00Z",
                    merged_file_patches=[
                        AgentFilePatch(
                            repo_name="owner/repo",
                            patch=FilePatch(path="file.py", type="M", added=10, removed=5),
                        )
                    ],
                )
            ],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
        )

        has_changes, is_synced = state.has_code_changes()
        assert has_changes is True
        assert is_synced is False

    def test_has_code_changes_synced(self) -> None:
        """Test has_code_changes when changes are synced to PR"""
        state = SeerRunState(
            run_id=123,
            blocks=[
                MemoryBlock(
                    id="block-1",
                    message=Message(role="assistant", content="Fixed"),
                    timestamp="2024-01-01T00:00:00Z",
                    merged_file_patches=[
                        AgentFilePatch(
                            repo_name="owner/repo",
                            patch=FilePatch(path="file.py", type="M", added=10, removed=5),
                        )
                    ],
                    pr_commit_shas={"owner/repo": "abc123"},
                )
            ],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
            repo_pr_states={
                "owner/repo": RepoPRState(
                    repo_name="owner/repo",
                    commit_sha="abc123",
                    pr_creation_status="completed",
                )
            },
        )

        has_changes, is_synced = state.has_code_changes()
        assert has_changes is True
        assert is_synced is True

    def test_get_diffs_by_repo(self) -> None:
        """Test get_diffs_by_repo groups merged patches correctly"""
        state = SeerRunState(
            run_id=123,
            blocks=[
                MemoryBlock(
                    id="block-1",
                    message=Message(role="assistant", content="Fixed"),
                    timestamp="2024-01-01T00:00:00Z",
                    merged_file_patches=[
                        AgentFilePatch(
                            repo_name="owner/repo1",
                            patch=FilePatch(path="file1.py", type="M", added=10, removed=5),
                        ),
                        AgentFilePatch(
                            repo_name="owner/repo2",
                            patch=FilePatch(path="file2.py", type="A", added=20, removed=0),
                        ),
                        AgentFilePatch(
                            repo_name="owner/repo1",
                            patch=FilePatch(path="file3.py", type="M", added=5, removed=2),
                        ),
                    ],
                )
            ],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
        )

        result = state.get_diffs_by_repo()
        assert len(result) == 2
        assert len(result["owner/repo1"]) == 2
        assert len(result["owner/repo2"]) == 1

    def test_get_diffs_by_repo_latest_patch_wins(self) -> None:
        """Test get_diffs_by_repo returns latest merged patch per file"""
        state = SeerRunState(
            run_id=123,
            blocks=[
                MemoryBlock(
                    id="block-1",
                    message=Message(role="assistant", content="First edit"),
                    timestamp="2024-01-01T00:00:00Z",
                    merged_file_patches=[
                        AgentFilePatch(
                            repo_name="owner/repo1",
                            patch=FilePatch(path="file1.py", type="M", added=10, removed=5),
                        ),
                    ],
                ),
                MemoryBlock(
                    id="block-2",
                    message=Message(role="assistant", content="Second edit"),
                    timestamp="2024-01-01T00:01:00Z",
                    merged_file_patches=[
                        AgentFilePatch(
                            repo_name="owner/repo1",
                            patch=FilePatch(path="file1.py", type="A", added=100, removed=0),
                        ),
                    ],
                ),
            ],
            status="completed",
            updated_at="2024-01-01T00:01:00Z",
        )

        result = state.get_diffs_by_repo()
        # Should only have one patch for file1.py (the latest one)
        assert len(result) == 1
        assert len(result["owner/repo1"]) == 1
        assert result["owner/repo1"][0].patch.type == "A"
        assert result["owner/repo1"][0].patch.added == 100


class TestStartRunExplorerIndexTrigger(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.user = self.create_user()
        self.organization = self.create_organization(owner=self.user)
        access_patcher = patch(
            "sentry.seer.agent.client.has_seer_access_with_detail",
            return_value=(True, None),
        )
        access_patcher.start()
        self.addCleanup(access_patcher.stop)
        context_patcher = patch(
            "sentry.seer.agent.client.collect_user_org_context",
            return_value={},
        )
        context_patcher.start()
        self.addCleanup(context_patcher.stop)

    def _mock_chat_response(self, run_id: int = 123, **flags: bool | None) -> MagicMock:
        mock_response = MagicMock()
        mock_response.status = 200
        mock_response.json.return_value = {"run_id": run_id, **flags}
        return mock_response

    @patch("sentry.seer.agent.client.dispatch_explorer_index_projects")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    def test_triggers_indexing_when_explorer_index_missing(
        self, mock_chat: MagicMock, mock_dispatch: MagicMock
    ) -> None:
        mock_chat.return_value = self._mock_chat_response(has_explorer_index=False)
        mock_dispatch.return_value = iter([])
        project = self.create_project(organization=self.organization)
        project.flags.has_transactions = True
        project.save()

        client = SeerAgentClient(self.organization, self.user)
        with self.options({"seer.explorer_index.killswitch.enable": False}):
            run_id = client.start_run("Why are my errors spiking?").seer_run_state_id

        assert run_id == 123
        mock_dispatch.assert_called_once()
        projects_batch = list(mock_dispatch.call_args[0][0])
        assert (project.id, self.organization.id) in projects_batch

    @patch("sentry.seer.agent.client.index_org_project_knowledge")
    @patch("sentry.seer.agent.client.build_service_map")
    @patch("sentry.seer.agent.client.dispatch_explorer_index_projects")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    def test_triggers_indexing_when_org_project_context_missing(
        self,
        mock_chat: MagicMock,
        mock_dispatch: MagicMock,
        mock_build_service_map: MagicMock,
        mock_index_knowledge: MagicMock,
    ) -> None:
        mock_chat.return_value = self._mock_chat_response(has_org_project_context=False)
        mock_dispatch.return_value = iter([])
        project = self.create_project(organization=self.organization)
        project.flags.has_transactions = True
        project.save()

        client = SeerAgentClient(self.organization, self.user)
        with self.options(
            {
                "seer.explorer_index.killswitch.enable": False,
                "explorer.context_engine_indexing.enable": True,
            }
        ):
            run_id = client.start_run("Why are my errors spiking?").seer_run_state_id

        assert run_id == 123
        mock_dispatch.assert_not_called()
        mock_index_knowledge.apply_async.assert_called_once_with(args=[self.organization.id])
        mock_build_service_map.apply_async.assert_called_once_with(args=[self.organization.id])

    @patch("sentry.seer.agent.client.dispatch_explorer_index_projects")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    def test_excludes_projects_without_transactions_from_batch(
        self, mock_chat: MagicMock, mock_dispatch: MagicMock
    ) -> None:
        mock_chat.return_value = self._mock_chat_response(has_explorer_index=False)
        mock_dispatch.return_value = iter([])
        project_with_txns = self.create_project(organization=self.organization)
        project_with_txns.flags.has_transactions = True
        project_with_txns.save()
        project_without_txns = self.create_project(organization=self.organization)

        client = SeerAgentClient(self.organization, self.user)
        with self.options({"seer.explorer_index.killswitch.enable": False}):
            client.start_run("Why are my errors spiking?")

        projects_batch = list(mock_dispatch.call_args[0][0])
        assert (project_with_txns.id, self.organization.id) in projects_batch
        assert (project_without_txns.id, self.organization.id) not in projects_batch

    @patch("sentry.seer.agent.client.dispatch_explorer_index_projects")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    def test_skips_indexing_when_index_present(
        self, mock_chat: MagicMock, mock_dispatch: MagicMock
    ) -> None:
        mock_chat.return_value = self._mock_chat_response(
            has_explorer_index=True, has_org_project_context=True
        )

        client = SeerAgentClient(self.organization, self.user)
        run_id = client.start_run("Why are my errors spiking?").seer_run_state_id

        assert run_id == 123
        mock_dispatch.assert_not_called()

    @patch("sentry.seer.agent.client.dispatch_explorer_index_projects")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    def test_skips_indexing_when_flags_absent_from_response(
        self, mock_chat: MagicMock, mock_dispatch: MagicMock
    ) -> None:
        mock_chat.return_value = self._mock_chat_response()

        client = SeerAgentClient(self.organization, self.user)
        run_id = client.start_run("Why are my errors spiking?").seer_run_state_id

        assert run_id == 123
        mock_dispatch.assert_not_called()

    @patch("sentry.seer.agent.client.index_org_project_knowledge")
    @patch("sentry.seer.agent.client.build_service_map")
    @patch("sentry.seer.agent.client.dispatch_explorer_index_projects")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    def test_skips_indexing_when_killswitch_on(
        self,
        mock_chat: MagicMock,
        mock_dispatch: MagicMock,
        mock_build_service_map: MagicMock,
        mock_index_knowledge: MagicMock,
    ) -> None:
        mock_chat.return_value = self._mock_chat_response(
            has_explorer_index=False, has_org_project_context=False
        )
        project = self.create_project(organization=self.organization)
        project.flags.has_transactions = True
        project.save()

        client = SeerAgentClient(self.organization, self.user)
        with self.options(
            {
                "seer.explorer_index.killswitch.enable": True,
                "explorer.context_engine_indexing.enable": True,
            }
        ):
            client.start_run("Why are my errors spiking?")

        mock_dispatch.assert_not_called()
        mock_index_knowledge.apply_async.assert_not_called()
        mock_build_service_map.apply_async.assert_not_called()

    @patch("sentry.seer.agent.client.dispatch_explorer_index_projects")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    def test_skips_indexing_when_no_projects_with_transactions(
        self, mock_chat: MagicMock, mock_dispatch: MagicMock
    ) -> None:
        mock_chat.return_value = self._mock_chat_response(has_explorer_index=False)
        self.create_project(organization=self.organization)

        client = SeerAgentClient(self.organization, self.user)
        with self.options({"seer.explorer_index.killswitch.enable": False}):
            client.start_run("Why are my errors spiking?")

        mock_dispatch.assert_not_called()


class TestStartFeatureRun(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.user = self.create_user()
        self.organization = self.create_organization(owner=self.user)

    def _outbox_for(self, run: SeerRun) -> CellOutbox | None:
        return CellOutbox.objects.filter(
            category=OutboxCategory.SEER_RUN_CREATE, object_identifier=run.id
        ).first()

    @patch("sentry.seer.agent.client.has_seer_access_with_detail", return_value=(True, None))
    @patch("sentry.receivers.outbox.cell.make_feature_run_request")
    def test_flush_false_enqueues_without_dispatch(
        self, mock_request: MagicMock, _mock_access: MagicMock
    ) -> None:
        context: UserOrgContext = {
            "org_slug": self.organization.slug,
            "all_org_projects": [{"id": 1, "slug": "project", "repos": []}],
        }
        client = SeerAgentClient(self.organization, self.user)
        run = client.start_feature_run(
            feature_id="night_shift",
            payload={"candidates": [1, 2]},
            title="Agentic triage (2 candidates)",
            flush=False,
            user_org_context=context,
            referrer="night_shift",
        )

        mock_request.assert_not_called()
        assert run.type == SeerRunType.FEATURE_RUN
        assert run.mirror_status == SeerRunMirrorStatus.PENDING
        assert run.seer_run_state_id is None
        assert run.user_id == self.user.id

        outbox = self._outbox_for(run)
        assert outbox is not None
        assert outbox.payload is not None
        body = outbox.payload["body"]
        assert body["feature_id"] == "night_shift"
        assert body["user_org_context"] == context
        # ref/external_idempotency_key are stamped by the handler at dispatch, not enqueue.
        assert "ref" not in body
        assert outbox.payload["viewer_context"]["organization_id"] == self.organization.id

    @patch("sentry.seer.agent.client.has_seer_access_with_detail", return_value=(True, None))
    @patch("sentry.receivers.outbox.cell.make_feature_run_request")
    def test_feature_run_enqueues_enable_turn_queue(
        self, mock_request: MagicMock, _mock_access: MagicMock
    ) -> None:
        client = SeerAgentClient(self.organization, self.user)
        run = client.start_feature_run(
            feature_id="autofix",
            payload={},
            title="Autofix RCA",
            flush=False,
            referrer="autofix",
            enable_turn_queue=True,
        )

        outbox = self._outbox_for(run)
        assert outbox is not None and outbox.payload is not None
        assert outbox.payload["body"]["enable_turn_queue"] is True

    @patch("sentry.seer.agent.client.has_seer_access_with_detail", return_value=(True, None))
    @patch("sentry.receivers.outbox.cell.make_feature_run_request")
    def test_feature_run_enqueues_billing_feature(
        self, mock_request: MagicMock, _mock_access: MagicMock
    ) -> None:
        client = SeerAgentClient(self.organization, self.user)
        run = client.start_feature_run(
            feature_id="autofix",
            payload={},
            title="Autofix RCA",
            flush=False,
            referrer="autofix",
            billing_feature=SEER_BILLING_FEATURE_AUTOFIX_AGENTIC_TRIAGE,
        )

        mock_request.assert_not_called()
        outbox = self._outbox_for(run)
        assert outbox is not None and outbox.payload is not None
        assert (
            outbox.payload["body"]["billing_feature"] == SEER_BILLING_FEATURE_AUTOFIX_AGENTIC_TRIAGE
        )

    @patch("sentry.seer.agent.client.has_seer_access_with_detail", return_value=(True, None))
    @patch("sentry.receivers.outbox.cell.make_feature_run_request")
    def test_creates_agent_run_mirror(
        self, mock_request: MagicMock, _mock_access: MagicMock
    ) -> None:
        client = SeerAgentClient(self.organization, self.user)
        run = client.start_feature_run(
            feature_id="night_shift",
            payload={"candidates": [1, 2]},
            flush=False,
            title="Agentic triage (2 candidates)",
            extras={"foo": "bar"},
            referrer="night_shift",
        )

        agent_run = SeerAgentRun.objects.get(run=run)
        assert agent_run.title == "Agentic triage (2 candidates)"
        assert agent_run.source == "night_shift"
        assert agent_run.extras == {"foo": "bar"}
        assert run.referrer == "night_shift"

    @patch("sentry.seer.agent.client.has_seer_access_with_detail", return_value=(True, None))
    @patch("sentry.receivers.outbox.cell.make_feature_run_request")
    def test_truncates_long_title(self, mock_request: MagicMock, _mock_access: MagicMock) -> None:
        client = SeerAgentClient(self.organization, self.user)
        run = client.start_feature_run(
            feature_id="night_shift",
            payload={},
            flush=False,
            title="x" * 300,
            referrer="night_shift",
        )

        agent_run = SeerAgentRun.objects.get(run=run)
        assert agent_run.title == "x" * 255 + "…"
        assert len(agent_run.title) == 256

    @patch("sentry.seer.agent.client.has_seer_access_with_detail", return_value=(True, None))
    @patch("sentry.receivers.outbox.cell.make_feature_run_request")
    def test_creates_agent_run_mirror_extras_default_to_empty(
        self, mock_request: MagicMock, _mock_access: MagicMock
    ) -> None:
        client = SeerAgentClient(self.organization, self.user)
        run = client.start_feature_run(
            feature_id="night_shift",
            payload={"candidates": [1, 2]},
            title="Agentic triage (2 candidates)",
            flush=False,
            referrer="night_shift",
        )

        agent_run = SeerAgentRun.objects.get(run=run)
        assert agent_run.title == "Agentic triage (2 candidates)"
        assert agent_run.source == "night_shift"
        assert agent_run.extras == {}

    @patch("sentry.seer.agent.client.has_seer_access_with_detail", return_value=(True, None))
    @patch("sentry.receivers.outbox.cell.make_feature_run_request")
    def test_on_run_created_still_called_alongside_agent_run_mirror(
        self, mock_request: MagicMock, _mock_access: MagicMock
    ) -> None:
        linked: list[SeerRun] = []

        client = SeerAgentClient(self.organization, self.user)
        run = client.start_feature_run(
            feature_id="night_shift",
            payload={"candidates": [1, 2]},
            title="Agentic triage (2 candidates)",
            flush=False,
            on_run_created=linked.append,
            referrer="night_shift",
        )

        assert linked == [run]
        assert SeerAgentRun.objects.filter(run=run).exists()

    @patch("sentry.seer.agent.client.has_seer_access_with_detail", return_value=(True, None))
    @patch("sentry.receivers.outbox.cell.make_feature_run_request")
    def test_flush_true_dispatches_inline_and_mirrors(
        self, mock_request: MagicMock, _mock_access: MagicMock
    ) -> None:
        mock_request.return_value = Mock(status=200, json=Mock(return_value={"run_id": 4242}))

        client = SeerAgentClient(self.organization, self.user)
        run = client.start_feature_run(
            feature_id="night_shift", payload={}, title="Test feature run", referrer="night_shift"
        )

        assert run.mirror_status == SeerRunMirrorStatus.LIVE
        assert run.seer_run_state_id == 4242
        sent_body = mock_request.call_args.args[0]
        assert sent_body["feature_id"] == "night_shift"
        assert sent_body["ref"] == str(run.uuid)
        assert sent_body["external_idempotency_key"] == str(run.uuid)
        assert self._outbox_for(run) is None

    @patch("sentry.seer.agent.client.has_seer_access_with_detail", return_value=(True, None))
    @patch("sentry.receivers.outbox.cell.make_feature_run_request")
    def test_flush_true_dispatch_failure_marks_failed_and_raises(
        self, mock_request: MagicMock, _mock_access: MagicMock
    ) -> None:
        mock_request.return_value = Mock(status=400)

        client = SeerAgentClient(self.organization, self.user)
        with pytest.raises(SeerApiError):
            client.start_feature_run(
                feature_id="night_shift",
                payload={},
                title="Test feature run",
                referrer="night_shift",
            )

        run = SeerRun.objects.get(organization=self.organization, type=SeerRunType.FEATURE_RUN)
        assert run.mirror_status == SeerRunMirrorStatus.FAILED
        assert run.seer_run_state_id is None

    def test_access_gate_blocks_dispatch(self) -> None:
        # No Seer access -> client construction raises before any run is created.
        with pytest.raises(SeerPermissionError):
            SeerAgentClient(self.organization, self.user)
        assert not SeerRun.objects.filter(organization=self.organization).exists()

    @patch("sentry.seer.agent.client.has_seer_access_with_detail", return_value=(True, None))
    @patch("sentry.receivers.outbox.cell.make_feature_run_request")
    @with_feature("organizations:seer-added")
    @override_options({"seer.explorer.context-engine-rollout": 1.0})
    def test_inherits_context_engine_from_org(
        self, mock_request: MagicMock, _mock_access: MagicMock
    ) -> None:
        client = SeerAgentClient(self.organization, self.user)
        run = client.start_feature_run(
            feature_id="night_shift",
            payload={},
            title="Test feature run",
            flush=False,
            referrer="night_shift",
        )

        outbox = self._outbox_for(run)
        assert outbox is not None and outbox.payload is not None
        body = outbox.payload["body"]
        assert body["agent_run_options"]["is_context_engine_enabled"] is True

    @patch("sentry.seer.agent.client.has_seer_access_with_detail", return_value=(True, None))
    @patch("sentry.receivers.outbox.cell.make_feature_run_request")
    @with_feature("organizations:seer-agent-source-code-search")
    def test_inherits_frontend_code_search_from_org(
        self, mock_request: MagicMock, _mock_access: MagicMock
    ) -> None:
        client = SeerAgentClient(self.organization, self.user)
        run = client.start_feature_run(
            feature_id="night_shift",
            payload={},
            title="Test feature run",
            flush=False,
            referrer="night_shift",
        )

        outbox = self._outbox_for(run)
        assert outbox is not None and outbox.payload is not None
        body = outbox.payload["body"]
        assert body["agent_run_options"]["enable_frontend_code_search"] is True

    @patch("sentry.seer.agent.client.has_seer_access_with_detail", return_value=(True, None))
    @patch("sentry.receivers.outbox.cell.make_feature_run_request")
    @with_feature("organizations:seer-agent-enable-assisted-query-code-mode")
    def test_inherits_assisted_query_code_mode_from_org(
        self, mock_request: MagicMock, _mock_access: MagicMock
    ) -> None:
        client = SeerAgentClient(self.organization, self.user)
        run = client.start_feature_run(
            feature_id="night_shift",
            payload={},
            title="Test feature run",
            flush=False,
            referrer="night_shift",
        )

        outbox = self._outbox_for(run)
        assert outbox is not None and outbox.payload is not None
        body = outbox.payload["body"]
        assert body["agent_run_options"]["enable_assisted_query_code_mode"] is True

    @patch("sentry.seer.agent.client.has_seer_access_with_detail", return_value=(True, None))
    @patch("sentry.receivers.outbox.cell.make_feature_run_request")
    def test_agent_run_options_use_defaults_without_org_flags(
        self, mock_request: MagicMock, _mock_access: MagicMock
    ) -> None:
        client = SeerAgentClient(self.organization, self.user)
        run = client.start_feature_run(
            feature_id="night_shift",
            payload={},
            title="Test feature run",
            flush=False,
            referrer="night_shift",
        )

        outbox = self._outbox_for(run)
        assert outbox is not None and outbox.payload is not None
        body = outbox.payload["body"]
        assert body["agent_run_options"] == {"enable_assisted_query_code_mode": False}


class TestContinueFeatureRun(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.user = self.create_user()
        self.organization = self.create_organization(owner=self.user)

    @patch("sentry.seer.agent.client.has_seer_access_with_detail", return_value=(True, None))
    @patch("sentry.seer.agent.client.make_feature_run_request")
    def test_dispatches_against_existing_mirror(
        self, mock_request: MagicMock, _mock_access: MagicMock
    ) -> None:
        mock_request.return_value = Mock(status=200)
        stale = timezone.now() - timedelta(days=10)
        run = self.create_seer_run(
            organization=self.organization,
            seer_run_state_id=456,
            last_triggered_at=stale,
        )
        client = SeerAgentClient(self.organization, self.user)

        result = client.continue_feature_run(
            billing_feature=billing.SEER_BILLING_FEATURE_AUTOFIX_HEADLESS,
            existing_agent_run=self.create_seer_agent_run(run=run, source="autofix_rca"),
            payload={"existing_run_id": 456, "insert_index": 2},
            referrer="autofix",
            user_org_context={"org_slug": self.organization.slug, "all_org_projects": []},
        )

        assert result == run
        assert SeerRun.objects.filter(organization=self.organization).count() == 1
        assert not CellOutbox.objects.filter(category=OutboxCategory.SEER_RUN_CREATE).exists()
        run.refresh_from_db()
        assert run.last_triggered_at > stale
        body = mock_request.call_args.args[0]
        assert body == {
            "feature_id": "autofix_rca",
            "billing_feature": billing.SEER_BILLING_FEATURE_AUTOFIX_HEADLESS,
            "payload": {"existing_run_id": 456, "insert_index": 2},
            "agent_run_options": {"enable_assisted_query_code_mode": False},
            "ref": str(run.uuid),
            "external_idempotency_key": str(run.uuid),
            "referrer": "autofix",
            "user_org_context": {"org_slug": self.organization.slug, "all_org_projects": []},
            "monitoring_providers": [],
        }

    @patch("sentry.seer.agent.client.get_monitoring_provider_connections")
    @patch("sentry.seer.agent.client.has_seer_access_with_detail", return_value=(True, None))
    @patch("sentry.seer.agent.client.make_feature_run_request")
    def test_attaches_only_org_monitoring_providers(
        self, mock_request: MagicMock, _mock_access: MagicMock, mock_conns: MagicMock
    ) -> None:
        mock_request.return_value = Mock(status=200)
        mock_conns.return_value = [
            HeaderAuthConnectionData(
                provider_key="datadog",
                url="https://mcp.datadoghq.com/api/unstable/mcp-server/mcp",
                encrypted_auth_headers={"DD-API-KEY": "x", "DD-APPLICATION-KEY": "y"},
                identity_id=None,
                auth_method="api_key",
                refreshable=False,
            )
        ]
        run = self.create_seer_run(organization=self.organization, seer_run_state_id=456)
        client = SeerAgentClient(self.organization, self.user)

        client.continue_feature_run(
            billing_feature=billing.SEER_BILLING_FEATURE_AUTOFIX_HEADLESS,
            existing_agent_run=self.create_seer_agent_run(run=run, source="autofix"),
            payload={},
            referrer="autofix",
            user_org_context={"org_slug": self.organization.slug, "all_org_projects": []},
        )

        mock_conns.assert_called_once_with(self.organization, None)
        providers = mock_request.call_args.args[0]["monitoring_providers"]
        assert [provider["provider_key"] for provider in providers] == ["datadog"]

    @with_feature("organizations:seer-explorer-thinking-summary")
    @patch("sentry.seer.agent.client.has_seer_access_with_detail", return_value=(True, None))
    @patch("sentry.seer.agent.client.make_feature_run_request")
    def test_merges_client_and_caller_options(
        self, mock_request: MagicMock, _mock_access: MagicMock
    ) -> None:
        mock_request.return_value = Mock(status=200)
        run = self.create_seer_run(organization=self.organization, seer_run_state_id=456)
        client = SeerAgentClient(self.organization, self.user)

        client.continue_feature_run(
            billing_feature=billing.SEER_BILLING_FEATURE_AUTOFIX_HEADLESS,
            existing_agent_run=self.create_seer_agent_run(run=run, source="autofix"),
            payload={},
            referrer="autofix",
            user_org_context={"org_slug": self.organization.slug, "all_org_projects": []},
            agent_run_options=AgentRunOptions(
                is_context_engine_enabled=False,
                enable_frontend_code_search=False,
            ),
        )

        agent_run_options = mock_request.call_args.args[0]["agent_run_options"]
        assert agent_run_options["enable_tool_summary"] is True
        assert agent_run_options["is_context_engine_enabled"] is False
        assert agent_run_options["enable_frontend_code_search"] is False

    @patch("sentry.seer.agent.client.has_seer_access_with_detail", return_value=(True, None))
    @patch("sentry.seer.agent.client.make_feature_run_request")
    def test_http_error_raises(self, mock_request: MagicMock, _mock_access: MagicMock) -> None:
        mock_request.return_value = Mock(status=500)
        run = self.create_seer_run(organization=self.organization, seer_run_state_id=456)
        client = SeerAgentClient(self.organization, self.user)

        with pytest.raises(SeerApiError):
            client.continue_feature_run(
                billing_feature=billing.SEER_BILLING_FEATURE_AUTOFIX_HEADLESS,
                existing_agent_run=self.create_seer_agent_run(run=run, source="autofix"),
                payload={},
                referrer="autofix",
                user_org_context={"org_slug": self.organization.slug, "all_org_projects": []},
            )


class TestSeerAgentClientLatestRun(TestCase):
    CATEGORY_VALUE = "group-1"

    def setUp(self) -> None:
        super().setUp()
        self.user = self.create_user()
        self.organization = self.create_organization(owner=self.user)

    def _client(self) -> SeerAgentClient:
        return SeerAgentClient(
            self.organization,
            self.user,
            category_key="autofix",
            category_value=self.CATEGORY_VALUE,
        )

    def _agent_run(
        self, state_id: int | None, *, source: str = "autofix", **kwargs: Any
    ) -> SeerAgentRun:
        kwargs.setdefault("user_id", self.user.id)
        run = self.create_seer_run(seer_run_state_id=state_id, **kwargs)
        return self.create_seer_agent_run(
            run,
            source=source,
            extras={"category_value": self.CATEGORY_VALUE},
        )

    @patch("sentry.seer.agent.client.has_seer_access_with_detail", return_value=(True, None))
    def test_latest_run_selects_matching_most_recently_triggered(
        self, _mock_access: MagicMock
    ) -> None:
        stale = self._agent_run(
            1,
            last_triggered_at=timezone.now() - timedelta(days=10),
        )
        recent = self._agent_run(2)
        self._agent_run(3, source="chat")
        other_category = self.create_seer_run(seer_run_state_id=4, user_id=self.user.id)
        self.create_seer_agent_run(
            other_category,
            source="autofix",
            extras={"category_value": "group-2"},
        )

        result = self._client().latest_run()

        assert result == recent
        assert result != stale

    @patch("sentry.seer.agent.client.has_seer_access_with_detail", return_value=(True, None))
    def test_latest_run_can_ignore_current_user(self, _mock_access: MagicMock) -> None:
        other_user = self.create_user()
        run = self._agent_run(5, user_id=other_user.id)
        client = self._client()

        assert client.latest_run() is None
        assert client.latest_run(only_current_user=False) == run

    @patch("sentry.seer.agent.client.has_seer_access_with_detail", return_value=(True, None))
    def test_latest_run_filters_by_group_id(self, _mock_access: MagicMock) -> None:
        group = self.create_group()
        run = self.create_seer_run(seer_run_state_id=1, user_id=self.user.id)
        self.create_seer_agent_run(run, source="autofix", group=group)

        client = self._client()
        assert client.latest_run(group_id=group.id) is not None
        assert client.latest_run(group_id=group.id + 999) is None

    @patch("sentry.seer.agent.client.has_seer_access_with_detail", return_value=(True, None))
    def test_latest_run_skips_null_state_id(self, _mock_access: MagicMock) -> None:
        self._agent_run(None)
        assert self._client().latest_run() is None

    @patch("sentry.seer.agent.client.fetch_run_status")
    @patch("sentry.seer.agent.client.has_seer_access_with_detail", return_value=(True, None))
    def test_fetch_latest_run_state_fetches_remote(
        self, _mock_access: MagicMock, mock_fetch: MagicMock
    ) -> None:
        self._agent_run(4242)
        mock_fetch.return_value = MagicMock(run_id=4242, status="completed")
        client = self._client()

        state = client.fetch_latest_run_state()

        mock_fetch.assert_called_once_with(
            4242,
            self.organization,
            viewer_context=client.viewer_context,
        )
        assert state is not None
        assert state.run_id == 4242

    @patch("sentry.seer.agent.client.fetch_run_status")
    @patch("sentry.seer.agent.client.has_seer_access_with_detail", return_value=(True, None))
    def test_fetch_latest_run_state_none_when_no_run(
        self, _mock_access: MagicMock, mock_fetch: MagicMock
    ) -> None:
        assert self._client().fetch_latest_run_state() is None
        mock_fetch.assert_not_called()


@with_feature("organizations:seer-infra-telemetry")
@with_feature("organizations:seer-infra-telemetry-user-level-auth")
class TestGetAvailableMonitoringProviders(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.user = self.create_user()
        self.organization = self.create_organization(owner=self.user)

    def _result_by_provider(self, result: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
        return {entry["provider_key"]: entry for entry in result}

    def _dismiss_provider(self, provider_type: str) -> None:
        PromptsActivity.objects.create(
            organization_id=self.organization.id,
            project_id=0,
            user_id=self.user.id,
            feature=seer_monitoring_provider_dont_ask_feature(provider_type),
            data={"dismissed_ts": 1234567890},
        )

    def test_returns_empty_when_feature_disabled(self) -> None:
        with self.feature({"organizations:seer-infra-telemetry": False}):
            assert get_available_monitoring_providers(self.organization, self.user.id) == []

    def test_returns_available_providers(self) -> None:
        result = get_available_monitoring_providers(self.organization, self.user.id)

        by_provider = self._result_by_provider(result)
        assert set(by_provider) == {"datadog", "datadog_pat", "gcp"}
        assert by_provider["datadog"] == {
            "provider_key": "datadog",
            "auth_method": "oauth",
        }
        assert by_provider["datadog_pat"]["auth_method"] == "pat"
        assert by_provider["gcp"]["auth_method"] == "oauth"

    def test_excludes_dismissed_provider(self) -> None:
        self._dismiss_provider("gcp")

        result = get_available_monitoring_providers(self.organization, self.user.id)

        assert set(self._result_by_provider(result)) == {"datadog", "datadog_pat"}

    def test_includes_visible_row(self) -> None:
        PromptsActivity.objects.create(
            organization_id=self.organization.id,
            project_id=0,
            user_id=self.user.id,
            feature=seer_monitoring_provider_dont_ask_feature("gcp"),
            data={"dismissed_ts": None, "snoozed_ts": None},
        )

        result = get_available_monitoring_providers(self.organization, self.user.id)

        assert "gcp" in self._result_by_provider(result)

    def test_different_user_same_org(self) -> None:
        other_user = self.create_user()
        self.create_member(user=other_user, organization=self.organization)
        PromptsActivity.objects.create(
            organization_id=self.organization.id,
            project_id=0,
            user_id=other_user.id,
            feature=seer_monitoring_provider_dont_ask_feature("gcp"),
            data={"dismissed_ts": 1234567890},
        )

        result = get_available_monitoring_providers(self.organization, self.user.id)

        assert "gcp" in self._result_by_provider(result)

    def test_same_user_different_org(self) -> None:
        other_org = self.create_organization(owner=self.user)
        PromptsActivity.objects.create(
            organization_id=other_org.id,
            project_id=0,
            user_id=self.user.id,
            feature=seer_monitoring_provider_dont_ask_feature("gcp"),
            data={"dismissed_ts": 1234567890},
        )

        result = get_available_monitoring_providers(self.organization, self.user.id)

        assert "gcp" in self._result_by_provider(result)
