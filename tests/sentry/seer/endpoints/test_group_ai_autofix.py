import re
import uuid
from datetime import timedelta
from typing import Any
from unittest.mock import ANY, MagicMock, Mock, call, patch

from django.test import override_settings
from django.utils import timezone
from rest_framework.response import Response
from sentry_protos.billing.v1.common.v1.seer_billing_feature_pb2 import (
    SEER_BILLING_FEATURE_AUTOFIX_AGENTIC_TRIAGE,
    SEER_BILLING_FEATURE_AUTOFIX_HEADLESS,
    SEER_BILLING_FEATURE_AUTOFIX_WEB,
    SEER_BILLING_FEATURE_UNSPECIFIED,
)
from sentry_protos.billing.v1.services.seer_feature_billing.v1.endpoint_check_seer_credits_pb2 import (
    CheckSeerCreditsResponse,
)

from sentry.integrations.services.integration import RpcIntegration
from sentry.integrations.types import ExternalProviders
from sentry.integrations.utils.github_permission_tiers import PR_ITERATION_TIER
from sentry.issues.action_log import SYSTEM_ACTOR, ActionSource, action_context_scope
from sentry.issues.action_log.types import GroupActionActor, TriggerAutofixAction
from sentry.models.activity import Activity
from sentry.models.group import Group
from sentry.seer.agent.client_models import (
    Artifact,
    CodingAgentState,
    MemoryBlock,
    Message,
    RepoPRState,
    SeerRunState,
)
from sentry.seer.autofix.constants import AutofixReferrer
from sentry.seer.autofix.exceptions import NoSeerQuotaException, SeerOutOfCreditsException
from sentry.seer.autofix.feature.models import FEATURE_ID as AUTOFIX_FEATURE_ID
from sentry.seer.autofix.feature.models import SINGLE_RUN_FEATURE_ID
from sentry.seer.autofix.github_perms import MissingGithubPermissions
from sentry.seer.autofix.pr_iteration.details_store import open_iterations
from sentry.seer.autofix.pr_iteration.emit import FAILURE_REASON_DATA_KEY, PrIterationOutcome
from sentry.seer.autofix.pr_iteration.feedback import Feedback
from sentry.seer.autofix.pr_iteration.feedback_sources.base import ConsumeTriggerSource, Decision
from sentry.seer.autofix.pr_iteration.feedback_sources.user_ui import UserUIFeedbackSource
from sentry.seer.autofix.pr_iteration.out_of_credits import (
    OutOfCreditsMarker,
    get_out_of_credits,
    mark_out_of_credits,
)
from sentry.seer.autofix.pr_iteration.pause import (
    PAUSED_EXTRA,
    PauseReason,
    pause_pr_iteration,
)
from sentry.seer.autofix.pr_iteration.queue import (
    QueuedAutofixFeedback,
    peek_queued_autofix_feedback,
)
from sentry.seer.autofix.prompt_redaction import AUTOFIX_PROMPT_PLACEHOLDER
from sentry.seer.autofix.steps import AutofixStep
from sentry.seer.autofix.utils import AutofixStoppingPoint
from sentry.seer.credits import SEER_OPERATION_ESTIMATES, SeerOperation
from sentry.seer.models import SeerPermissionError
from sentry.seer.models.run import SeerRun
from sentry.service_accounts.models import ServiceAccountToken
from sentry.service_accounts.tokens import generate_token, stored_token_fields
from sentry.silo.base import SiloMode
from sentry.testutils.cases import APITestCase, SnubaTestCase
from sentry.testutils.helpers.action_log import capture_action_log
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.helpers.options import override_options
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import assume_test_silo_mode
from sentry.testutils.skips import requires_snuba
from sentry.types.activity import ActivityType
from sentry.utils.cache import cache
from sentry.viewer_context import Actor, ActorType, ViewerContext, encode_viewer_context

# Note: Detailed tests for the implementation of functions in seer/autofix.py
# have been moved to tests/sentry/seer/test_autofix.py
# This file focuses on testing the endpoint behavior rather than the implementation details.

pytestmark = [requires_snuba]


USER_CONTEXT_MAX_LENGTH = 10000

AGENT_TOKEN_SECRET = "test-seer-api-shared-secret-thirty-two-bytes!"
AGENT_TOKEN_FLAG = "organizations:seer-agent-token-flow"


def _user_context_length_calls(mock_distribution: Mock) -> list[Any]:
    return [
        c
        for c in mock_distribution.call_args_list
        if c.args[0] == "seer.autofix.user_context.length"
    ]


DENIAL_REASON_CASES = [
    (CheckSeerCreditsResponse.DENIAL_REASON_NOT_ENOUGH_CREDITS, "not_enough_credits"),
    (CheckSeerCreditsResponse.DENIAL_REASON_DAILY_CAP_EXCEEDED, "daily_cap_exceeded"),
    (CheckSeerCreditsResponse.DENIAL_REASON_UNSPECIFIED, None),
]


@override_settings(SENTRY_SELF_HOSTED=False)
class GroupAutofixEndpointTest(APITestCase, SnubaTestCase):
    def _get_url(self, group_id: int) -> str:
        return f"/api/0/organizations/{self.organization.slug}/issues/{group_id}/autofix/"

    def setUp(self) -> None:
        super().setUp()
        self.organization.update_option("sentry:gen_ai_consent_v2024_11_14", True)
        self.organization.flags.allow_joinleave = True
        self.organization.save()

        # The kickoff setup guard mirrors the frontend gate; POST tests assume a
        # configured org/project. Default the checks to pass and flip them in the
        # guard-specific tests.
        self._scm_patcher = patch(
            "sentry.seer.endpoints.group_ai_autofix.has_supported_scm_integration",
            return_value=True,
        )
        self.mock_has_scm = self._scm_patcher.start()
        self.addCleanup(self._scm_patcher.stop)
        self._repos_patcher = patch(
            "sentry.seer.endpoints.group_ai_autofix.has_project_connected_repos",
            return_value=True,
        )
        self.mock_has_repos = self._repos_patcher.start()
        self.addCleanup(self._repos_patcher.stop)

    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_agent_state")
    def test_get_returns_state(self, mock_get_explorer_state: MagicMock) -> None:
        group = self.create_group()
        mock_get_explorer_state.return_value = None

        self.login_as(user=self.user)
        response = self.client.get(self._get_url(group.id), format="json")

        assert response.status_code == 200, response.data
        mock_get_explorer_state.assert_called_once_with(group.organization, group.id)

    def _create_run(self, group: Group, *, state_id: int, source: str, minutes_ago: int) -> None:
        run = self.create_seer_run(
            organization=self.organization,
            seer_run_state_id=state_id,
            last_triggered_at=timezone.now() - timedelta(minutes=minutes_ago),
        )
        self.create_seer_agent_run(run=run, source=source, group=group, project=group.project)

    def _state(self, run_id: int, *, single_run: bool) -> SeerRunState:
        return SeerRunState(
            run_id=run_id,
            blocks=[],
            status="completed",
            updated_at="2023-07-18T12:00:00Z",
            metadata={"feature_id": SINGLE_RUN_FEATURE_ID} if single_run else None,
        )

    @patch("sentry.seer.agent.client.SeerAgentClient.get_run")
    def test_get_returns_newer_single_run_over_older_step_run(
        self, mock_get_run: MagicMock
    ) -> None:
        group = self.create_group()
        self._create_run(group, state_id=1, source="autofix", minutes_ago=10)
        self._create_run(group, state_id=2, source=SINGLE_RUN_FEATURE_ID, minutes_ago=1)
        mock_get_run.side_effect = lambda run_id, **_: self._state(run_id, single_run=run_id == 2)

        self.login_as(user=self.user)
        response = self.client.get(self._get_url(group.id), format="json")

        assert response.status_code == 200, response.data
        assert response.data["autofix"]["run_id"] == 2
        assert response.data["autofix"]["feature_id"] == SINGLE_RUN_FEATURE_ID

    def _step_prompt_state(self) -> SeerRunState:
        state = self._state(1, single_run=False)
        state.blocks = [
            MemoryBlock(
                id="b0",
                message=Message(
                    role="user", content="Analyze issue ABC-1 ...", metadata={"step": "root_cause"}
                ),
                timestamp="2023-07-18T12:00:00Z",
            )
        ]
        return state

    @patch("sentry.seer.agent.client.SeerAgentClient.get_run")
    def test_get_hides_the_autofix_prompt_from_customers(self, mock_get_run: MagicMock) -> None:
        group = self.create_group()
        self._create_run(group, state_id=1, source="autofix", minutes_ago=1)
        mock_get_run.return_value = self._step_prompt_state()

        self.login_as(user=self.user)
        response = self.client.get(self._get_url(group.id), format="json")

        assert response.status_code == 200, response.data
        content = response.data["autofix"]["blocks"][0]["message"]["content"]
        assert content == AUTOFIX_PROMPT_PLACEHOLDER

    @patch("sentry.seer.agent.client.SeerAgentClient.get_run")
    def test_get_shows_the_autofix_prompt_to_superusers(self, mock_get_run: MagicMock) -> None:
        group = self.create_group()
        self._create_run(group, state_id=1, source="autofix", minutes_ago=1)
        mock_get_run.return_value = self._step_prompt_state()
        superuser = self.create_user(is_superuser=True)
        self.create_member(organization=self.organization, user=superuser, role="owner")

        self.login_as(user=superuser, superuser=True)
        response = self.client.get(self._get_url(group.id), format="json")

        assert response.status_code == 200, response.data
        content = response.data["autofix"]["blocks"][0]["message"]["content"]
        assert content == "Analyze issue ABC-1 ..."

    @patch("sentry.seer.agent.client.SeerAgentClient.get_run")
    def test_get_returns_a_single_run_root_cause_as_root_cause(
        self, mock_get_run: MagicMock
    ) -> None:
        group = self.create_group()
        self._create_run(group, state_id=2, source=SINGLE_RUN_FEATURE_ID, minutes_ago=1)
        state = self._state(2, single_run=True)
        state.blocks = [
            MemoryBlock(
                id="b1",
                message=Message(role="assistant", content="Found it."),
                timestamp="2023-07-18T12:00:00Z",
                artifacts=[
                    Artifact(
                        key="single_run_root_cause",
                        data={"headline": "Regex rejects ids", "cause": "Too strict."},
                        reason="",
                    )
                ],
            )
        ]
        mock_get_run.return_value = state

        self.login_as(user=self.user)
        response = self.client.get(self._get_url(group.id), format="json")

        assert response.status_code == 200, response.data
        (artifact,) = response.data["autofix"]["blocks"][0]["artifacts"]
        assert artifact["key"] == "root_cause"
        assert artifact["data"] == {"headline": "Regex rejects ids", "cause": "Too strict."}

    @patch("sentry.seer.agent.client.SeerAgentClient.get_run")
    def test_get_returns_newer_step_run_with_autofix_feature_id(
        self, mock_get_run: MagicMock
    ) -> None:
        group = self.create_group()
        self._create_run(group, state_id=2, source=SINGLE_RUN_FEATURE_ID, minutes_ago=10)
        self._create_run(group, state_id=1, source="autofix", minutes_ago=1)
        mock_get_run.side_effect = lambda run_id, **_: self._state(run_id, single_run=run_id == 2)

        self.login_as(user=self.user)
        response = self.client.get(self._get_url(group.id), format="json")

        assert response.status_code == 200, response.data
        assert response.data["autofix"]["run_id"] == 1
        assert response.data["autofix"]["feature_id"] == AUTOFIX_FEATURE_ID

    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_agent_state")
    def test_get_forbidden_when_ai_features_hidden(
        self, mock_get_explorer_state: MagicMock
    ) -> None:
        group = self.create_group()
        self.organization.update_option("sentry:hide_ai_features", True)

        self.login_as(user=self.user)
        response = self.client.get(self._get_url(group.id), format="json")

        assert response.status_code == 403
        assert response.data == {"detail": "AI features are disabled for this organization."}
        mock_get_explorer_state.assert_not_called()

    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_agent_state")
    def test_get_includes_sentry_run_id(self, mock_get_explorer_state: MagicMock) -> None:
        group = self.create_group()
        run = self.create_seer_run(organization=self.organization, seer_run_state_id=888)
        mock_get_explorer_state.return_value = SeerRunState(
            run_id=888,
            blocks=[],
            status="completed",
            updated_at="2023-07-18T12:00:00Z",
        )

        self.login_as(user=self.user)
        response = self.client.get(self._get_url(group.id), format="json")

        assert response.status_code == 200, response.data
        assert response.data["autofix"]["run_id"] == 888
        assert response.data["autofix"]["sentry_run_id"] == str(run.uuid)
        assert response.data["autofix"]["failure_reason"] is None

    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_agent_state")
    def test_get_returns_failure_reason_when_run_errors(
        self, mock_get_explorer_state: MagicMock
    ) -> None:
        group = self.create_group()
        mock_get_explorer_state.return_value = SeerRunState(
            run_id=888,
            blocks=[],
            status="error",
            failure_reason="timeout",
            updated_at="2023-07-18T12:00:00Z",
        )

        self.login_as(user=self.user)
        response = self.client.get(self._get_url(group.id), format="json")

        assert response.status_code == 200, response.data
        assert response.data["autofix"]["failure_reason"] == "timeout"

    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_agent_state")
    def test_get_returns_credit_denial_reason_when_out_of_credits(
        self, mock_get_explorer_state: MagicMock
    ) -> None:
        group = self.create_group()
        mock_get_explorer_state.return_value = SeerRunState(
            run_id=888,
            blocks=[],
            status="error",
            failure_reason="out_of_credits",
            credit_denial_reason="daily_cap_exceeded",
            repo_pr_states={
                "owner/repo": RepoPRState(
                    repo_name="owner/repo",
                    pr_creation_status="error",
                    pr_creation_error_code="out_of_credits",
                    # A PR keeps the reason from its own push, which can differ from the run's.
                    credit_denial_reason="not_enough_credits",
                )
            },
            updated_at="2023-07-18T12:00:00Z",
        )

        self.login_as(user=self.user)
        response = self.client.get(self._get_url(group.id), format="json")

        assert response.status_code == 200, response.data
        autofix = response.data["autofix"]
        assert autofix["credit_denial_reason"] == "daily_cap_exceeded"
        assert autofix["repo_pr_states"]["owner/repo"]["credit_denial_reason"] == (
            "not_enough_credits"
        )

    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_agent_state")
    def test_get_reports_pr_iteration_paused(self, mock_get_explorer_state: MagicMock) -> None:
        group = self.create_group()
        run = self.create_seer_run(organization=self.organization, seer_run_state_id=888)
        mock_get_explorer_state.return_value = SeerRunState(
            run_id=888,
            blocks=[],
            status="completed",
            updated_at="2023-07-18T12:00:00Z",
        )
        self.login_as(user=self.user)

        response = self.client.get(self._get_url(group.id), format="json")
        assert response.status_code == 200, response.data
        assert response.data["autofix"]["pr_iteration_paused"] is False
        assert response.data["autofix"]["pr_iteration_pause_reason"] is None

        pause_pr_iteration(
            run_id=888, organization_id=self.organization.id, reason=PauseReason.USER_STOP
        )
        run.refresh_from_db()
        assert run.extras is not None and PAUSED_EXTRA in run.extras

        response = self.client.get(self._get_url(group.id), format="json")
        assert response.status_code == 200, response.data
        assert response.data["autofix"]["pr_iteration_paused"] is True
        assert response.data["autofix"]["pr_iteration_pause_reason"] == "user_stop"

    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_agent_state")
    def test_get_reports_an_errored_pause_apart_from_a_user_stop(
        self, mock_get_explorer_state: MagicMock
    ) -> None:
        group = self.create_group()
        self.create_seer_run(organization=self.organization, seer_run_state_id=888)
        mock_get_explorer_state.return_value = SeerRunState(
            run_id=888,
            blocks=[],
            status="completed",
            updated_at="2023-07-18T12:00:00Z",
        )
        pause_pr_iteration(
            run_id=888, organization_id=self.organization.id, reason=PauseReason.RUN_ERRORED
        )
        self.login_as(user=self.user)

        response = self.client.get(self._get_url(group.id), format="json")

        assert response.status_code == 200, response.data
        assert response.data["autofix"]["pr_iteration_paused"] is True
        assert response.data["autofix"]["pr_iteration_pause_reason"] == "run_errored"

    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_agent_state")
    def test_get_reports_a_reasonless_marker_as_a_user_stop(
        self, mock_get_explorer_state: MagicMock
    ) -> None:
        """Markers written before the reason existed came from `@sentry` stop."""
        group = self.create_group()
        run = self.create_seer_run(organization=self.organization, seer_run_state_id=888)
        run.update(extras={PAUSED_EXTRA: {"paused_at": "2024-01-01T00:00:00Z"}})
        mock_get_explorer_state.return_value = SeerRunState(
            run_id=888,
            blocks=[],
            status="completed",
            updated_at="2023-07-18T12:00:00Z",
        )
        self.login_as(user=self.user)

        response = self.client.get(self._get_url(group.id), format="json")

        assert response.status_code == 200, response.data
        assert response.data["autofix"]["pr_iteration_paused"] is True
        assert response.data["autofix"]["pr_iteration_pause_reason"] == "user_stop"

    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_agent_state")
    def test_get_reports_pr_iteration_not_paused_without_mirror_row(
        self, mock_get_explorer_state: MagicMock
    ) -> None:
        """Legacy runs predating SeerRun mirroring have no row to hold the marker."""
        group = self.create_group()
        mock_get_explorer_state.return_value = SeerRunState(
            run_id=888,
            blocks=[],
            status="completed",
            updated_at="2023-07-18T12:00:00Z",
        )
        self.login_as(user=self.user)

        response = self.client.get(self._get_url(group.id), format="json")

        assert response.status_code == 200, response.data
        assert response.data["autofix"]["sentry_run_id"] is None
        assert response.data["autofix"]["pr_iteration_paused"] is False

    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_agent_state")
    def test_get_reports_pr_iteration_out_of_credits(
        self, mock_get_explorer_state: MagicMock
    ) -> None:
        group = self.create_group()
        self.create_seer_run(organization=self.organization, seer_run_state_id=888)
        mock_get_explorer_state.return_value = SeerRunState(
            run_id=888,
            blocks=[],
            status="completed",
            updated_at="2023-07-18T12:00:00Z",
        )
        self.login_as(user=self.user)

        response = self.client.get(self._get_url(group.id), format="json")
        assert response.status_code == 200, response.data
        assert response.data["autofix"]["pr_iteration_out_of_credits"] is None

        mark_out_of_credits(
            run_id=888, organization_id=self.organization.id, denial_reason="daily_cap_exceeded"
        )

        response = self.client.get(self._get_url(group.id), format="json")
        assert response.status_code == 200, response.data
        assert response.data["autofix"]["pr_iteration_out_of_credits"] == {
            "unfinished_action": None,
            "denial_reason": "daily_cap_exceeded",
        }

    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_agent_state")
    def test_get_does_not_report_the_out_of_credits_state_when_paused(
        self, mock_get_explorer_state: MagicMock
    ) -> None:
        group = self.create_group()
        self.create_seer_run(organization=self.organization, seer_run_state_id=888)
        mock_get_explorer_state.return_value = SeerRunState(
            run_id=888,
            blocks=[
                MemoryBlock(
                    id="iteration-1",
                    message=Message(
                        role="assistant",
                        metadata={
                            "step": AutofixStep.PR_ITERATION.value,
                            "iteration_index": "1",
                            "feedback": "go",
                        },
                    ),
                    timestamp="2023-07-18T12:00:00Z",
                )
            ],
            status="error",
            failure_reason="out_of_credits",
            updated_at="2023-07-18T12:00:00Z",
        )
        mark_out_of_credits(run_id=888, organization_id=self.organization.id)
        self.login_as(user=self.user)

        response = self.client.get(self._get_url(group.id), format="json")
        assert response.status_code == 200, response.data
        assert response.data["autofix"]["pr_iteration_out_of_credits"] == {
            "unfinished_action": "agent_turn",
            "denial_reason": None,
        }

        pause_pr_iteration(
            run_id=888, organization_id=self.organization.id, reason=PauseReason.USER_STOP
        )

        response = self.client.get(self._get_url(group.id), format="json")
        assert response.status_code == 200, response.data
        assert response.data["autofix"]["pr_iteration_out_of_credits"] is None

    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_agent_state")
    def test_get_llm_format_adds_formatted_field(self, mock_get_explorer_state: MagicMock) -> None:
        group = self.create_group()
        mock_get_explorer_state.return_value = SeerRunState(
            run_id=888,
            blocks=[
                MemoryBlock(
                    id="block-1",
                    message=Message(role="assistant", content="", metadata=None),
                    timestamp="2023-07-18T12:00:00Z",
                    artifacts=[
                        Artifact(
                            key="root_cause",
                            reason="",
                            data={
                                "one_line_description": "regex too strict",
                                "five_whys": ["parse fails"],
                                "reproduction_steps": ["call crash()"],
                            },
                        ),
                        Artifact(
                            key="solution",
                            reason="",
                            data={
                                "one_line_summary": "loosen regex",
                                "steps": [{"title": "Update regex", "description": "allow alnum"}],
                            },
                        ),
                    ],
                )
            ],
            status="completed",
            updated_at="2023-07-18T12:00:00Z",
        )

        self.login_as(user=self.user)
        response = self.client.get(self._get_url(group.id) + "?llmFormat=markdown", format="json")

        assert response.status_code == 200, response.data
        assert response.data["formatted"]["format"] == "markdown"
        content = response.data["formatted"]["content"]
        assert "## Root Cause" in content
        assert "regex too strict" in content
        assert "## Solution" in content

    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_agent_state")
    def test_get_handles_block_with_null_metadata(self, mock_get_explorer_state: MagicMock) -> None:
        group = self.create_group()
        mock_get_explorer_state.return_value = SeerRunState(
            run_id=888,
            blocks=[
                MemoryBlock(
                    id="block-1",
                    message=Message(role="assistant", content="No metadata", metadata=None),
                    timestamp="2023-07-18T12:00:00Z",
                )
            ],
            status="completed",
            updated_at="2023-07-18T12:00:00Z",
        )

        self.login_as(user=self.user)
        response = self.client.get(self._get_url(group.id), format="json")

        assert response.status_code == 200, response.data
        assert response.data["autofix"]["blocks"][0]["message"]["metadata"] is None

    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_agent_state")
    def test_get_passes_through_merged_patch_code_url(
        self, mock_get_explorer_state: MagicMock
    ) -> None:
        group = self.create_group()
        code_url = "https://github.com/owner/repo/blob/9f2c4e1a/src/app.py"
        mock_get_explorer_state.return_value = SeerRunState.parse_obj(
            {
                "run_id": 889,
                "blocks": [
                    {
                        "id": "block-1",
                        "message": {"role": "assistant", "content": "Done"},
                        "timestamp": "2023-07-18T12:00:00Z",
                        "merged_file_patches": [
                            {
                                "repo_name": "owner/repo",
                                "patch": {
                                    "path": "src/app.py",
                                    "type": "M",
                                    "added": 1,
                                    "removed": 1,
                                },
                                "diff": "",
                                "code_url": code_url,
                            }
                        ],
                    }
                ],
                "status": "completed",
                "updated_at": "2023-07-18T12:00:00Z",
            }
        )

        self.login_as(user=self.user)
        response = self.client.get(self._get_url(group.id), format="json")

        assert response.status_code == 200, response.data
        (merged_patch,) = response.data["autofix"]["blocks"][0]["merged_file_patches"]
        assert merged_patch["code_url"] == code_url

    @patch("sentry.seer.autofix.pr_iteration.ui_state.get_blocked_pr_iteration_permissions")
    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_agent_state")
    def test_get_no_warnings_when_no_missing_permissions(
        self, mock_get_explorer_state: MagicMock, mock_get_perms: MagicMock
    ) -> None:
        group = self.create_group()
        mock_get_explorer_state.return_value = SeerRunState(
            run_id=888,
            blocks=[],
            status="completed",
            updated_at="2023-07-18T12:00:00Z",
        )
        mock_get_perms.return_value = {}

        self.login_as(user=self.user)
        response = self.client.get(self._get_url(group.id), format="json")

        assert response.status_code == 200, response.data
        assert response.data["autofix"]["warnings"] == []
        mock_get_perms.assert_called_once()

    @patch("sentry.seer.autofix.pr_iteration.ui_state.get_blocked_pr_iteration_permissions")
    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_agent_state")
    def test_get_returns_github_permission_warnings(
        self, mock_get_explorer_state: MagicMock, mock_get_perms: MagicMock
    ) -> None:
        group = self.create_group()
        mock_get_explorer_state.return_value = SeerRunState(
            run_id=888,
            blocks=[],
            status="completed",
            updated_at="2023-07-18T12:00:00Z",
        )
        mock_get_perms.return_value = {
            "getsentry/sentry": MissingGithubPermissions(
                integration=RpcIntegration(
                    id=42,
                    provider="github",
                    external_id="9999",
                    name="octocat",
                    metadata={},
                    status=0,
                ),
                repository_id=1,
                missing_tiers=[PR_ITERATION_TIER],
            )
        }

        self.login_as(user=self.user)
        response = self.client.get(self._get_url(group.id), format="json")

        assert response.status_code == 200, response.data
        assert response.data["autofix"]["warnings"] == [
            {
                "warning_type": "github_app_permissions",
                "repo_name": "getsentry/sentry",
                "installation_id": "9999",
                "installation_url": "https://github.com/settings/installations/9999/permissions/update",
            }
        ]

    @patch("sentry.seer.autofix.pr_iteration.ui_state.get_blocked_pr_iteration_permissions")
    @patch("sentry.seer.autofix.pr_iteration.ui_state.peek_queued_and_in_flight_autofix_feedback")
    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_agent_state")
    def test_actionable_feedback_reads_the_consume_decision(
        self, mock_get_explorer_state: MagicMock, mock_peek: MagicMock, mock_get_perms: MagicMock
    ) -> None:
        """``should_consume`` returns a Decision, which is always truthy; only
        ``.ok`` says whether the feedback would actually have been used."""
        group = self.create_group()
        mock_get_explorer_state.return_value = SeerRunState(
            run_id=888,
            blocks=[],
            status="completed",
            updated_at="2023-07-18T12:00:00Z",
        )
        mock_get_perms.return_value = {}
        feedback = Feedback(source=UserUIFeedbackSource(user_id=self.user.id, user_feedback="go"))
        mock_peek.return_value = (
            [
                QueuedAutofixFeedback(
                    organization_id=self.organization.id,
                    group_id=group.id,
                    feedback=feedback,
                    referrer=AutofixReferrer.GROUP_AUTOFIX_ENDPOINT,
                )
            ],
            [],
        )
        self.login_as(user=self.user)

        for ok in (False, True):
            with patch.object(
                type(feedback.source),
                "should_consume",
                return_value=Decision(ok=ok, reason="test"),
            ):
                response = self.client.get(self._get_url(group.id), format="json")

            assert response.status_code == 200, response.data
            assert mock_get_perms.call_args.kwargs["has_actionable_feedback"] is ok

    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_post_triggers_autofix_agent(self, mock_trigger_explorer: MagicMock) -> None:
        group = self.create_group()
        run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        mock_trigger_explorer.return_value = run

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id),
            data={"step": "root_cause"},
            format="json",
        )

        assert response.status_code == 202, response.data
        assert response.data["run_id"] == 123
        mock_trigger_explorer.assert_called_once()

    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_agent_state")
    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_post_new_run_returns_409_while_latest_run_processing(
        self, mock_trigger_explorer: MagicMock, mock_agent_state: MagicMock
    ) -> None:
        group = self.create_group()
        mock_agent_state.return_value = SeerRunState(
            run_id=123, blocks=[], status="processing", updated_at="2024-01-01T00:00:00Z"
        )

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id), data={"step": "root_cause"}, format="json"
        )

        assert response.status_code == 409, response.data
        assert response.data["code"] == "run_in_flight"
        assert response.data["run_id"] == 123
        assert cache.get(f"autofix:new-run:{group.id}") is None
        mock_trigger_explorer.assert_not_called()

    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_agent_state")
    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_post_new_run_starts_when_latest_run_finished(
        self, mock_trigger_explorer: MagicMock, mock_agent_state: MagicMock
    ) -> None:
        group = self.create_group()
        mock_trigger_explorer.return_value = self.create_seer_run(
            organization=self.organization, seer_run_state_id=124
        )
        mock_agent_state.return_value = self._state(123, single_run=False)

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id), data={"step": "root_cause"}, format="json"
        )

        assert response.status_code == 202, response.data
        mock_trigger_explorer.assert_called_once()

    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_agent_state")
    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_post_new_run_starts_when_latest_state_lookup_fails(
        self, mock_trigger_explorer: MagicMock, mock_agent_state: MagicMock
    ) -> None:
        group = self.create_group()
        mock_trigger_explorer.return_value = self.create_seer_run(
            organization=self.organization, seer_run_state_id=124
        )
        mock_agent_state.side_effect = SeerPermissionError("boom")

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id), data={"step": "root_cause"}, format="json"
        )

        assert response.status_code == 202, response.data
        mock_trigger_explorer.assert_called_once()

    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_agent_state", return_value=None)
    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_post_new_run_returns_409_when_another_start_is_claimed(
        self, mock_trigger_explorer: MagicMock, mock_agent_state: MagicMock
    ) -> None:
        group = self.create_group()
        cache.set(f"autofix:new-run:{group.id}", True, 10)

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id), data={"step": "root_cause"}, format="json"
        )

        assert response.status_code == 409, response.data
        assert response.data["code"] == "run_in_flight"
        assert response.data["run_id"] is None
        assert response.data["sentry_run_id"] is None
        mock_agent_state.assert_not_called()
        mock_trigger_explorer.assert_not_called()

    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_agent_state", return_value=None)
    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_post_new_run_releases_claim_when_start_fails(
        self, mock_trigger_explorer: MagicMock, mock_agent_state: MagicMock
    ) -> None:
        group = self.create_group()
        mock_trigger_explorer.side_effect = NoSeerQuotaException()

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id), data={"step": "root_cause"}, format="json"
        )

        assert response.status_code == 402, response.data
        assert cache.get(f"autofix:new-run:{group.id}") is None

    def _mint_agent_token(self) -> str:
        self.login_as(user=self.user)
        response = self.client.post(
            f"/api/0/organizations/{self.organization.slug}/agent/token/",
            data={"sessionId": "agent-session"},
            format="json",
        )
        assert response.status_code == 200, response.content
        token = response.data["token"]
        if not isinstance(token, str):
            raise TypeError("Agent token endpoint returned no token")
        return token

    @override_settings(SEER_API_SHARED_SECRET=AGENT_TOKEN_SECRET)
    @with_feature(AGENT_TOKEN_FLAG)
    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_post_agent_token_runs_analysis_without_approval(
        self, mock_trigger_explorer: MagicMock
    ) -> None:
        group = self.create_group()
        run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        mock_trigger_explorer.return_value = run
        token = self._mint_agent_token()

        response = self.client.post(
            self._get_url(group.id),
            data={"step": "root_cause"},
            format="json",
            HTTP_AUTHORIZATION=f"Bearer {token}",
        )

        assert response.status_code == 202, response.data
        mock_trigger_explorer.assert_called_once()

    @override_settings(SEER_API_SHARED_SECRET=AGENT_TOKEN_SECRET)
    @with_feature(AGENT_TOKEN_FLAG)
    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_push_changes")
    def test_post_agent_token_open_pr_requires_approval(self, mock_push_changes: MagicMock) -> None:
        group = self.create_group()
        token = self._mint_agent_token()

        response = self.client.post(
            self._get_url(group.id),
            data={"step": "open_pr", "run_id": 123},
            format="json",
            HTTP_AUTHORIZATION=f"Bearer {token}",
        )

        assert response.status_code == 403, response.data
        assert (
            response["WWW-Authenticate"] == 'Bearer error="insufficient_scope", scope="event:write"'
        )
        mock_push_changes.assert_not_called()

    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_push_changes")
    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_post_seer_write_token_runs_analysis_but_cannot_open_pr(
        self, mock_trigger_explorer: MagicMock, mock_push_changes: MagicMock
    ) -> None:
        group = self.create_group()
        run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        mock_trigger_explorer.return_value = run
        token = self.create_user_auth_token(user=self.user, scope_list=["seer:write"])
        bearer = token.plaintext_token

        analysis = self.client.post(
            self._get_url(group.id),
            data={"step": "root_cause"},
            format="json",
            HTTP_AUTHORIZATION=f"Bearer {bearer}",
        )
        open_pr = self.client.post(
            self._get_url(group.id),
            data={"step": "open_pr", "run_id": 123},
            format="json",
            HTTP_AUTHORIZATION=f"Bearer {bearer}",
        )

        assert analysis.status_code == 202, analysis.data
        assert open_pr.status_code == 403, open_pr.data
        assert (
            open_pr["WWW-Authenticate"] == 'Bearer error="insufficient_scope", scope="event:write"'
        )
        mock_push_changes.assert_not_called()

    def _seer_write_bearer(self) -> str:
        token = self.create_user_auth_token(user=self.user, scope_list=["seer:write"])
        return f"Bearer {token.plaintext_token}"

    def _run_state(self, run_id: int, stopping_point: str | None) -> SeerRunState:
        return SeerRunState(
            run_id=run_id,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
            repo_pr_states={},
            metadata={"stopping_point": stopping_point} if stopping_point else None,
        )

    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_post_seer_write_token_handoff_stopping_point_requires_event_write(
        self, mock_trigger_explorer: MagicMock
    ) -> None:
        # Root cause headed past itself can hand off to an external coding agent on completion.
        group = self.create_group()
        bearer = self._seer_write_bearer()

        for stopping_point in ("solution", "code_changes"):
            response = self.client.post(
                self._get_url(group.id),
                data={"stopping_point": stopping_point},
                format="json",
                HTTP_AUTHORIZATION=bearer,
            )

            assert response.status_code == 403, (stopping_point, response.data)
            assert (
                response["WWW-Authenticate"]
                == 'Bearer error="insufficient_scope", scope="event:write"'
            )
        mock_trigger_explorer.assert_not_called()

    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_post_seer_write_token_single_run_on_open_pr_project_needs_publish_scope(
        self, mock_trigger_explorer: MagicMock
    ) -> None:
        group = self.create_group()
        group.project.update_option("sentry:seer_automated_run_stopping_point", "open_pr")
        group.project.update_option("sentry:autofix_automation_tuning", "medium")

        with self.feature("organizations:autofix-single-run"):
            response = self.client.post(
                self._get_url(group.id),
                data={},
                format="json",
                HTTP_AUTHORIZATION=self._seer_write_bearer(),
            )

        assert response.status_code == 403, response.data
        assert (
            response["WWW-Authenticate"] == 'Bearer error="insufficient_scope", scope="event:write"'
        )
        mock_trigger_explorer.assert_not_called()

    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_post_member_single_run_on_open_pr_project_starts(
        self, mock_trigger_explorer: MagicMock
    ) -> None:
        group = self.create_group()
        group.project.update_option("sentry:seer_automated_run_stopping_point", "open_pr")
        group.project.update_option("sentry:autofix_automation_tuning", "medium")
        mock_trigger_explorer.return_value = self.create_seer_run(
            organization=self.organization, seer_run_state_id=123
        )

        self.login_as(user=self.user)
        with self.feature("organizations:autofix-single-run"):
            response = self.client.post(self._get_url(group.id), data={}, format="json")

        assert response.status_code == 202, response.data
        mock_trigger_explorer.assert_called_once()

    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_post_seer_write_token_single_run_on_open_pr_project_with_automation_off(
        self, mock_trigger_explorer: MagicMock
    ) -> None:
        group = self.create_group()
        group.project.update_option("sentry:seer_automated_run_stopping_point", "open_pr")
        group.project.update_option("sentry:autofix_automation_tuning", "off")
        mock_trigger_explorer.return_value = self.create_seer_run(
            organization=self.organization, seer_run_state_id=123
        )

        with self.feature("organizations:autofix-single-run"):
            response = self.client.post(
                self._get_url(group.id),
                data={},
                format="json",
                HTTP_AUTHORIZATION=self._seer_write_bearer(),
            )

        assert response.status_code == 202, response.data
        mock_trigger_explorer.assert_called_once()

    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_agent_state", return_value=None)
    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_post_kickoff_reports_single_run(
        self, mock_trigger_explorer: MagicMock, mock_agent_state: MagicMock
    ) -> None:
        group = self.create_group()
        run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        self.create_seer_agent_run(run=run, source=SINGLE_RUN_FEATURE_ID, group=group)
        mock_trigger_explorer.return_value = run

        self.login_as(user=self.user)
        response = self.client.post(self._get_url(group.id), data={}, format="json")

        assert response.status_code == 202, response.data
        assert response.data["feature_id"] == SINGLE_RUN_FEATURE_ID

    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_agent_state", return_value=None)
    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_post_kickoff_reports_step_run(
        self, mock_trigger_explorer: MagicMock, mock_agent_state: MagicMock
    ) -> None:
        group = self.create_group()
        run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        self.create_seer_agent_run(run=run, source="autofix", group=group)
        mock_trigger_explorer.return_value = run

        self.login_as(user=self.user)
        response = self.client.post(self._get_url(group.id), data={}, format="json")

        assert response.status_code == 202, response.data
        assert response.data["feature_id"] == AUTOFIX_FEATURE_ID

    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_run_state")
    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_post_seer_write_token_continuing_run_gates_on_stored_stopping_point(
        self, mock_trigger_explorer: MagicMock, mock_run_state: MagicMock
    ) -> None:
        # The request names no stopping point, but the run keeps the one it started with.
        group = self.create_group()
        self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        bearer = self._seer_write_bearer()

        for step, stored_stopping_point in (
            ("solution", "open_pr"),
            ("root_cause", "code_changes"),
        ):
            mock_run_state.return_value = self._run_state(123, stored_stopping_point)
            response = self.client.post(
                self._get_url(group.id),
                data={"step": step, "run_id": 123},
                format="json",
                HTTP_AUTHORIZATION=bearer,
            )

            assert response.status_code == 403, (step, response.data)
            assert (
                response["WWW-Authenticate"]
                == 'Bearer error="insufficient_scope", scope="event:write"'
            )
        mock_trigger_explorer.assert_not_called()

    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_run_state")
    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_post_seer_write_token_continues_analysis_without_event_write(
        self, mock_trigger_explorer: MagicMock, mock_run_state: MagicMock
    ) -> None:
        # Steps past root cause on a run that stops at code changes never leave Sentry.
        group = self.create_group()
        run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        mock_trigger_explorer.return_value = run
        mock_run_state.return_value = self._run_state(123, "code_changes")
        bearer = self._seer_write_bearer()

        for step in ("solution", "code_changes"):
            response = self.client.post(
                self._get_url(group.id),
                data={"step": step, "run_id": 123},
                format="json",
                HTTP_AUTHORIZATION=bearer,
            )

            assert response.status_code == 202, (step, response.data)
        assert mock_trigger_explorer.call_count == 2

    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_post_forbidden_when_ai_features_hidden(self, mock_trigger_explorer: MagicMock) -> None:
        group = self.create_group()
        self.organization.update_option("sentry:hide_ai_features", True)

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id),
            data={"step": "root_cause"},
            format="json",
        )

        assert response.status_code == 403
        assert response.data == {"detail": "AI features are disabled for this organization."}
        mock_trigger_explorer.assert_not_called()

    @patch("sentry.seer.endpoints.group_ai_autofix.metrics.distribution")
    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_post_user_context_at_limit_is_accepted_and_measured(
        self, mock_trigger_explorer: MagicMock, mock_distribution: MagicMock
    ) -> None:
        group = self.create_group()
        run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        mock_trigger_explorer.return_value = run

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id),
            data={"step": "root_cause", "user_context": "x" * USER_CONTEXT_MAX_LENGTH},
            format="json",
        )

        assert response.status_code == 202, response.data
        mock_trigger_explorer.assert_called_once()
        assert _user_context_length_calls(mock_distribution) == [
            call(
                "seer.autofix.user_context.length",
                USER_CONTEXT_MAX_LENGTH,
                sample_rate=1.0,
            )
        ]

    @patch("sentry.seer.endpoints.group_ai_autofix.metrics.distribution")
    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_post_user_context_over_limit_is_rejected_and_measured(
        self, mock_trigger_explorer: MagicMock, mock_distribution: MagicMock
    ) -> None:
        group = self.create_group()

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id),
            data={"step": "root_cause", "userContext": "x" * (USER_CONTEXT_MAX_LENGTH + 1)},
            format="json",
        )

        assert response.status_code == 400, response.data
        mock_trigger_explorer.assert_not_called()
        assert _user_context_length_calls(mock_distribution) == [
            call(
                "seer.autofix.user_context.length",
                USER_CONTEXT_MAX_LENGTH + 1,
                sample_rate=1.0,
            )
        ]

    @patch("sentry.seer.endpoints.group_ai_autofix.metrics.distribution")
    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_post_without_user_context_records_no_length(
        self, mock_trigger_explorer: MagicMock, mock_distribution: MagicMock
    ) -> None:
        group = self.create_group()
        run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        mock_trigger_explorer.return_value = run

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id),
            data={"step": "root_cause"},
            format="json",
        )

        assert response.status_code == 202, response.data
        assert _user_context_length_calls(mock_distribution) == []

    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_post_kickoff_requires_scm_integration(self, mock_trigger_explorer: MagicMock) -> None:
        group = self.create_group()
        self.mock_has_scm.return_value = False

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id),
            data={"step": "root_cause"},
            format="json",
        )

        assert response.status_code == 409, response.data
        assert response.data["code"] == "scm_integration_required"
        mock_trigger_explorer.assert_not_called()

    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_post_kickoff_requires_project_repos(self, mock_trigger_explorer: MagicMock) -> None:
        group = self.create_group()
        self.mock_has_repos.return_value = False

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id),
            data={"step": "root_cause"},
            format="json",
        )

        assert response.status_code == 409, response.data
        assert response.data["code"] == "repos_not_linked"
        mock_trigger_explorer.assert_not_called()

    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_post_kickoff_legacy_seer_org_allowed_without_setup(
        self, mock_trigger_explorer: MagicMock
    ) -> None:
        """Legacy seer-added orgs skip the setup gate, mirroring AutofixContent."""
        group = self.create_group()
        run = self.create_seer_run(organization=self.organization, seer_run_state_id=777)
        mock_trigger_explorer.return_value = run

        self.mock_has_scm.return_value = False
        self.mock_has_repos.return_value = False

        with with_feature("organizations:seer-added"):
            self.login_as(user=self.user)
            response = self.client.post(
                self._get_url(group.id),
                data={"step": "root_cause"},
                format="json",
            )

        assert response.status_code == 202, response.data
        assert response.data["run_id"] == 777
        mock_trigger_explorer.assert_called_once()

    @override_settings(SEER_API_SHARED_SECRET=AGENT_TOKEN_SECRET)
    @with_feature("organizations:service-accounts")
    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_post_service_account_starts_run_without_user(
        self, mock_trigger_explorer: MagicMock
    ) -> None:
        group = self.create_group()
        mock_trigger_explorer.return_value = self.create_seer_run(
            organization=self.organization, seer_run_state_id=777
        )
        service_account = self.create_service_account(
            organization=self.organization,
            scope_list=["event:write", "org:read", "project:read"],
            project_ids=[group.project_id],
        )
        viewer_context = encode_viewer_context(
            ViewerContext(
                actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=service_account.id),
                organization_id=self.organization.id,
            ),
            key=AGENT_TOKEN_SECRET,
        )

        response = self.client.post(
            self._get_url(group.id),
            data={"step": "root_cause"},
            format="json",
            HTTP_X_VIEWER_CONTEXT=viewer_context,
        )

        assert response.status_code == 202, response.data
        assert mock_trigger_explorer.call_args.kwargs["user"] is None

    @with_feature("organizations:service-accounts")
    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_post_service_account_token_is_user_required(
        self, mock_trigger_explorer: MagicMock
    ) -> None:
        group = self.create_group()
        service_account = self.create_service_account(
            organization=self.organization,
            scope_list=["event:write", "org:read", "project:read"],
            project_ids=[group.project_id],
        )
        token_str = generate_token(self.organization.slug, "https://test-region.sentry.io")
        stored = stored_token_fields(token_str)
        with assume_test_silo_mode(SiloMode.CONTROL), outbox_runner():
            ServiceAccountToken.objects.create(
                service_account=service_account,
                organization_id=self.organization.id,
                name="ci",
                token_hashed=stored.token_hashed,
                token_last_characters=stored.token_last_characters,
                scope_list=["event:write", "org:read", "project:read"],
                created_by=self.user,
            )

        response = self.client.post(
            self._get_url(group.id),
            data={"step": "root_cause"},
            format="json",
            HTTP_AUTHORIZATION=f"Bearer {token_str}",
        )

        assert response.status_code == 403, response.data
        assert response.data["detail"]["code"] == "user-required"
        mock_trigger_explorer.assert_not_called()

    @patch("sentry.seer.endpoints.utils.sentry_sdk.metrics.count")
    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_post_kickoff_returns_sentry_run_id(
        self, mock_trigger_explorer: MagicMock, mock_count: MagicMock
    ) -> None:
        group = self.create_group()
        run = self.create_seer_run(organization=self.organization, seer_run_state_id=777)
        mock_trigger_explorer.return_value = run

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id), data={"step": "root_cause"}, format="json"
        )

        assert response.status_code == 202, response.data
        assert response.data == {
            "run_id": 777,
            "sentry_run_id": str(run.uuid),
            "feature_id": AUTOFIX_FEATURE_ID,
        }
        assert not any(
            c.args[0] == "seer.run.manual_continuation" for c in mock_count.call_args_list
        )

    @patch("sentry.seer.endpoints.utils.sentry_sdk.metrics.count")
    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_run_state")
    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_post_continue_with_sentry_run_id_resolves_to_numeric_id(
        self, mock_trigger_explorer: MagicMock, mock_run_state: MagicMock, mock_count: MagicMock
    ) -> None:
        group = self.create_group()
        run = self.create_seer_run(organization=self.organization, seer_run_state_id=555)
        mock_trigger_explorer.return_value = run
        mock_run_state.return_value = SeerRunState(
            run_id=555,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
            repo_pr_states={},
            billing_feature=SEER_BILLING_FEATURE_AUTOFIX_AGENTIC_TRIAGE,
        )

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id),
            data={"step": "solution", "sentry_run_id": str(run.uuid)},
            format="json",
        )

        assert response.status_code == 202, response.data
        assert response.data == {
            "run_id": 555,
            "sentry_run_id": str(run.uuid),
            "feature_id": AUTOFIX_FEATURE_ID,
        }
        assert mock_trigger_explorer.call_args.kwargs["run_id"] == 555
        mock_count.assert_any_call(
            "seer.run.manual_continuation",
            1,
            attributes={"org_id": str(self.organization.id), "run_id": "555"},
        )
        assert (
            mock_trigger_explorer.call_args.kwargs["billing_feature"]
            == SEER_BILLING_FEATURE_AUTOFIX_AGENTIC_TRIAGE
        )

    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_run_state")
    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_post_continue_with_numeric_run_id_still_works(
        self, mock_trigger_explorer: MagicMock, mock_run_state: MagicMock
    ) -> None:
        """The legacy numeric run_id field keeps working unchanged."""
        group = self.create_group()
        run = self.create_seer_run(organization=self.organization, seer_run_state_id=321)
        mock_trigger_explorer.return_value = run
        mock_run_state.return_value = SeerRunState(
            run_id=321,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
            repo_pr_states={},
        )

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id),
            data={"step": "solution", "run_id": 321},
            format="json",
        )

        assert response.status_code == 202, response.data
        assert response.data == {
            "run_id": 321,
            "sentry_run_id": str(run.uuid),
            "feature_id": AUTOFIX_FEATURE_ID,
        }
        assert mock_trigger_explorer.call_args.kwargs["run_id"] == 321

    @patch("sentry.seer.endpoints.utils.sentry_sdk.metrics.count")
    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_run_state")
    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_post_continue_while_processing_returns_409_with_the_run_in_flight(
        self, mock_trigger_explorer: MagicMock, mock_run_state: MagicMock, mock_count: MagicMock
    ) -> None:
        """A step posted while one is still running is refused, and names the live run.

        Even a truncating re-run stays out: it would delete the blocks the live
        worker is still writing.
        """
        group = self.create_group()
        run = self.create_seer_run(organization=self.organization, seer_run_state_id=555)
        mock_run_state.return_value = SeerRunState(
            run_id=555,
            blocks=[],
            status="processing",
            updated_at="2024-01-01T00:00:00Z",
            repo_pr_states={},
        )

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id),
            data={"step": "root_cause", "sentry_run_id": str(run.uuid), "insert_index": 0},
            format="json",
        )

        assert response.status_code == 409, response.data
        assert response.data["code"] == "run_in_flight"
        assert response.data["run_id"] == 555
        assert response.data["sentry_run_id"] == str(run.uuid)
        mock_trigger_explorer.assert_not_called()
        assert not any(
            c.args[0] == "seer.run.manual_continuation" for c in mock_count.call_args_list
        )

    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_run_state")
    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_post_kickoff_does_not_look_up_a_run(
        self, mock_trigger_explorer: MagicMock, mock_run_state: MagicMock
    ) -> None:
        """Without a run id there is nothing to be in flight, so no lookup is made."""
        group = self.create_group()
        run = self.create_seer_run(organization=self.organization, seer_run_state_id=777)
        mock_trigger_explorer.return_value = run

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id), data={"step": "root_cause"}, format="json"
        )

        assert response.status_code == 202, response.data
        mock_run_state.assert_not_called()
        mock_trigger_explorer.assert_called_once()

    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_post_continue_with_unknown_sentry_run_id_returns_404(
        self, mock_trigger_explorer: MagicMock
    ) -> None:
        group = self.create_group()

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id),
            data={"step": "solution", "sentry_run_id": str(uuid.uuid4())},
            format="json",
        )

        assert response.status_code == 404, response.data
        mock_trigger_explorer.assert_not_called()

    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_post_continue_with_garbage_sentry_run_id_returns_400(
        self, mock_trigger_explorer: MagicMock
    ) -> None:
        group = self.create_group()

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id),
            data={"step": "solution", "sentry_run_id": "not-a-real-id"},
            format="json",
        )

        assert response.status_code == 400, response.data
        mock_trigger_explorer.assert_not_called()

    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_post_from_mcp_defaults_referrer_to_mcp(self, mock_trigger_explorer: MagicMock) -> None:
        """A request from the Sentry MCP server defaults the referrer to api.mcp."""
        group = self.create_group()
        run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        mock_trigger_explorer.return_value = run

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id),
            data={"step": "root_cause"},
            format="json",
            headers={
                "user-agent": "sentry-mcp/0.35.0 (https://mcp.sentry.dev)",
                "X-Sentry-MCP-Client-Family": "cursor",
            },
        )

        assert response.status_code == 202, response.data
        assert mock_trigger_explorer.call_args.kwargs["referrer"] == AutofixReferrer.MCP

    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_post_explicit_referrer_overrides_mcp_default(
        self, mock_trigger_explorer: MagicMock
    ) -> None:
        """An explicitly supplied referrer takes precedence over the MCP default."""
        group = self.create_group()
        run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        mock_trigger_explorer.return_value = run

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id),
            data={"step": "root_cause", "referrer": AutofixReferrer.AGENTIC_TRIAGE.value},
            format="json",
            headers={"user-agent": "sentry-mcp/0.35.0 (https://mcp.sentry.dev)"},
        )

        assert response.status_code == 202, response.data
        assert mock_trigger_explorer.call_args.kwargs["referrer"] == AutofixReferrer.AGENTIC_TRIAGE
        assert mock_trigger_explorer.call_args.kwargs["billing_feature"] == (
            SEER_BILLING_FEATURE_AUTOFIX_HEADLESS
        )

    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_post_seer_explorer_referrer_is_recognized(
        self, mock_trigger_explorer: MagicMock
    ) -> None:
        """Seer Explorer's autofix lib sends this literal, so it must not degrade to UNKNOWN."""
        group = self.create_group()
        run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        mock_trigger_explorer.return_value = run

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id),
            data={"step": "root_cause", "referrer": "seer_explorer"},
            format="json",
        )

        assert response.status_code == 202, response.data
        assert mock_trigger_explorer.call_args.kwargs["referrer"] == AutofixReferrer.SEER_EXPLORER

    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_stopping_point(self, mock_trigger_explorer: MagicMock) -> None:
        """Stopping point forces the step to be root_cause"""
        group = self.create_group()
        run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        mock_trigger_explorer.return_value = run

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id),
            data={"step": "coding_agent_handoff", "stopping_point": "code_changes"},
            format="json",
        )

        assert response.status_code == 202, response.data
        assert response.data["run_id"] == 123
        mock_trigger_explorer.assert_called_once_with(
            group=group,
            step=AutofixStep.ROOT_CAUSE,
            referrer=AutofixReferrer.GROUP_AUTOFIX_ENDPOINT,
            billing_feature=SEER_BILLING_FEATURE_AUTOFIX_WEB,
            stopping_point=AutofixStoppingPoint.CODE_CHANGES,
            run_id=None,
            user_context=None,
            insert_index=None,
            user=ANY,
            actor_user_id=None,
        )

    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_run_state")
    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_insert_index_passed_through(
        self, mock_trigger_explorer: MagicMock, mock_run_state: MagicMock
    ) -> None:
        """POST passes insert_index to trigger_autofix_agent for retry-from-step."""
        group = self.create_group()
        run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        mock_trigger_explorer.return_value = run
        mock_run_state.return_value = SeerRunState(
            run_id=42,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
            repo_pr_states={},
        )

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id),
            data={"step": "solution", "run_id": 42, "insert_index": 3},
            format="json",
        )

        assert response.status_code == 202, response.data
        mock_trigger_explorer.assert_called_once_with(
            group=group,
            step=AutofixStep.SOLUTION,
            referrer=AutofixReferrer.GROUP_AUTOFIX_ENDPOINT,
            billing_feature=SEER_BILLING_FEATURE_UNSPECIFIED,
            stopping_point=None,
            run_id=42,
            user_context=None,
            insert_index=3,
            user=ANY,
            actor_user_id=self.user.id,
        )

    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_run_state")
    def test_insert_index_rejected_when_pr_exists(
        self, mock_run_state: MagicMock, mock_trigger_explorer: MagicMock
    ) -> None:
        """A re-run is refused once the run has opened a PR."""
        group = self.create_group()
        mock_run_state.return_value = SeerRunState(
            run_id=42,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
            repo_pr_states={"owner/repo": RepoPRState(repo_name="owner/repo")},
        )

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id),
            data={"step": "solution", "run_id": 42, "insert_index": 3},
            format="json",
        )

        assert response.status_code == 409, response.data
        mock_trigger_explorer.assert_not_called()

    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_run_state")
    def test_insert_index_allowed_when_pr_creation_failed(
        self, mock_run_state: MagicMock, mock_trigger_explorer: MagicMock
    ) -> None:
        """A push that failed stranded no PR, so the re-run is allowed."""
        group = self.create_group()
        mock_trigger_explorer.return_value = self.create_seer_run(
            organization=self.organization, seer_run_state_id=42
        )
        mock_run_state.return_value = SeerRunState(
            run_id=42,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
            repo_pr_states={
                "owner/repo": RepoPRState(
                    repo_name="owner/repo",
                    pr_creation_status="error",
                )
            },
        )

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id),
            data={"step": "code_changes", "run_id": 42, "insert_index": 3},
            format="json",
        )

        assert response.status_code == 202, response.data
        mock_trigger_explorer.assert_called_once()
        assert mock_trigger_explorer.call_args.kwargs["actor_user_id"] == self.user.id

    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_run_state")
    def test_insert_index_rejected_when_push_failed_onto_open_pr(
        self, mock_run_state: MagicMock, mock_trigger_explorer: MagicMock
    ) -> None:
        """A push onto an already-open PR can fail, and that PR is still stranded."""
        group = self.create_group()
        mock_run_state.return_value = SeerRunState(
            run_id=42,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
            repo_pr_states={
                "owner/repo": RepoPRState(
                    repo_name="owner/repo",
                    pr_number=7,
                    pr_url="https://github.com/owner/repo/pull/7",
                    pr_creation_status="error",
                )
            },
        )

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id),
            data={"step": "solution", "run_id": 42, "insert_index": 3},
            format="json",
        )

        assert response.status_code == 409, response.data
        mock_trigger_explorer.assert_not_called()

    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_run_state")
    def test_insert_index_unknown_run_returns_404(
        self, mock_run_state: MagicMock, mock_trigger_explorer: MagicMock
    ) -> None:
        """The run-state lookup surfaces an unknown run as 404, not 403."""
        group = self.create_group()
        mock_run_state.side_effect = SeerPermissionError("Unknown run id for group")

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id),
            data={"step": "solution", "run_id": 42, "insert_index": 3},
            format="json",
        )

        assert response.status_code == 404, response.data
        mock_trigger_explorer.assert_not_called()

    @patch("sentry.seer.autofix.autofix_agent.SeerAgentClient.get_run")
    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_post_rejects_run_from_another_project(
        self, mock_trigger: MagicMock, mock_get_run: MagicMock
    ) -> None:
        """A member keeps an issue they can access and swaps run_id for another project's run."""
        group = self.create_group()
        other_project = self.create_project(organization=self.organization)
        other_group = self.create_group(project=other_project)
        foreign_run = self.create_seer_run(organization=self.organization, seer_run_state_id=4242)
        self.create_seer_agent_run(
            run=foreign_run,
            source="autofix",
            group=other_group,
            project=other_project,
        )

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id),
            data={"step": "solution", "run_id": 4242, "user_context": "Find a solution"},
            format="json",
        )

        assert response.status_code == 404, response.data
        mock_get_run.assert_not_called()
        mock_trigger.assert_not_called()

    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_run_state")
    def test_insert_index_rejected_when_coding_agent_exists(
        self, mock_run_state: MagicMock, mock_trigger_explorer: MagicMock
    ) -> None:
        """A re-run is refused once the run has handed off to a coding agent."""
        group = self.create_group()
        mock_run_state.return_value = SeerRunState(
            run_id=42,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
            coding_agents={
                "agent-1": CodingAgentState(
                    id="agent-1",
                    status="completed",
                    provider="cursor_background_agent",
                    name="Cursor",
                    started_at="2024-01-01T00:00:00Z",
                )
            },
        )

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id),
            data={"step": "solution", "run_id": 42, "insert_index": 3},
            format="json",
        )

        assert response.status_code == 409, response.data
        # Not recoverable: a caller must show this one, not swallow it.
        assert "code" not in response.data
        mock_trigger_explorer.assert_not_called()

    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_kickoff_emits_trigger_autofix_action(self, mock_trigger: MagicMock) -> None:
        # A kickoff (no run_id) records the action.
        group = self.create_group()
        mock_trigger.return_value = self.create_seer_run(
            organization=self.organization, seer_run_state_id=123
        )

        self.login_as(user=self.user)
        with capture_action_log() as action_log:
            response = self.client.post(
                self._get_url(group.id),
                data={"step": "root_cause"},
                format="json",
            )

        assert response.status_code == 202, response.data
        action_log.assert_logged(
            TriggerAutofixAction,
            group_id=group.id,
            actor=GroupActionActor.user(self.user.id),
            referrer=AutofixReferrer.GROUP_AUTOFIX_ENDPOINT.value,
        )

    @with_feature(
        [
            "projects:issue-action-log-write-to-db",
            "projects:issue-action-log-activity",
        ]
    )
    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_kickoff_creates_trigger_autofix_activity(self, mock_trigger: MagicMock) -> None:
        group = self.create_group()
        run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)

        def trigger(*_args: object, **_kwargs: object) -> SeerRun:
            with action_context_scope(ActionSource.SEER_EXPLORER, SYSTEM_ACTOR):
                self.create_group_activity(
                    group=group,
                    type=ActivityType.SEER_RCA_STARTED.value,
                    data={"run_id": 123},
                )
            return run

        mock_trigger.side_effect = trigger

        self.login_as(user=self.user)
        with outbox_runner():
            response = self.client.post(
                self._get_url(group.id),
                data={"step": "root_cause", "referrer": AutofixReferrer.WEB.value},
                format="json",
            )

        assert response.status_code == 202, response.data
        activity = Activity.objects.get(group=group, type=ActivityType.TRIGGER_AUTOFIX.value)
        assert activity.user_id == self.user.id
        assert activity.data == {"referrer": AutofixReferrer.WEB.value}

        activity_response = self.client.get(
            f"/api/0/organizations/{self.organization.slug}/issues/{group.id}/activities/",
            format="json",
        )

        assert activity_response.status_code == 200, activity_response.data
        assert [item["type"] for item in activity_response.data["activity"]] == [
            "seer_rca_started",
            "trigger_autofix",
            "first_seen",
        ]

    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_run_state")
    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_advancing_existing_run_skips_action(
        self, mock_trigger: MagicMock, mock_run_state: MagicMock
    ) -> None:
        # Advancing an existing run (run_id provided) is steering, not a new trigger.
        group = self.create_group()
        mock_trigger.return_value = self.create_seer_run(
            organization=self.organization, seer_run_state_id=42
        )
        mock_run_state.return_value = SeerRunState(
            run_id=42,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
            repo_pr_states={},
        )

        self.login_as(user=self.user)
        with capture_action_log() as action_log:
            response = self.client.post(
                self._get_url(group.id),
                data={"step": "solution", "run_id": 42},
                format="json",
            )

        assert response.status_code == 202, response.data
        action_log.assert_not_logged(TriggerAutofixAction, group_id=group.id)

    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_coding_agent_handoff")
    def test_coding_agent_handoff_skips_action(self, mock_handoff: MagicMock) -> None:
        # The handoff path returns before the built-in-step branch, so it must not log.
        mock_handoff.return_value = {"successes": [], "failures": []}
        group = self.create_group()

        self.login_as(user=self.user)
        with capture_action_log() as action_log:
            response = self.client.post(
                self._get_url(group.id),
                data={"step": "coding_agent_handoff", "run_id": 123, "integration_id": 456},
                format="json",
            )

        assert response.status_code == 202, response.data
        action_log.assert_not_logged(TriggerAutofixAction, group_id=group.id)

    @patch("sentry.seer.autofix.pr_iteration.manual_trigger.trigger_consume_pr_iteration_feedback")
    @patch("sentry.seer.autofix.pr_iteration.manual_trigger.enqueue_autofix_feedback")
    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    @patch("sentry.seer.autofix.pr_iteration.manual_trigger.get_autofix_run_state")
    def test_pr_iteration(
        self,
        mock_run_state: MagicMock,
        mock_trigger_explorer: MagicMock,
        mock_enqueue: MagicMock,
        mock_consume: MagicMock,
    ) -> None:
        group = self.create_group()
        self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        mock_run_state.return_value = SeerRunState(
            run_id=123,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
            repo_pr_states={"owner/repo": RepoPRState(repo_name="owner/repo")},
        )

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id),
            data={"step": "pr_iteration", "run_id": 123, "user_context": "please fix this"},
            format="json",
        )

        assert response.status_code == 202, response.data
        assert response.data["run_id"] == 123
        mock_trigger_explorer.assert_not_called()
        mock_enqueue.assert_called_once()
        assert mock_enqueue.call_args.kwargs["run_id"] == 123
        assert mock_enqueue.call_args.kwargs["group_id"] == group.id
        assert mock_enqueue.call_args.kwargs["actor_user_id"] == self.user.id
        mock_consume.assert_called_once()
        assert mock_consume.call_args.kwargs["run_id"] == 123
        assert mock_consume.call_args.kwargs["organization_id"] == group.organization.id
        assert mock_consume.call_args.kwargs["source"] == ConsumeTriggerSource.UI_CONSUME

    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_pr_iteration_requires_run_id(self, mock_trigger_explorer: MagicMock) -> None:
        group = self.create_group()

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id),
            data={"step": "pr_iteration"},
            format="json",
        )

        assert response.status_code == 400, response.data
        mock_trigger_explorer.assert_not_called()

    @patch("sentry.seer.autofix.pr_iteration.manual_trigger.enqueue_autofix_feedback")
    @patch("sentry.seer.autofix.pr_iteration.manual_trigger.get_autofix_run_state")
    def test_pr_iteration_requires_existing_pr(
        self, mock_run_state: MagicMock, mock_enqueue: MagicMock
    ) -> None:
        group = self.create_group()
        mock_run_state.return_value = SeerRunState(
            run_id=123,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
            repo_pr_states={},
        )

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id),
            data={"step": "pr_iteration", "run_id": 123, "user_context": "please fix this"},
            format="json",
        )

        assert response.status_code == 400, response.data
        assert response.data["detail"] == "Cannot iterate on a PR before one has been created"
        mock_enqueue.assert_not_called()

    @patch("sentry.seer.autofix.pr_iteration.manual_trigger.enqueue_autofix_feedback")
    @patch("sentry.seer.autofix.pr_iteration.manual_trigger.get_autofix_run_state")
    def test_pr_iteration_rejected_when_paused(
        self, mock_run_state: MagicMock, mock_enqueue: MagicMock
    ) -> None:
        group = self.create_group()
        self.create_seer_run(
            organization=group.organization, seer_run_state_id=123, user_id=self.user.id
        )
        mock_run_state.return_value = SeerRunState(
            run_id=123,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
            repo_pr_states={"owner/repo": RepoPRState(repo_name="owner/repo", pr_number=7)},
        )
        pause_pr_iteration(
            run_id=123,
            organization_id=group.organization.id,
            reason=PauseReason.RUN_ERRORED,
        )

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id),
            data={"step": "pr_iteration", "run_id": 123, "user_context": "please fix this"},
            format="json",
        )

        assert response.status_code == 409, response.data
        assert response.data["detail"] == "Seer can no longer iterate on this pull request"
        mock_enqueue.assert_not_called()

    @with_feature("organizations:token-billed-seer-enabled")
    @patch("sentry.seer.autofix.pr_iteration.manual_trigger.get_autofix_run_state")
    def test_pr_iteration_rejected_when_out_of_credits(self, mock_run_state: MagicMock) -> None:
        group = self.create_group()
        self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        mock_run_state.return_value = SeerRunState(
            run_id=123,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
            repo_pr_states={"owner/repo": RepoPRState(repo_name="owner/repo", pr_number=7)},
        )

        self.login_as(user=self.user)
        for denial_reason, expected in DENIAL_REASON_CASES:
            with (
                self.subTest(denial_reason=expected),
                patch(
                    "sentry.seer_credit.backend.check_seer_credits",
                    return_value=CheckSeerCreditsResponse(
                        has_enough_credits=False, denial_reason=denial_reason
                    ),
                ) as mock_check_seer_credits,
            ):
                response = self.client.post(
                    self._get_url(group.id),
                    data={"step": "pr_iteration", "run_id": 123, "user_context": "please fix this"},
                    format="json",
                )

                assert response.status_code == 402, response.data
                assert response.data == {
                    "detail": "Your organization does not have enough credit to continue your Autofix run.",
                    "code": "seer_out_of_credits",
                    "denialReason": expected,
                }
                request = mock_check_seer_credits.call_args.args[0]
                assert request.feature_id == "unattributed"
                assert (
                    request.predicted_credit_usage
                    == SEER_OPERATION_ESTIMATES[SeerOperation.AUTOFIX_PR_ITERATION]()
                )

    @with_feature("organizations:token-billed-seer-enabled")
    @patch(
        "sentry.seer_credit.backend.check_seer_credits",
        return_value=CheckSeerCreditsResponse(
            has_enough_credits=False,
            denial_reason=CheckSeerCreditsResponse.DENIAL_REASON_DAILY_CAP_EXCEEDED,
        ),
    )
    @patch("sentry.seer.autofix.pr_iteration.manual_trigger.trigger_consume_pr_iteration_feedback")
    @patch("sentry.seer.autofix.pr_iteration.manual_trigger.get_autofix_run_state")
    def test_pr_iteration_holds_feedback_when_out_of_credits(
        self,
        mock_run_state: MagicMock,
        mock_consume: MagicMock,
        _mock_check_seer_credits: MagicMock,
    ) -> None:
        group = self.create_group()
        seer_run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        mock_run_state.return_value = SeerRunState(
            run_id=123,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
            repo_pr_states={"owner/repo": RepoPRState(repo_name="owner/repo", pr_number=7)},
        )

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id),
            data={"step": "pr_iteration", "run_id": 123, "user_context": "please fix this"},
            format="json",
        )

        assert response.status_code == 402, response.data
        mock_consume.assert_not_called()
        assert len(peek_queued_autofix_feedback(123)) == 1
        assert get_out_of_credits(
            run_id=123, organization_id=self.organization.id
        ) == OutOfCreditsMarker(stranded_action=None, denial_reason="daily_cap_exceeded")
        (row,) = open_iterations(seer_run)
        assert row.data[FAILURE_REASON_DATA_KEY] == PrIterationOutcome.SENTRY_OUT_OF_CREDITS.value

    @with_feature("organizations:token-billed-seer-enabled")
    @patch(
        "sentry.seer_credit.backend.check_seer_credits",
        return_value=CheckSeerCreditsResponse(has_enough_credits=True),
    )
    @patch("sentry.seer.autofix.pr_iteration.manual_trigger.trigger_consume_pr_iteration_feedback")
    @patch("sentry.seer.autofix.pr_iteration.manual_trigger.enqueue_autofix_feedback")
    @patch("sentry.seer.autofix.pr_iteration.manual_trigger.get_autofix_run_state")
    def test_pr_iteration_checks_credits_under_the_run_billing_feature(
        self,
        mock_run_state: MagicMock,
        mock_enqueue: MagicMock,
        mock_consume: MagicMock,
        mock_check_seer_credits: MagicMock,
    ) -> None:
        """Billing decides whether the run's feature is charged."""
        group = self.create_group()
        run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        self.create_seer_agent_run(run=run, source="autofix", group=group, project=group.project)
        mock_run_state.return_value = SeerRunState(
            run_id=123,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
            repo_pr_states={"owner/repo": RepoPRState(repo_name="owner/repo", pr_number=7)},
            billing_feature=SEER_BILLING_FEATURE_AUTOFIX_AGENTIC_TRIAGE,
        )

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id),
            data={"step": "pr_iteration", "run_id": 123, "user_context": "please fix this"},
            format="json",
        )

        assert response.status_code == 202, response.data
        assert mock_check_seer_credits.call_args.args[0].feature_id == "autofix_agentic_triage"
        mock_enqueue.assert_called_once()
        mock_consume.assert_called_once()

    @patch("sentry.seer.autofix.pr_iteration.manual_trigger.trigger_consume_pr_iteration_feedback")
    @patch("sentry.seer.autofix.pr_iteration.manual_trigger.enqueue_autofix_feedback")
    @patch("sentry.seer.autofix.pr_iteration.manual_trigger.get_autofix_run_state")
    def test_pr_iteration_allowed_when_push_failed_onto_open_pr(
        self, mock_run_state: MagicMock, mock_enqueue: MagicMock, mock_consume: MagicMock
    ) -> None:
        """The failed push is the thing to iterate out of, so the PR still counts."""
        group = self.create_group()
        self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        mock_run_state.return_value = SeerRunState(
            run_id=123,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
            repo_pr_states={
                "owner/repo": RepoPRState(
                    repo_name="owner/repo",
                    pr_number=7,
                    pr_url="https://github.com/owner/repo/pull/7",
                    pr_creation_status="error",
                )
            },
        )

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id),
            data={"step": "pr_iteration", "run_id": 123, "user_context": "please fix this"},
            format="json",
        )

        assert response.status_code == 202, response.data
        mock_enqueue.assert_called_once()
        mock_consume.assert_called_once()

    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_run_state")
    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_post_continue_unknown_run_returns_404(
        self, mock_trigger_explorer: MagicMock, mock_run_state: MagicMock
    ) -> None:
        mock_trigger_explorer.side_effect = SeerPermissionError("Unknown run id for group")
        mock_run_state.return_value = SeerRunState(
            run_id=123,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
            repo_pr_states={},
        )
        group = self.create_group()

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id),
            data={"step": "solution", "run_id": 123},
            format="json",
        )

        assert response.status_code == 404, response.data
        mock_trigger_explorer.assert_called_once()

    @patch("sentry.seer.agent.client.SeerAgentClient.get_run")
    def test_post_step_on_single_run_says_why_it_cannot_run(self, mock_get_run: MagicMock) -> None:
        group = self.create_group()
        self._create_run(group, state_id=2, source=SINGLE_RUN_FEATURE_ID, minutes_ago=1)
        mock_get_run.return_value = self._state(2, single_run=True)

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id),
            data={"step": "solution", "run_id": 2},
            format="json",
        )

        assert response.status_code == 409, response.data
        assert response.data["detail"]

    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_post_returns_402_when_no_seer_quota(self, mock_trigger_explorer: MagicMock) -> None:
        """POST returns 402 Payment Required when quota check fails."""
        mock_trigger_explorer.side_effect = NoSeerQuotaException()
        group = self.create_group()

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id),
            data={"step": "root_cause"},
            format="json",
        )

        assert response.status_code == 402, response.data
        assert response.data == {
            "detail": "No budget for Seer Autofix.",
            "code": "seer_out_of_quota",
        }

    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_post_returns_402_when_out_of_seer_credits(
        self, mock_trigger_explorer: MagicMock
    ) -> None:
        """POST returns 402 Payment Required when the credit check fails."""
        mock_trigger_explorer.side_effect = SeerOutOfCreditsException("not_enough_credits")
        group = self.create_group()

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id),
            data={"step": "root_cause"},
            format="json",
        )

        assert response.status_code == 402, response.data
        assert response.data == {
            "detail": "Your organization does not have enough credit to start an Autofix run.",
            "code": "seer_out_of_credits",
            "denialReason": "not_enough_credits",
        }

    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_run_state")
    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent")
    def test_post_returns_402_when_out_of_seer_credits_continuing_a_run(
        self, mock_trigger_explorer: MagicMock, mock_run_state: MagicMock
    ) -> None:
        """POST says the run can't continue when a later step fails the credit check."""
        mock_trigger_explorer.side_effect = SeerOutOfCreditsException()
        mock_run_state.return_value = SeerRunState(
            run_id=123,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
            repo_pr_states={},
        )
        group = self.create_group()

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id),
            data={"step": "solution", "run_id": 123},
            format="json",
        )

        assert response.status_code == 402, response.data
        assert response.data == {
            "detail": "Your organization does not have enough credit to continue your Autofix run.",
            "code": "seer_out_of_credits",
            "denialReason": None,
        }

    def test_post_coding_agent_handoff_errors_with_both_provider_and_integration_id(self) -> None:
        """POST returns 400 when both provider and integration_id are specified for coding_agent_handoff."""
        group = self.create_group()

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id),
            data={
                "step": "coding_agent_handoff",
                "run_id": 123,
                "integration_id": 456,
                "provider": "github_copilot",
            },
            format="json",
        )

        assert response.status_code == 400, response.data
        assert response.data["detail"] == "Cannot specify both integration_id and provider"

    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_coding_agent_handoff")
    def test_post_coding_agent_handoff_unknown_run_returns_404(
        self, mock_handoff: MagicMock
    ) -> None:
        mock_handoff.side_effect = SeerPermissionError("Unknown run id for group")
        group = self.create_group()

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id),
            data={
                "step": "coding_agent_handoff",
                "run_id": 123,
                "integration_id": 456,
            },
            format="json",
        )

        assert response.status_code == 404, response.data
        mock_handoff.assert_called_once()
        assert mock_handoff.call_args.kwargs["referrer"] == AutofixReferrer.GROUP_AUTOFIX_ENDPOINT

    @patch.object(Response, "__class_getitem__", None, create=True)
    @patch("sentry.seer.endpoints.group_ai_autofix.trigger_coding_agent_handoff")
    def test_post_coding_agent_handoff_auto_creates_pr_by_default(
        self, mock_handoff: MagicMock
    ) -> None:
        mock_handoff.return_value = {"successes": [{"repo_name": "owner/repo"}], "failures": []}
        group = self.create_group()

        self.login_as(user=self.user)
        response = self.client.post(
            self._get_url(group.id),
            data={
                "step": "coding_agent_handoff",
                "run_id": 123,
                "integration_id": 456,
            },
            format="json",
        )

        assert response.status_code == 202, response.data
        assert response.data == mock_handoff.return_value
        mock_handoff.assert_called_once_with(
            group=group,
            run_id=123,
            referrer=AutofixReferrer.GROUP_AUTOFIX_ENDPOINT,
            integration_id=456,
            provider=None,
            user_id=self.user.id,
            auto_create_pr=True,
        )

    def _mock_open_pr_requests(
        self, mock_update_request: MagicMock, mock_state_request: MagicMock, group: Group
    ) -> None:
        mock_update_response = Mock()
        mock_update_response.status = 200
        mock_update_request.return_value = mock_update_response

        mock_state_response = Mock()
        mock_state_response.status = 200
        mock_state_response.json = Mock(
            return_value={
                "session": {
                    **SeerRunState(
                        run_id=123,
                        blocks=[],
                        status="completed",
                        updated_at="2023-07-18T12:00:00Z",
                    ).dict(),
                    "metadata": {"group_id": group.id},
                }
            }
        )
        mock_state_request.return_value = mock_state_response

    @patch("sentry.seer.agent.client_utils.make_agent_state_request")
    @patch("sentry.seer.agent.client.make_agent_update_request")
    def test_open_pr(
        self, mock_explorer_update_request: MagicMock, mock_explorer_state_request: MagicMock
    ) -> None:
        self.login_as(user=self.user)
        group = self.create_group()
        run = self.create_seer_run(organization=group.organization, seer_run_state_id=123)
        self.create_seer_agent_run(run=run, group=group, project=group.project, source="autofix")
        self._mock_open_pr_requests(
            mock_explorer_update_request, mock_explorer_state_request, group
        )

        response = self.client.post(
            self._get_url(group.id),
            data={"step": "open_pr", "run_id": 123},
            format="json",
        )

        assert response.status_code == 202, response.data
        assert response.data == {
            "run_id": 123,
            "sentry_run_id": str(run.uuid),
            "feature_id": AUTOFIX_FEATURE_ID,
        }
        payload = mock_explorer_update_request.call_args[0][0]["payload"]
        assert mock_explorer_update_request.call_args.kwargs["viewer_context"] == {
            "organization_id": self.organization.id,
            "user_id": self.user.id,
        }
        assert payload["type"] == "create_pr"
        # No repo name and no GitHub-linked acting user, so neither key is sent.
        assert "repo_name" not in payload
        assert "author" not in payload

    @patch("sentry.seer.agent.client_utils.make_agent_state_request")
    @patch("sentry.seer.agent.client.make_agent_update_request")
    def test_open_pr_with_repo_name_and_commit_author(
        self, mock_explorer_update_request: MagicMock, mock_explorer_state_request: MagicMock
    ) -> None:
        self.login_as(user=self.user)
        group = self.create_group()
        run = self.create_seer_run(organization=group.organization, seer_run_state_id=123)
        self.create_seer_agent_run(run=run, group=group, project=group.project, source="autofix")
        self.create_external_user(
            user=self.user,
            organization=self.organization,
            provider=ExternalProviders.GITHUB.value,
            external_name="@octocat",
            external_id="583231",
            integration=self.create_integration(
                organization=self.organization, provider="github", external_id="gh:1"
            ),
        )
        self._mock_open_pr_requests(
            mock_explorer_update_request, mock_explorer_state_request, group
        )

        response = self.client.post(
            self._get_url(group.id),
            data={"step": "open_pr", "run_id": 123, "repo_name": "my-org/my-repo"},
            format="json",
        )

        assert response.status_code == 202, response.data
        payload = mock_explorer_update_request.call_args[0][0]["payload"]
        assert payload["repo_name"] == "my-org/my-repo"
        assert payload["author"] == {
            "name": self.user.get_display_name(),
            "email": "583231+octocat@users.noreply.github.com",
            "scm_login": "octocat",
        }

    def test_open_pr_no_run_id(self) -> None:
        self.login_as(user=self.user)
        group = self.create_group()

        response = self.client.post(
            self._get_url(group.id),
            data={"step": "open_pr"},
            format="json",
        )

        assert response.status_code == 400, response.data
        assert response.data["detail"] == "run_id is required for open_pr"

    @patch("sentry.seer.agent.client_utils.make_agent_state_request")
    def test_open_pr_permission_error(self, mock_explorer_state_request: MagicMock) -> None:
        self.login_as(user=self.user)
        group = self.create_group()

        mock_explorer_state_response = Mock()
        mock_explorer_state_response.status = 200
        mock_explorer_state_response.json = Mock(
            return_value={
                "session": SeerRunState(
                    run_id=123,
                    blocks=[],
                    status="completed",
                    updated_at="2023-07-18T12:00:00Z",
                ).dict()
            }
        )
        mock_explorer_state_request.return_value = mock_explorer_state_response

        response = self.client.post(
            self._get_url(group.id),
            data={
                "step": "open_pr",
                "run_id": 123,
            },
            format="json",
        )

        assert response.status_code == 404, response.data

    @with_feature("organizations:token-billed-seer-enabled")
    @patch("sentry.seer.agent.client_utils.make_agent_state_request")
    @patch("sentry.seer.agent.client.make_agent_update_request")
    def test_open_pr_out_of_credits(
        self, mock_explorer_update_request: MagicMock, mock_explorer_state_request: MagicMock
    ) -> None:
        self.login_as(user=self.user)
        group = self.create_group()
        run = self.create_seer_run(organization=group.organization, seer_run_state_id=123)
        self.create_seer_agent_run(run=run, group=group, project=group.project, source="autofix")
        self._mock_open_pr_requests(
            mock_explorer_update_request, mock_explorer_state_request, group
        )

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
                    self._get_url(group.id),
                    data={"step": "open_pr", "run_id": 123},
                    format="json",
                )

                assert response.status_code == 402, response.data
                assert response.data == {
                    "detail": "Your organization does not have enough credit to continue your Autofix run.",
                    "code": "seer_out_of_credits",
                    "denialReason": expected,
                }
        mock_explorer_update_request.assert_not_called()

    def test_open_pr_coding_disabled(self) -> None:
        self.login_as(user=self.user)
        group = self.create_group()
        self.organization.update_option("sentry:enable_seer_coding", False)

        response = self.client.post(
            self._get_url(group.id),
            data={
                "step": "open_pr",
                "run_id": 123,
            },
            format="json",
        )

        assert response.status_code == 403, response.data


@override_settings(SENTRY_SELF_HOSTED=False)
class GroupAutofixConditionalGetTest(APITestCase):
    def _get_url(self, group_id: int) -> str:
        return f"/api/0/organizations/{self.organization.slug}/issues/{group_id}/autofix/"

    def setUp(self) -> None:
        super().setUp()
        self.organization.update_option("sentry:gen_ai_consent_v2024_11_14", True)
        self.organization.flags.allow_joinleave = True
        self.organization.save()
        self.enterContext(override_options({"api.conditional_get.enabled": True}))
        self.group = self.create_group()
        self.login_as(user=self.user)

    def _run_state(self) -> SeerRunState:
        return SeerRunState(
            run_id=888,
            blocks=[],
            status="completed",
            updated_at="2023-07-18T12:00:00Z",
        )

    def _queued_feedback(self) -> QueuedAutofixFeedback:
        return QueuedAutofixFeedback(
            organization_id=self.organization.id,
            group_id=self.group.id,
            feedback=Feedback(
                source=UserUIFeedbackSource(user_id=self.user.id, user_feedback="go")
            ),
            referrer=AutofixReferrer.GROUP_AUTOFIX_ENDPOINT,
        )

    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_agent_state")
    def test_get_sets_validator_headers(self, mock_get_explorer_state: MagicMock) -> None:
        mock_get_explorer_state.return_value = self._run_state()

        response = self.client.get(self._get_url(self.group.id), format="json")

        assert response.status_code == 200, response.data
        assert re.fullmatch(r'"[0-9a-f]{32}"', response["ETag"])
        assert response["Cache-Control"] == "private, no-cache"

    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_agent_state")
    def test_identical_requests_share_an_etag(self, mock_get_explorer_state: MagicMock) -> None:
        mock_get_explorer_state.return_value = self._run_state()

        first = self.client.get(self._get_url(self.group.id), format="json")
        second = self.client.get(self._get_url(self.group.id), format="json")

        assert first["ETag"] == second["ETag"]

    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_agent_state")
    def test_matched_validator_returns_304_without_a_body(
        self, mock_get_explorer_state: MagicMock
    ) -> None:
        mock_get_explorer_state.return_value = self._run_state()
        first = self.client.get(self._get_url(self.group.id), format="json")

        response = self.client.get(
            self._get_url(self.group.id), format="json", HTTP_IF_NONE_MATCH=first["ETag"]
        )

        assert response.status_code == 304
        assert response.content == b""
        assert response["ETag"] == first["ETag"]
        assert response["Cache-Control"] == "private, no-cache"

    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_agent_state")
    def test_stale_validator_returns_the_full_body(
        self, mock_get_explorer_state: MagicMock
    ) -> None:
        mock_get_explorer_state.return_value = self._run_state()

        current = self.client.get(self._get_url(self.group.id), format="json")["ETag"]

        response = self.client.get(
            self._get_url(self.group.id), format="json", HTTP_IF_NONE_MATCH='"stale"'
        )

        assert response.status_code == 200, response.data
        assert response["ETag"] == current
        assert response.data["autofix"]["run_id"] == 888

    @patch("sentry.seer.autofix.pr_iteration.ui_state.peek_queued_and_in_flight_autofix_feedback")
    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_agent_state")
    def test_queued_feedback_changes_the_etag(
        self, mock_get_explorer_state: MagicMock, mock_peek: MagicMock
    ) -> None:
        mock_get_explorer_state.return_value = self._run_state()
        mock_peek.return_value = ([], [])
        empty = self.client.get(self._get_url(self.group.id), format="json")

        mock_peek.return_value = ([self._queued_feedback()], [])
        queued = self.client.get(self._get_url(self.group.id), format="json")

        assert queued.status_code == 200, queued.data
        assert queued["ETag"] != empty["ETag"]

    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_agent_state")
    def test_llm_format_has_its_own_etag(self, mock_get_explorer_state: MagicMock) -> None:
        mock_get_explorer_state.return_value = self._run_state()

        plain = self.client.get(self._get_url(self.group.id), format="json")
        formatted = self.client.get(
            self._get_url(self.group.id) + "?llmFormat=markdown", format="json"
        )

        assert "formatted" in formatted.data
        assert plain["ETag"] != formatted["ETag"]

    @patch("sentry.seer.endpoints.group_ai_autofix.get_autofix_agent_state")
    @override_options({"api.conditional_get.enabled": False})
    def test_disabled_option_sets_no_validator(self, mock_get_explorer_state: MagicMock) -> None:
        mock_get_explorer_state.return_value = self._run_state()

        response = self.client.get(self._get_url(self.group.id), format="json")

        assert response.status_code == 200, response.data
        assert "ETag" not in response
