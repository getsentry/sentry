import threading
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from django.test import override_settings
from rest_framework.exceptions import PermissionDenied
from sentry_protos.billing.v1.common.v1.seer_billing_feature_pb2 import (
    SEER_BILLING_FEATURE_AUTOFIX_AGENTIC_TRIAGE,
)
from sentry_protos.billing.v1.services.seer_feature_billing.v1.endpoint_check_seer_credits_pb2 import (
    CheckSeerCreditsResponse,
)

from sentry.analytics.events.autofix_events import AiAutofixSolutionCompletedEvent
from sentry.models.activity import Activity
from sentry.models.group import Group
from sentry.models.projectrepository import ProjectRepositorySource
from sentry.seer.agent.client_models import (
    Artifact,
    MemoryBlock,
    Message,
    RepoPRState,
    SeerRunState,
)
from sentry.seer.autofix.analytics import record_autofix_event
from sentry.seer.autofix.autofix_agent import (
    _REPO_PIN_MAX_WORKERS,
    SEER_FIXES_SENTRY_ISSUE_MARKER,
    _build_repo_pins,
    build_pr_description_suffix,
    generate_autofix_handoff_prompt,
    trigger_autofix_agent,
    trigger_coding_agent_handoff,
    trigger_push_changes,
)
from sentry.seer.autofix.commit_author import SeerCommitAuthor
from sentry.seer.autofix.constants import AutofixReferrer, SeerAutomationSource
from sentry.seer.autofix.exceptions import NoSeerQuotaException, SeerOutOfCreditsException
from sentry.seer.autofix.feature.models import SINGLE_RUN_FEATURE_ID
from sentry.seer.autofix.issue_summary import referrer_map
from sentry.seer.autofix.pr_iteration.feedback import Feedback
from sentry.seer.autofix.pr_iteration.feedback_sources.user_ui import UserUIFeedbackSource
from sentry.seer.autofix.pr_iteration.iterations import PrIterationNoPullRequestException
from sentry.seer.autofix.steps import AutofixStep
from sentry.seer.autofix.utils import (
    AGENTIC_TRIAGE_COHORT_OPTION,
    MAX_SEER_REPOS_PER_PROJECT,
    AgenticTriageCohort,
)
from sentry.seer.models import SeerApiError, SeerPermissionError
from sentry.seer.models.run import SeerAgentRun, SeerRun
from sentry.sentry_apps.event_types import SentryAppEventType
from sentry.sentry_apps.utils.webhooks import SeerActionType
from sentry.testutils.cases import SnubaTestCase, TestCase
from sentry.testutils.helpers.datetime import before_now
from sentry.testutils.helpers.features import with_feature
from sentry.types.activity import ActivityType
from sentry.utils import json
from sentry.utils.concurrent import ContextPropagatingThreadPoolExecutor


def mirror_autofix_run(
    test: TestCase, group: Group, run_id: int, *, run: SeerRun | None = None
) -> SeerRun:
    """Attach ``run_id`` to ``group`` so continuation can load the local mirror."""
    if run is None:
        run = SeerRun.objects.filter(seer_run_state_id=run_id).first()
    if run is None:
        run = test.create_seer_run(organization=group.organization, seer_run_state_id=run_id)
    if not SeerAgentRun.objects.filter(run=run).exists():
        test.create_seer_agent_run(run=run, group=group, project=group.project, source="autofix")
    return run


def test_legacy_night_shift_referrer() -> None:
    assert AutofixReferrer.NIGHT_SHIFT.value == AutofixReferrer.AGENTIC_TRIAGE.value
    assert referrer_map[SeerAutomationSource.NIGHT_SHIFT] is AutofixReferrer.AGENTIC_TRIAGE


def _make_scm_mock(
    *, get_repository: dict[str, Any] | None = None, get_branch: dict[str, Any] | None = None
) -> Any:
    """Build an SCM mock that satisfies the runtime_checkable Get*Protocol checks.

    MagicMock attributes are invisible to ``inspect.getattr_static``, which Python 3.12's
    ``runtime_checkable`` ``isinstance()`` uses, so the methods must be real class attributes.
    """
    return type(
        "FakeSCM",
        (),
        {
            "get_repository": MagicMock(return_value=get_repository),
            "get_branch": MagicMock(return_value=get_branch),
        },
    )()


class TestGenerateAutofixHandoffPrompt(TestCase):
    """Tests for generate_autofix_handoff_prompt function."""

    def _make_state_with_artifacts(self, artifacts: list[Artifact]) -> SeerRunState:
        """Helper to create a SeerRunState with given artifacts."""
        return SeerRunState(
            run_id=123,
            blocks=[
                MemoryBlock(
                    id="block-1",
                    message=Message(role="assistant", content="Analysis"),
                    timestamp="2024-01-01T00:00:00Z",
                    artifacts=artifacts,
                )
            ],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
        )

    def test_basic_prompt_without_artifacts(self) -> None:
        """Test prompt generation with no artifacts."""
        state = SeerRunState(
            run_id=123,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
        )

        prompt = generate_autofix_handoff_prompt(state)

        assert "Please fix the following issue" in prompt
        assert "briefly explains the root cause and the solution" in prompt
        assert "not on the proposed solution below" in prompt
        assert "triggered by a Seer handoff from Sentry" in prompt
        assert "Root Cause" not in prompt
        assert "Solution" not in prompt

    def test_prompt_with_instruction(self) -> None:
        """Test that custom instruction is included in prompt."""
        state = SeerRunState(
            run_id=123,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
        )

        prompt = generate_autofix_handoff_prompt(state, instruction="Focus on the database layer")

        assert "Focus on the database layer" in prompt

    def test_prompt_with_root_cause_artifact(self) -> None:
        """Test prompt includes root cause details."""
        state = self._make_state_with_artifacts(
            [
                Artifact(
                    key="root_cause",
                    data={
                        "one_line_description": "Memory leak in cache handler",
                        "five_whys": ["Cache not cleared", "No TTL set"],
                        "reproduction_steps": ["Step 1", "Step 2"],
                    },
                    reason="Analysis complete",
                )
            ]
        )

        prompt = generate_autofix_handoff_prompt(state)

        assert "## Root Cause Analysis" in prompt
        assert "Memory leak in cache handler" in prompt
        assert "1. Cache not cleared" in prompt
        assert "2. No TTL set" in prompt
        assert "- Step 1" in prompt
        assert "- Step 2" in prompt

    def test_prompt_with_solution_artifact(self) -> None:
        """Test prompt includes solution details."""
        state = self._make_state_with_artifacts(
            [
                Artifact(
                    key="solution",
                    data={
                        "one_line_summary": "Add TTL to cache entries",
                        "steps": [
                            {"title": "Step 1", "description": "Add TTL parameter"},
                            {"title": "Step 2", "description": "Update cache config"},
                        ],
                    },
                    reason="Solution generated",
                )
            ]
        )

        prompt = generate_autofix_handoff_prompt(state)

        assert "## Proposed Solution" in prompt
        assert "Add TTL to cache entries" in prompt
        assert "**Step 1**: Add TTL parameter" in prompt
        assert "**Step 2**: Update cache config" in prompt

    def test_prompt_with_both_artifacts(self) -> None:
        """Test prompt includes both root cause and solution."""
        state = self._make_state_with_artifacts(
            [
                Artifact(
                    key="root_cause",
                    data={"one_line_description": "Bug in handler"},
                    reason="Found",
                ),
                Artifact(
                    key="solution",
                    data={"one_line_summary": "Fix the handler"},
                    reason="Proposed",
                ),
            ]
        )

        prompt = generate_autofix_handoff_prompt(state)

        assert "## Root Cause Analysis" in prompt
        assert "Bug in handler" in prompt
        assert "## Proposed Solution" in prompt
        assert "Fix the handler" in prompt

    def test_prompt_with_short_id(self) -> None:
        """Test that short_id is included in prompt when provided."""
        state = SeerRunState(
            run_id=123,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
        )

        prompt = generate_autofix_handoff_prompt(state, short_id="AIML-2301")

        assert "Include 'Fixes AIML-2301' in the commit message" in prompt

    def test_prompt_with_pr_description_links(self) -> None:
        state = SeerRunState(
            run_id=123,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
        )

        prompt = generate_autofix_handoff_prompt(
            state,
            short_id="SENTRY-123",
            issue_url="https://sentry.example/issues/123",
            pr_description_links=(
                "Fixes [SENTRY-123](https://sentry.example/issues/123)",
                "Fixes [LINEAR-456](https://linear.app/example/issue/LINEAR-456)",
            ),
        )

        assert "Include these exact references near the bottom of the PR description" in prompt
        assert (
            "Also include 'Fixes [SENTRY-123](https://sentry.example/issues/123)' "
            "in the commit message."
        ) in prompt
        assert "Fixes [SENTRY-123](https://sentry.example/issues/123)" in prompt
        assert "Fixes [LINEAR-456](https://linear.app/example/issue/LINEAR-456)" in prompt

    def test_prompt_with_issue_keys_for_branch_commits_and_title(self) -> None:
        state = SeerRunState(
            run_id=123,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
        )

        prompt = generate_autofix_handoff_prompt(
            state, issue_keys_for_branch_commits_and_title=("APP-1", "APP-2")
        )

        assert "linked to these external issues: APP-1, APP-2." in prompt
        assert "in every commit message, and in the pull request title" in prompt

    def test_prompt_without_issue_keys_for_branch_commits_and_title(self) -> None:
        state = SeerRunState(
            run_id=123,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
        )

        prompt = generate_autofix_handoff_prompt(state)

        assert "external issues" not in prompt

    def test_prompt_without_short_id(self) -> None:
        """Test that 'Fixes' is not in prompt when short_id is None."""
        state = SeerRunState(
            run_id=123,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
        )

        prompt = generate_autofix_handoff_prompt(state, short_id=None)

        assert "Fixes" not in prompt

    def test_prompt_with_short_id_and_instruction(self) -> None:
        """Test that both short_id and instruction are included."""
        state = SeerRunState(
            run_id=123,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
        )

        prompt = generate_autofix_handoff_prompt(
            state, instruction="Focus on performance", short_id="PROJ-123"
        )

        assert "Include 'Fixes PROJ-123' in the commit message" in prompt
        assert "Focus on performance" in prompt


def _iteration_block(iteration_index: int | None = None) -> MemoryBlock:
    metadata: dict[str, str] = {"step": AutofixStep.PR_ITERATION.value}
    if iteration_index is not None:
        metadata["iteration_index"] = str(iteration_index)
    return MemoryBlock(
        id=f"block-{iteration_index}",
        message=Message(role="assistant", content="iteration", metadata=metadata),
        timestamp="2024-01-01T00:00:00Z",
    )


def _state_with_blocks(
    blocks: list[MemoryBlock],
    group_id: int | None = None,
    repo_pr_states: dict[str, RepoPRState] | None = None,
) -> SeerRunState:
    return SeerRunState(
        run_id=67890,
        blocks=blocks,
        status="completed",
        updated_at="2024-01-01T00:00:00Z",
        repo_pr_states=repo_pr_states or {},
        metadata={"group_id": group_id} if group_id is not None else None,
    )


class TestTriggerAutofixAgent(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.group = self.create_group(project=self.project)

    def _make_run_state(self, group_id: int | None = None, run_id: int = 67890) -> SeerRunState:
        return SeerRunState(
            run_id=run_id,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
            metadata={"group_id": group_id if group_id is not None else self.group.id},
        )

    @patch("sentry.seer.autofix.analytics.metrics.incr")
    @patch("sentry.quotas.backend.check_seer_quota", return_value=True)
    @patch("sentry.seer.autofix.autofix_agent.SeerAutofixOperator.has_access", return_value=True)
    @patch("sentry.seer.autofix.autofix_agent.broadcast_webhooks_for_organization.delay")
    @patch("sentry.seer.autofix.autofix_agent.process_autofix_updates.apply_async")
    @patch("sentry.seer.autofix.autofix_agent.trigger_autofix_feature")
    def test_code_changes_sends_started_webhook(
        self,
        mock_feature: MagicMock,
        mock_process_autofix_updates: MagicMock,
        mock_broadcast: MagicMock,
        mock_has_access: MagicMock,
        mock_check_quota: MagicMock,
        mock_metrics_incr: MagicMock,
    ) -> None:
        """Records the coding activity before handing the started update to the operator."""
        mock_feature.return_value = self.create_seer_run(
            organization=self.group.organization, seer_run_state_id=12345
        )

        def assert_activity_exists(**_kwargs: object) -> None:
            assert Activity.objects.filter(
                group=self.group,
                type=ActivityType.SEER_CODING_STARTED.value,
            ).exists()

        mock_process_autofix_updates.side_effect = assert_activity_exists
        trigger_autofix_agent(
            group=self.group,
            step=AutofixStep.CODE_CHANGES,
            referrer=AutofixReferrer.UNKNOWN,
            run_id=None,
        )

        mock_broadcast.assert_called_once()
        assert mock_broadcast.call_args.kwargs["event_name"] == SeerActionType.CODING_STARTED.value
        assert (
            mock_process_autofix_updates.call_args.kwargs["kwargs"]["activity_already_recorded"]
            is True
        )
        mock_metrics_incr.assert_any_call("ai.autofix.code_changes.started", sample_rate=1.0)

    @patch("sentry.quotas.backend.record_seer_run")
    @patch("sentry.quotas.backend.check_seer_quota", return_value=True)
    @patch("sentry.seer.autofix.autofix_agent.broadcast_webhooks_for_organization.delay")
    @patch("sentry.scm.factory.new")
    @patch("sentry.seer.autofix.autofix_agent.trigger_autofix_feature")
    @patch("sentry.seer.autofix.autofix_agent.SeerAgentClient")
    def test_root_cause_routes_to_seer_feature(
        self,
        mock_client_class: MagicMock,
        mock_feature: MagicMock,
        mock_scm_new: MagicMock,
        mock_broadcast: MagicMock,
        mock_check_quota: MagicMock,
        mock_record_run: MagicMock,
    ) -> None:
        """A new root-cause run dispatches the Autofix feature, emits the started
        webhook, and returns the feature run."""
        feature_run = self.create_seer_run(
            organization=self.group.organization, type="feature_run", seer_run_state_id=777
        )
        mock_feature.return_value = feature_run
        self._make_repo_and_projectrepo()
        mock_scm_new.return_value = _make_scm_mock(
            get_repository={"data": {"default_branch": "main"}},
            get_branch={"data": {"sha": "abc123"}},
        )

        result = trigger_autofix_agent(
            group=self.group,
            step=AutofixStep.ROOT_CAUSE,
            referrer=AutofixReferrer.UNKNOWN,
            run_id=None,
        )

        assert result == feature_run
        mock_feature.assert_called_once()
        assert mock_feature.call_args.args[0] == self.group
        feature_trigger = mock_feature.call_args.args[1]
        assert feature_trigger.step == AutofixStep.ROOT_CAUSE
        assert feature_trigger.existing_run_id is None
        assert feature_trigger.insert_index is None
        assert feature_trigger.step_args is not None
        assert feature_trigger.step_args.repo_pins == {
            "owner/repo": {
                "sha": "abc123",
                "branch": "main",
                "base_sha": "abc123",
                "base_branch": "main",
            }
        }
        # Legacy explorer run is not started for a root-cause kickoff.
        mock_client_class.return_value.start_run.assert_not_called()
        # the started webhook still fires, pointing at the feature run
        mock_broadcast.assert_called_once()
        payload = mock_broadcast.call_args.kwargs["payload"]
        assert (
            mock_broadcast.call_args.kwargs["event_name"] == SeerActionType.ROOT_CAUSE_STARTED.value
        )
        assert payload["run_id"] == 777
        assert payload["sentry_run_id"] == str(feature_run.uuid)

    @patch("sentry.seer.autofix.autofix_agent.broadcast_webhooks_for_organization.delay")
    @patch("sentry.seer.autofix.autofix_agent.trigger_autofix_feature")
    def test_solution_routes_to_seer_feature(
        self, mock_feature: MagicMock, mock_broadcast: MagicMock
    ) -> None:
        existing_run = self.create_seer_run(
            organization=self.group.organization, seer_run_state_id=777
        )
        self.create_seer_agent_run(
            run=existing_run, group=self.group, project=self.group.project, source="autofix"
        )
        mock_feature.return_value = existing_run

        result = trigger_autofix_agent(
            group=self.group,
            step=AutofixStep.SOLUTION,
            referrer=AutofixReferrer.UNKNOWN,
            run_id=777,
            user_context="Keep compatibility",
            insert_index=3,
        )

        assert result == existing_run
        mock_feature.assert_called_once()
        feature_trigger = mock_feature.call_args.args[1]
        assert feature_trigger.step == AutofixStep.SOLUTION
        assert feature_trigger.existing_run_id == 777
        assert feature_trigger.insert_index == 3
        assert feature_trigger.user_context == "Keep compatibility"
        mock_broadcast.assert_called_once()
        assert (
            mock_broadcast.call_args.kwargs["event_name"] == SeerActionType.SOLUTION_STARTED.value
        )
        assert mock_broadcast.call_args.kwargs["payload"] == {
            "run_id": 777,
            "sentry_run_id": str(existing_run.uuid),
            "group_id": self.group.id,
        }

    @patch("sentry.seer.autofix.autofix_agent.broadcast_webhooks_for_organization.delay")
    @patch("sentry.seer.autofix.autofix_agent.trigger_autofix_feature")
    def test_solution_without_prior_run_routes_to_seer_feature(
        self, mock_feature: MagicMock, mock_broadcast: MagicMock
    ) -> None:
        feature_run = self.create_seer_run(
            organization=self.group.organization,
            seer_run_state_id=777,
            type="feature_run",
        )
        mock_feature.return_value = feature_run

        result = trigger_autofix_agent(
            group=self.group,
            step=AutofixStep.SOLUTION,
            referrer=AutofixReferrer.UNKNOWN,
        )

        assert result == feature_run
        mock_feature.assert_called_once()
        feature_trigger = mock_feature.call_args.args[1]
        assert feature_trigger.step == AutofixStep.SOLUTION
        assert feature_trigger.existing_run_id is None
        assert feature_trigger.step_args.should_run_repo_checks is True
        mock_broadcast.assert_called_once()
        assert (
            mock_broadcast.call_args.kwargs["event_name"] == SeerActionType.SOLUTION_STARTED.value
        )

    @patch("sentry.seer.autofix.autofix_agent.record_seer_activity")
    @patch("sentry.seer.autofix.autofix_agent.SeerAutofixOperator.has_access", return_value=True)
    @patch("sentry.seer.autofix.autofix_agent.broadcast_webhooks_for_organization.delay")
    @patch("sentry.seer.autofix.autofix_agent.trigger_autofix_feature")
    def test_code_changes_routes_to_seer_feature(
        self,
        mock_feature: MagicMock,
        mock_broadcast: MagicMock,
        mock_has_access: MagicMock,
        mock_record_activity: MagicMock,
    ) -> None:
        existing_run = self.create_seer_run(
            organization=self.group.organization, seer_run_state_id=777
        )
        self.create_seer_agent_run(
            run=existing_run, group=self.group, project=self.group.project, source="autofix"
        )
        mock_feature.return_value = existing_run

        result = trigger_autofix_agent(
            group=self.group,
            step=AutofixStep.CODE_CHANGES,
            referrer=AutofixReferrer.UNKNOWN,
            run_id=777,
            user_context="Keep compatibility",
            insert_index=3,
            actor_user_id=self.user.id,
        )

        assert result == existing_run
        mock_feature.assert_called_once()
        feature_trigger = mock_feature.call_args.args[1]
        assert feature_trigger.step == AutofixStep.CODE_CHANGES
        assert feature_trigger.existing_run_id == 777
        assert feature_trigger.insert_index == 3
        assert feature_trigger.user_context == "Keep compatibility"
        assert feature_trigger.step_args.should_run_repo_checks is True
        mock_broadcast.assert_called_once()
        assert mock_broadcast.call_args.kwargs["event_name"] == SeerActionType.CODING_STARTED.value
        assert mock_broadcast.call_args.kwargs["payload"] == {
            "run_id": 777,
            "sentry_run_id": str(existing_run.uuid),
            "group_id": self.group.id,
        }
        assert mock_record_activity.call_args.kwargs["activity_attribution"] == {
            "referrer": AutofixReferrer.UNKNOWN,
            "actor_user_id": self.user.id,
        }

    @patch("sentry.seer.autofix.autofix_agent.record_seer_activity")
    @patch("sentry.seer.autofix.autofix_agent.SeerAutofixOperator.has_access", return_value=True)
    @patch("sentry.seer.autofix.autofix_agent.broadcast_webhooks_for_organization.delay")
    @patch("sentry.seer.autofix.autofix_agent.trigger_autofix_feature")
    def test_continued_solution_attributes_actor(
        self,
        mock_feature: MagicMock,
        mock_broadcast: MagicMock,
        mock_has_access: MagicMock,
        mock_record_activity: MagicMock,
    ) -> None:
        existing_run = self.create_seer_run(
            organization=self.group.organization, seer_run_state_id=777
        )
        self.create_seer_agent_run(
            run=existing_run, group=self.group, project=self.group.project, source="autofix"
        )
        mock_feature.return_value = existing_run

        trigger_autofix_agent(
            group=self.group,
            step=AutofixStep.SOLUTION,
            referrer=AutofixReferrer.UNKNOWN,
            run_id=777,
            actor_user_id=self.user.id,
        )

        assert (
            mock_broadcast.call_args.kwargs["event_name"] == SeerActionType.SOLUTION_STARTED.value
        )
        assert mock_record_activity.call_args.kwargs["activity_attribution"] == {
            "referrer": AutofixReferrer.UNKNOWN,
            "actor_user_id": self.user.id,
        }

    @patch("sentry.seer.autofix.autofix_agent.record_seer_activity")
    @patch("sentry.seer.autofix.autofix_agent.SeerAutofixOperator.has_access", return_value=True)
    @patch("sentry.seer.autofix.autofix_agent.broadcast_webhooks_for_organization.delay")
    @patch("sentry.seer.autofix.autofix_agent.trigger_autofix_feature")
    def test_root_cause_without_actor_is_unattributed(
        self,
        mock_feature: MagicMock,
        mock_broadcast: MagicMock,
        mock_has_access: MagicMock,
        mock_record_activity: MagicMock,
    ) -> None:
        mock_feature.return_value = self.create_seer_run(
            organization=self.group.organization,
            seer_run_state_id=777,
            type="feature_run",
        )

        trigger_autofix_agent(
            group=self.group,
            step=AutofixStep.ROOT_CAUSE,
            referrer=AutofixReferrer.UNKNOWN,
        )

        assert mock_record_activity.call_args.kwargs["activity_attribution"] is None

    @patch("sentry.seer.autofix.autofix_agent.broadcast_webhooks_for_organization.delay")
    @patch("sentry.seer.autofix.autofix_agent.trigger_autofix_feature")
    def test_code_changes_without_prior_run_routes_to_seer_feature(
        self, mock_feature: MagicMock, mock_broadcast: MagicMock
    ) -> None:
        feature_run = self.create_seer_run(
            organization=self.group.organization,
            seer_run_state_id=777,
            type="feature_run",
        )
        mock_feature.return_value = feature_run

        result = trigger_autofix_agent(
            group=self.group,
            step=AutofixStep.CODE_CHANGES,
            referrer=AutofixReferrer.UNKNOWN,
        )

        assert result == feature_run
        mock_feature.assert_called_once()
        feature_trigger = mock_feature.call_args.args[1]
        assert feature_trigger.step == AutofixStep.CODE_CHANGES
        assert feature_trigger.existing_run_id is None
        assert feature_trigger.step_args.should_run_repo_checks is True
        mock_broadcast.assert_called_once()
        assert mock_broadcast.call_args.kwargs["event_name"] == SeerActionType.CODING_STARTED.value

    @patch("sentry.seer.autofix.autofix_agent.broadcast_webhooks_for_organization.delay")
    @patch("sentry.seer.autofix.autofix_agent.trigger_autofix_feature")
    @patch("sentry.seer.autofix.autofix_agent.SeerAgentClient")
    def test_pr_iteration_routes_to_seer_feature(
        self, mock_client_class: MagicMock, mock_feature: MagicMock, mock_broadcast: MagicMock
    ) -> None:
        author = SeerCommitAuthor(name="Mona", email="1+octocat@users.noreply.github.com")
        mock_client_class.return_value.get_run.return_value = _state_with_blocks(
            [_iteration_block(1)],
            group_id=self.group.id,
            repo_pr_states={
                "owner/repo": RepoPRState(
                    repo_name="owner/repo", pr_url="https://example.com/pull/7"
                ),
                "owner/pending": RepoPRState(repo_name="owner/pending"),
            },
        )
        existing_run = self.create_seer_run(
            organization=self.group.organization, seer_run_state_id=67890
        )
        self.create_seer_agent_run(
            run=existing_run, group=self.group, project=self.group.project, source="autofix"
        )
        mock_feature.return_value = existing_run

        result = trigger_autofix_agent(
            group=self.group,
            step=AutofixStep.PR_ITERATION,
            referrer=AutofixReferrer.GITHUB_PR_COMMENT,
            run_id=67890,
            user_context="Rename the helper.",
            feedback=[
                Feedback(
                    source=UserUIFeedbackSource(
                        source_id="fb-1",
                        user_id=self.user.id,
                        user_feedback="Rename the helper.",
                    )
                )
            ],
            commit_author=author,
            iteration_id=41,
        )

        assert result == existing_run
        feature_trigger = mock_feature.call_args.args[1]
        assert feature_trigger.step == AutofixStep.PR_ITERATION
        assert feature_trigger.existing_run_id == 67890
        assert feature_trigger.user_context == "Rename the helper."
        step_args = feature_trigger.step_args
        assert step_args.iteration_index == 2
        assert step_args.iteration_id == 41
        assert step_args.pr_urls == {"owner/repo": "https://example.com/pull/7"}
        assert json.loads(step_args.commit_author) == author
        (feedback_item,) = json.loads(step_args.feedback)
        assert feedback_item["text"] == "Rename the helper."
        broadcast_kwargs = mock_broadcast.call_args.kwargs
        assert broadcast_kwargs["event_name"] == SeerActionType.ITERATION_STARTED.value
        assert broadcast_kwargs["payload"]["iteration_index"] == 2
        assert "referrer" not in broadcast_kwargs["payload"]

    @patch("sentry.seer.autofix.autofix_agent.trigger_autofix_feature")
    @patch("sentry.seer.autofix.autofix_agent.SeerAgentClient")
    def test_pr_iteration_requires_existing_pr(
        self, mock_client_class: MagicMock, mock_feature: MagicMock
    ) -> None:
        mock_client_class.return_value.get_run.return_value = _state_with_blocks(
            [], group_id=self.group.id
        )
        existing_run = self.create_seer_run(
            organization=self.group.organization, seer_run_state_id=67890
        )
        self.create_seer_agent_run(
            run=existing_run, group=self.group, project=self.group.project, source="autofix"
        )

        with pytest.raises(PrIterationNoPullRequestException):
            trigger_autofix_agent(
                group=self.group,
                step=AutofixStep.PR_ITERATION,
                referrer=AutofixReferrer.UNKNOWN,
                run_id=67890,
            )

        mock_feature.assert_not_called()

    @patch("sentry.quotas.backend.check_seer_quota", return_value=True)
    @patch("sentry.seer.autofix.autofix_agent.broadcast_webhooks_for_organization.delay")
    @patch("sentry.seer.autofix.autofix_agent.trigger_autofix_feature")
    def test_free_cohort_skips_quota_check(
        self, mock_feature: MagicMock, mock_broadcast: MagicMock, mock_check_quota: MagicMock
    ) -> None:
        mock_feature.return_value = self.create_seer_run(
            organization=self.group.organization, seer_run_state_id=12345
        )

        with (
            patch("sentry.seer.autofix.autofix_agent.features.has", return_value=False),
            patch("sentry.seer.autofix.feature.dispatch.is_free_cohort_org", return_value=True),
        ):
            trigger_autofix_agent(
                group=self.group,
                step=AutofixStep.CODE_CHANGES,
                referrer=AutofixReferrer.AGENTIC_TRIAGE,
                allow_free_cohort=True,
            )

        mock_check_quota.assert_not_called()
        assert mock_feature.call_args.args[1].allow_free_cohort is True

    @patch("sentry.quotas.backend.check_seer_quota", return_value=False)
    @patch("sentry.seer.autofix.autofix_agent.broadcast_webhooks_for_organization.delay")
    @patch("sentry.seer.autofix.autofix_agent.trigger_autofix_feature")
    def test_continued_run_permitted_with_no_remaining_budget(
        self, mock_feature: MagicMock, mock_broadcast: MagicMock, mock_check_quota: MagicMock
    ) -> None:
        seer_run = mirror_autofix_run(self, self.group, 67890)
        mock_feature.return_value = seer_run

        run = trigger_autofix_agent(
            group=self.group,
            step=AutofixStep.CODE_CHANGES,
            referrer=AutofixReferrer.UNKNOWN,
            run_id=67890,
        )

        assert run == seer_run
        mock_check_quota.assert_not_called()

    @patch("sentry.seer.autofix.autofix_agent.broadcast_webhooks_for_organization.delay")
    @patch("sentry.seer.autofix.autofix_agent.trigger_autofix_feature")
    @patch("sentry.seer.autofix.autofix_agent.SeerAgentClient")
    def test_continued_run_requires_matching_group(
        self, mock_client_class: MagicMock, mock_feature: MagicMock, mock_broadcast: MagicMock
    ) -> None:
        other_group = self.create_group(project=self.project)
        mirror_autofix_run(self, other_group, 67890)
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client
        mock_client.get_run.return_value = self._make_run_state(group_id=other_group.id)

        with pytest.raises(SeerPermissionError, match="Unknown run id for group"):
            trigger_autofix_agent(
                group=self.group,
                step=AutofixStep.PR_ITERATION,
                referrer=AutofixReferrer.UNKNOWN,
                run_id=67890,
            )

        mock_client.get_run.assert_not_called()
        mock_feature.assert_not_called()
        mock_broadcast.assert_not_called()

    @patch("sentry.seer.autofix.autofix_agent.trigger_autofix_feature")
    @patch("sentry.seer.autofix.autofix_agent.SeerAgentClient")
    def test_continued_run_rejects_when_not_mirrored(
        self, mock_client_class: MagicMock, mock_feature: MagicMock
    ) -> None:
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client
        mock_client.get_run.return_value = self._make_run_state()

        with pytest.raises(SeerPermissionError, match="Unknown run id for group"):
            trigger_autofix_agent(
                group=self.group,
                step=AutofixStep.PR_ITERATION,
                referrer=AutofixReferrer.UNKNOWN,
                run_id=67890,
            )

        mock_client.get_run.assert_not_called()
        mock_feature.assert_not_called()

    @patch("sentry.seer.autofix.autofix_agent.trigger_autofix_feature")
    @patch("sentry.seer.autofix.autofix_agent.SeerAgentClient")
    def test_continued_run_rejects_foreign_project_even_when_metadata_matches(
        self, mock_client_class: MagicMock, mock_feature: MagicMock
    ) -> None:
        """Seer echoing this issue's group id must not authorize another project's run."""
        other_project = self.create_project(organization=self.group.organization)
        other_group = self.create_group(project=other_project)
        foreign_run = self.create_seer_run(
            organization=self.group.organization, seer_run_state_id=67890
        )
        self.create_seer_agent_run(
            run=foreign_run,
            group=other_group,
            project=other_project,
            source="autofix",
        )
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client
        mock_client.get_run.return_value = self._make_run_state()

        with pytest.raises(SeerPermissionError, match="Unknown run id for group"):
            trigger_autofix_agent(
                group=self.group,
                step=AutofixStep.PR_ITERATION,
                referrer=AutofixReferrer.UNKNOWN,
                run_id=67890,
            )

        mock_client.get_run.assert_not_called()
        mock_feature.assert_not_called()

    @patch("sentry.seer.autofix.autofix_agent.trigger_autofix_feature")
    def test_solution_rejects_run_from_another_project(self, mock_feature: MagicMock) -> None:
        other_project = self.create_project(organization=self.group.organization)
        other_group = self.create_group(project=other_project)
        foreign_run = self.create_seer_run(
            organization=self.group.organization, seer_run_state_id=777
        )
        self.create_seer_agent_run(
            run=foreign_run,
            group=other_group,
            project=other_project,
            source="autofix",
        )

        with pytest.raises(SeerPermissionError, match="Unknown run id for group"):
            trigger_autofix_agent(
                group=self.group,
                step=AutofixStep.SOLUTION,
                referrer=AutofixReferrer.UNKNOWN,
                run_id=777,
                user_context="Find a solution",
            )

        mock_feature.assert_not_called()

    def _make_repo_and_projectrepo(
        self,
        *,
        owner: str = "owner",
        name: str = "repo",
        external_id: str = "123",
        branch_name: str | None = None,
    ) -> None:
        repository = self.create_repo(
            project=self.project,
            provider="integrations:github",
            integration_id=self.integration.id,
            external_id=external_id,
            name=f"{owner}/{name}",
        )
        self.create_seer_project_repository(
            project=self.project,
            repository=repository,
            branch_name=branch_name,
        )


def _trigger_attempts(mock_incr: MagicMock) -> list[dict[str, str]]:
    return [
        call.kwargs["tags"]
        for call in mock_incr.call_args_list
        if call.args and call.args[0] == "autofix.trigger.attempt"
    ]


@patch("sentry.seer.autofix.autofix_agent.broadcast_webhooks_for_organization.delay")
@patch("sentry.quotas.backend.record_seer_run")
@patch("sentry.quotas.backend.check_seer_quota", return_value=True)
@patch("sentry.utils.metrics.incr")
@patch("sentry.seer.autofix.autofix_agent.SeerAgentClient")
class TestTriggerAutofixAgentAttemptMetric(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.group = self.create_group(project=self.project)

    @patch("sentry.seer.autofix.autofix_agent.trigger_autofix_feature")
    def test_counts_success(
        self,
        mock_feature: MagicMock,
        mock_client_class: MagicMock,
        mock_incr: MagicMock,
        mock_check_quota: MagicMock,
        mock_record_run: MagicMock,
        mock_broadcast: MagicMock,
    ) -> None:
        mock_feature.return_value = self.create_seer_run(
            organization=self.group.organization, seer_run_state_id=123
        )

        trigger_autofix_agent(
            group=self.group,
            step=AutofixStep.CODE_CHANGES,
            referrer=AutofixReferrer.GROUP_AUTOFIX_ENDPOINT,
        )

        assert _trigger_attempts(mock_incr) == [
            {
                "referrer": "api.group_ai_autofix",
                "step": "code_changes",
                "outcome": "success",
                "reason": "none",
            }
        ]

    def test_counts_declined_when_no_quota(
        self,
        mock_client_class: MagicMock,
        mock_incr: MagicMock,
        mock_check_quota: MagicMock,
        mock_record_run: MagicMock,
        mock_broadcast: MagicMock,
    ) -> None:
        mock_check_quota.return_value = False

        with pytest.raises(NoSeerQuotaException):
            trigger_autofix_agent(
                self.group,
                AutofixStep.ROOT_CAUSE,
                AutofixReferrer.ISSUE_SUMMARY_POST_PROCESS_FIXABILITY,
            )

        assert _trigger_attempts(mock_incr) == [
            {
                "referrer": "issue_summary.post_process_fixability",
                "step": "root_cause",
                "outcome": "declined",
                "reason": "no_quota",
            }
        ]

    @with_feature("organizations:token-billed-seer-enabled")
    @patch(
        "sentry.seer_credit.backend.check_seer_credits",
        return_value=CheckSeerCreditsResponse(has_enough_credits=False),
    )
    def test_counts_declined_when_out_of_credits(
        self,
        mock_check_seer_credits: MagicMock,
        mock_client_class: MagicMock,
        mock_incr: MagicMock,
        mock_check_quota: MagicMock,
        mock_record_run: MagicMock,
        mock_broadcast: MagicMock,
    ) -> None:
        with pytest.raises(SeerOutOfCreditsException):
            trigger_autofix_agent(
                self.group,
                AutofixStep.ROOT_CAUSE,
                AutofixReferrer.ISSUE_SUMMARY_POST_PROCESS_FIXABILITY,
            )

        assert _trigger_attempts(mock_incr) == [
            {
                "referrer": "issue_summary.post_process_fixability",
                "step": "root_cause",
                "outcome": "declined",
                "reason": "out_of_credits",
            }
        ]

    @patch("sentry.seer.autofix.autofix_agent.trigger_autofix_feature")
    def test_counts_error_when_seer_rejects_run(
        self,
        mock_feature: MagicMock,
        mock_client_class: MagicMock,
        mock_incr: MagicMock,
        mock_check_quota: MagicMock,
        mock_record_run: MagicMock,
        mock_broadcast: MagicMock,
    ) -> None:
        mock_feature.side_effect = SeerApiError("Seer request failed", 500)

        with pytest.raises(SeerApiError):
            trigger_autofix_agent(
                group=self.group,
                step=AutofixStep.CODE_CHANGES,
                referrer=AutofixReferrer.SLACK,
            )

        assert _trigger_attempts(mock_incr) == [
            {"referrer": "slack", "step": "code_changes", "outcome": "error", "reason": "none"}
        ]


class TestBuildRepoPins(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.group = self.create_group(project=self.project)

    def _make_repo_and_projectrepo(
        self,
        *,
        owner: str = "owner",
        name: str = "repo",
        external_id: str = "123",
        branch_name: str | None = None,
    ) -> None:
        repository = self.create_repo(
            project=self.project,
            provider="integrations:github",
            integration_id=self.integration.id,
            external_id=external_id,
            name=f"{owner}/{name}",
        )
        self.create_seer_project_repository(
            project=self.project,
            repository=repository,
            branch_name=branch_name,
        )

    def test_returns_none_without_repos(self) -> None:
        assert _build_repo_pins(self.group, AutofixReferrer.UNKNOWN) is None

    @patch("sentry.scm.factory.new")
    def test_builds_base_shas_using_default_branch(self, mock_scm_new: MagicMock) -> None:
        self._make_repo_and_projectrepo()
        mock_scm = _make_scm_mock(
            get_repository={"data": {"default_branch": "main"}},
            get_branch={"data": {"sha": "deadbeef"}},
        )
        mock_scm_new.return_value = mock_scm

        result = _build_repo_pins(self.group, AutofixReferrer.UNKNOWN)

        assert result is not None
        assert result == {
            "owner/repo": {
                "sha": "deadbeef",
                "branch": "main",
                "base_sha": "deadbeef",
                "base_branch": "main",
            }
        }
        mock_scm.get_branch.assert_called_once_with("main")

    @patch("sentry.scm.factory.new")
    def test_uses_branch_name_override(self, mock_scm_new: MagicMock) -> None:
        self._make_repo_and_projectrepo(branch_name="release/v2")
        mock_scm = _make_scm_mock(get_branch={"data": {"sha": "abc"}})
        mock_scm_new.return_value = mock_scm

        result = _build_repo_pins(self.group, AutofixReferrer.UNKNOWN)

        assert result is not None
        assert result == {
            "owner/repo": {
                "sha": "abc",
                "branch": "release/v2",
                "base_sha": "abc",
                "base_branch": "release/v2",
            }
        }
        mock_scm.get_repository.assert_not_called()
        mock_scm.get_branch.assert_called_once_with("release/v2")

    @patch("sentry.seer.autofix.autofix_agent.logger")
    @patch("sentry.scm.factory.new")
    def test_skips_repo_when_scm_raises(
        self, mock_scm_new: MagicMock, mock_logger: MagicMock
    ) -> None:
        self._make_repo_and_projectrepo()
        mock_scm_new.side_effect = Exception("boom")

        assert _build_repo_pins(self.group, AutofixReferrer.UNKNOWN) is None
        mock_logger.exception.assert_called_once()

    @patch("sentry.seer.autofix.autofix_agent.logger")
    @patch("sentry.scm.factory.new")
    def test_skips_repo_without_integration(
        self, mock_scm_new: MagicMock, mock_logger: MagicMock
    ) -> None:
        repository = self.create_repo(
            project=self.project,
            provider="github",
            external_id="456",
            name="owner/legacy",
        )
        self.create_seer_project_repository(project=self.project, repository=repository)

        assert _build_repo_pins(self.group, AutofixReferrer.UNKNOWN) is None
        mock_scm_new.assert_not_called()
        mock_logger.exception.assert_not_called()

    @patch("sentry.scm.factory.new")
    def test_skips_repo_without_resolvable_branch(self, mock_scm_new: MagicMock) -> None:
        self._make_repo_and_projectrepo()
        mock_scm = _make_scm_mock(get_repository={"data": {"default_branch": None}})
        mock_scm_new.return_value = mock_scm

        assert _build_repo_pins(self.group, AutofixReferrer.UNKNOWN) is None
        mock_scm.get_branch.assert_not_called()

    @patch("sentry.scm.factory.new")
    def test_includes_only_repos_with_resolved_sha(self, mock_scm_new: MagicMock) -> None:
        self._make_repo_and_projectrepo(name="repo-ok", external_id="1")
        self._make_repo_and_projectrepo(name="repo-bad", external_id="2")

        ok_scm = _make_scm_mock(
            get_repository={"data": {"default_branch": "main"}},
            get_branch={"data": {"sha": "sha-ok"}},
        )
        bad_scm = _make_scm_mock(
            get_repository={"data": {"default_branch": "main"}},
            get_branch={"data": {"sha": ""}},
        )
        mock_scm_new.side_effect = [ok_scm, bad_scm]

        result = _build_repo_pins(self.group, AutofixReferrer.UNKNOWN)

        assert result is not None
        assert result == {
            "owner/repo-ok": {
                "sha": "sha-ok",
                "branch": "main",
                "base_sha": "sha-ok",
                "base_branch": "main",
            }
        }

    @patch("sentry.scm.factory.new")
    def test_resolves_repos_concurrently_in_preference_order(self, mock_scm_new: MagicMock) -> None:
        for i in range(3):
            self._make_repo_and_projectrepo(name=f"repo-{i}", external_id=str(i))

        # The first repo's lookup only finishes once the last repo's has, which
        # can't happen if the repos are resolved one after another.
        last_resolved = threading.Event()

        def first_branch(branch: str) -> dict[str, Any]:
            if not last_resolved.wait(timeout=5):
                raise TimeoutError("repos were resolved one after another")
            return {"data": {"sha": "sha-0"}}

        def last_branch(branch: str) -> dict[str, Any]:
            last_resolved.set()
            return {"data": {"sha": "sha-2"}}

        scms = [
            _make_scm_mock(get_repository={"data": {"default_branch": "main"}}) for _ in range(3)
        ]
        scms[0].get_branch.side_effect = first_branch
        scms[1].get_branch.return_value = {"data": {"sha": "sha-1"}}
        scms[2].get_branch.side_effect = last_branch
        mock_scm_new.side_effect = scms

        result = _build_repo_pins(self.group, AutofixReferrer.UNKNOWN)

        assert result is not None
        assert list(result) == ["owner/repo-0", "owner/repo-1", "owner/repo-2"]
        assert [pin.sha for pin in result.values()] == ["sha-0", "sha-1", "sha-2"]

    @patch(
        "sentry.seer.autofix.autofix_agent.ContextPropagatingThreadPoolExecutor",
        wraps=ContextPropagatingThreadPoolExecutor,
    )
    @patch("sentry.scm.factory.new")
    def test_caps_the_pool_and_queues_the_other_repos(
        self, mock_scm_new: MagicMock, mock_executor: MagicMock
    ) -> None:
        repo_count = _REPO_PIN_MAX_WORKERS + 2
        for i in range(repo_count):
            self._make_repo_and_projectrepo(name=f"repo-{i}", external_id=str(i))
        mock_scm_new.return_value = _make_scm_mock(
            get_repository={"data": {"default_branch": "main"}},
            get_branch={"data": {"sha": "abc"}},
        )

        result = _build_repo_pins(self.group, AutofixReferrer.UNKNOWN)

        assert mock_executor.call_args.kwargs["max_workers"] == _REPO_PIN_MAX_WORKERS
        assert result is not None
        assert list(result) == [f"owner/repo-{i}" for i in range(repo_count)]

    @patch("sentry.seer.autofix.autofix_agent.logger")
    @patch("sentry.scm.factory.new")
    def test_skips_repo_when_branch_lookup_raises(
        self, mock_scm_new: MagicMock, mock_logger: MagicMock
    ) -> None:
        self._make_repo_and_projectrepo(name="repo-ok", external_id="1")
        self._make_repo_and_projectrepo(name="repo-bad", external_id="2")

        ok_scm = _make_scm_mock(
            get_repository={"data": {"default_branch": "main"}},
            get_branch={"data": {"sha": "sha-ok"}},
        )
        bad_scm = _make_scm_mock(get_repository={"data": {"default_branch": "main"}})
        bad_scm.get_branch.side_effect = Exception("boom")
        mock_scm_new.side_effect = [ok_scm, bad_scm]

        result = _build_repo_pins(self.group, AutofixReferrer.UNKNOWN)

        assert result is not None
        assert list(result) == ["owner/repo-ok"]
        mock_logger.exception.assert_called_once()


@with_feature("organizations:token-billed-seer-enabled")
class TestBuildRepoPinsEventMatchedRepos(TestCase, SnubaTestCase):
    @patch("sentry.scm.factory.new")
    def test_pins_repo_matching_the_event_past_the_limit(self, mock_scm_new: MagicMock) -> None:
        for name in [*(f"filler-{i}" for i in range(MAX_SEER_REPOS_PER_PROJECT + 2)), "billing"]:
            repo = self.create_repo(
                project=self.project,
                provider="integrations:github",
                integration_id=self.integration.id,
                external_id=name,
                name=f"owner/{name}",
            )
            project_repo = self.create_project_repository(
                project=self.project, repository=repo, source=ProjectRepositorySource.AUTO_EVENT
            )
        self.create_code_mapping(
            project=self.project,
            repo=repo,
            project_repository=project_repo,
            stack_root="billing/",
            source_root="src/billing/",
        )
        event = self.store_event(
            data={
                "platform": "python",
                "timestamp": before_now(minutes=1).isoformat(),
                "exception": {
                    "values": [
                        {
                            "type": "ValueError",
                            "stacktrace": {
                                "frames": [{"filename": "billing/charge.py", "in_app": True}]
                            },
                        }
                    ]
                },
            },
            project_id=self.project.id,
        )
        assert event.group is not None
        mock_scm_new.return_value = _make_scm_mock(
            get_repository={"data": {"default_branch": "main"}},
            get_branch={"data": {"sha": "abc"}},
        )

        result = _build_repo_pins(event.group, AutofixReferrer.UNKNOWN)

        assert result is not None
        assert len(result) == MAX_SEER_REPOS_PER_PROJECT
        assert "owner/billing" in result


class TestTriggerCodingAgentHandoff(TestCase):
    """Tests for trigger_coding_agent_handoff function."""

    def setUp(self) -> None:
        super().setUp()
        self.group = self.create_group(project=self.project)
        mirror_autofix_run(self, self.group, 123)

    def _make_run_state(
        self, artifacts: list[Artifact] | None = None, group_id: int | None = None
    ) -> SeerRunState:
        """Helper to create a SeerRunState with given artifacts."""
        return SeerRunState(
            run_id=123,
            blocks=[
                MemoryBlock(
                    id="block-1",
                    message=Message(role="assistant", content="Analysis"),
                    timestamp="2024-01-01T00:00:00Z",
                    artifacts=artifacts or [],
                    merged_file_patches=[],
                )
            ],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
            repo_pr_states={},
            metadata={"group_id": group_id if group_id is not None else self.group.id},
        )

    def _make_repo_and_projectrepo(
        self,
        *,
        owner: str = "owner",
        name: str = "repo",
        external_id: str = "123",
        branch_name: str | None = None,
    ) -> None:
        """Create a Repository and link it to self.project via SeerProjectRepository."""
        repository = self.create_repo(
            project=self.project,
            provider="integrations:github",
            integration_id=self.integration.id,
            external_id=external_id,
            name=f"{owner}/{name}",
        )
        self.create_seer_project_repository(
            project=self.project,
            repository=repository,
            branch_name=branch_name,
        )

    def _make_handoff(self, *, auto_create_pr: bool) -> None:
        """Set project options so read_preference_from_sentry_db populates automation_handoff."""
        self.project.update_option("sentry:seer_automation_handoff_point", "root_cause")
        self.project.update_option(
            "sentry:seer_automation_handoff_target", "cursor_background_agent"
        )
        self.project.update_option("sentry:seer_automation_handoff_integration_id", 456)
        self.project.update_option("sentry:seer_automation_handoff_auto_create_pr", auto_create_pr)

    @patch("sentry.seer.autofix.autofix_agent.SeerAgentClient")
    def test_trigger_coding_agent_handoff_success(self, mock_client_class: MagicMock) -> None:
        """Test successful coding agent handoff."""
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client
        mock_client.get_run.return_value = self._make_run_state(
            [
                Artifact(
                    key="root_cause",
                    data={"one_line_description": "Bug found"},
                    reason="test",
                )
            ]
        )
        mock_client.launch_coding_agents.return_value = {
            "successes": [{"repo_name": "owner/repo"}],
            "failures": [],
        }
        self._make_repo_and_projectrepo()

        result = trigger_coding_agent_handoff(
            group=self.group,
            run_id=123,
            referrer=AutofixReferrer.UNKNOWN,
            integration_id=456,
        )

        assert len(result["successes"]) == 1
        mock_client.get_run.assert_called_once_with(123)
        mock_client.launch_coding_agents.assert_called_once()
        # Verify repos came from preferences (as SeerRepoDefinition objects)
        call_kwargs = mock_client.launch_coding_agents.call_args.kwargs
        repos = call_kwargs["repos"]
        assert len(repos) == 1
        assert repos[0].owner == "owner"
        assert repos[0].name == "repo"
        assert call_kwargs["issue_short_id"] == self.group.qualified_short_id
        assert (
            f"Fixes [{self.group.qualified_short_id}]"
            f"({self.group.get_absolute_url(params={'seerDrawer': 'true'})})"
            in call_kwargs["prompt"]
        )

    @patch("sentry.seer.autofix.autofix_agent.SeerAgentClient")
    def test_trigger_coding_agent_handoff_includes_linked_linear_issue(
        self, mock_client_class: MagicMock
    ) -> None:
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client
        mock_client.get_run.return_value = self._make_run_state()
        mock_client.launch_coding_agents.return_value = {"successes": [], "failures": []}
        self._make_repo_and_projectrepo()
        self.create_platform_external_issue(
            group=self.group,
            service_type="linear",
            display_name="PROJ#123",
            web_url="https://linear.app/proj/issue/PROJ-123",
        )

        trigger_coding_agent_handoff(
            group=self.group,
            run_id=123,
            referrer=AutofixReferrer.UNKNOWN,
            integration_id=456,
        )

        prompt = mock_client.launch_coding_agents.call_args.kwargs["prompt"]
        assert "Fixes [PROJ-123](https://linear.app/proj/issue/PROJ-123)" in prompt

    @patch("sentry.seer.autofix.autofix_agent.SeerAgentClient")
    def test_trigger_coding_agent_handoff_includes_linked_jira_issues(
        self, mock_client_class: MagicMock
    ) -> None:
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client
        mock_client.get_run.return_value = self._make_run_state()
        mock_client.launch_coding_agents.return_value = {"successes": [], "failures": []}
        self._make_repo_and_projectrepo()
        jira = self.create_integration(
            organization=self.organization, external_id="jira:1", provider="jira"
        )
        jira_server = self.create_integration(
            organization=self.organization, external_id="jira_server:1", provider="jira_server"
        )
        github = self.create_integration(
            organization=self.organization, external_id="github:1", provider="github"
        )
        self.create_integration_external_issue(group=self.group, integration=jira, key="APP-123")
        self.create_integration_external_issue(
            group=self.group, integration=jira_server, key="OPS_2-7"
        )
        self.create_integration_external_issue(
            group=self.group, integration=github, key="owner/repo#9"
        )
        self.create_integration_external_issue(
            group=self.group, integration=jira, key="not a jira key"
        )

        trigger_coding_agent_handoff(
            group=self.group,
            run_id=123,
            referrer=AutofixReferrer.UNKNOWN,
            integration_id=456,
        )

        prompt = mock_client.launch_coding_agents.call_args.kwargs["prompt"]
        assert "linked to these external issues: APP-123, OPS_2-7." in prompt
        assert "owner/repo#9" not in prompt
        assert "not a jira key" not in prompt
        assert "Fixes APP-123" not in prompt

    @patch("sentry.seer.autofix.analytics.analytics.record")
    @patch("sentry.seer.autofix.autofix_agent.SeerAgentClient")
    def test_trigger_coding_agent_handoff_records_referrer(
        self, mock_client_class: MagicMock, mock_record: MagicMock
    ) -> None:
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client
        mock_client.get_run.return_value = self._make_run_state()
        mock_client.launch_coding_agents.return_value = {
            "successes": [{"repo_name": "owner/repo"}],
            "failures": [],
        }
        self._make_repo_and_projectrepo()

        trigger_coding_agent_handoff(
            group=self.group,
            run_id=123,
            referrer=AutofixReferrer.SLACK,
            integration_id=456,
        )

        event = mock_record.call_args.args[0]
        assert event.referrer == AutofixReferrer.SLACK.value

    @patch("sentry.seer.autofix.autofix_agent.SeerAgentClient")
    def test_trigger_coding_agent_handoff_no_repos(self, mock_client_class: MagicMock) -> None:
        """Test handoff with no repositories in preferences returns failure."""
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client

        result = trigger_coding_agent_handoff(
            group=self.group,
            run_id=123,
            referrer=AutofixReferrer.UNKNOWN,
            integration_id=456,
        )

        assert len(result["failures"]) == 1
        assert "No repositories configured" in result["failures"][0]["error_message"]
        mock_client.launch_coding_agents.assert_not_called()

    @patch("sentry.seer.autofix.autofix_agent.SeerAgentClient")
    def test_trigger_coding_agent_handoff_rejects_run_from_different_group(
        self, mock_client_class: MagicMock
    ) -> None:
        other_group = self.create_group(project=self.project)
        SeerAgentRun.objects.filter(run__seer_run_state_id=123).update(group_id=other_group.id)
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client
        mock_client.get_run.return_value = self._make_run_state(group_id=self.group.id)
        self._make_repo_and_projectrepo()

        with pytest.raises(SeerPermissionError, match="Unknown run id for group"):
            trigger_coding_agent_handoff(
                group=self.group,
                run_id=123,
                referrer=AutofixReferrer.UNKNOWN,
                integration_id=456,
            )

        mock_client.get_run.assert_not_called()
        mock_client.launch_coding_agents.assert_not_called()

    @patch("sentry.seer.autofix.autofix_agent.SeerAgentClient")
    def test_trigger_coding_agent_handoff_generates_prompt_from_artifacts(
        self, mock_client_class: MagicMock
    ) -> None:
        """Test that prompt is generated from run state artifacts."""
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client
        mock_client.get_run.return_value = self._make_run_state(
            [
                Artifact(
                    key="root_cause",
                    data={"one_line_description": "Memory leak in cache"},
                    reason="test",
                ),
                Artifact(
                    key="solution",
                    data={"one_line_summary": "Add TTL to cache"},
                    reason="test",
                ),
            ]
        )
        mock_client.launch_coding_agents.return_value = {
            "successes": [],
            "failures": [],
        }
        self._make_repo_and_projectrepo()

        trigger_coding_agent_handoff(
            group=self.group,
            run_id=123,
            referrer=AutofixReferrer.UNKNOWN,
            integration_id=456,
        )

        # Verify prompt was generated and passed to launch_coding_agents
        call_kwargs = mock_client.launch_coding_agents.call_args.kwargs
        prompt = call_kwargs["prompt"]
        assert "Memory leak in cache" in prompt
        assert "Add TTL to cache" in prompt

    @patch("sentry.seer.autofix.autofix_agent.SeerAgentClient")
    def test_trigger_coding_agent_handoff_uses_group_title_for_branch(
        self, mock_client_class: MagicMock
    ) -> None:
        """Test that branch_name_base is the group title behind a seer/ prefix."""
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client
        mock_client.get_run.return_value = self._make_run_state()
        mock_client.launch_coding_agents.return_value = {
            "successes": [],
            "failures": [],
        }
        self._make_repo_and_projectrepo()

        # Set a specific title on the group
        self.group.message = "NullPointerException in UserService"
        self.group.save()

        trigger_coding_agent_handoff(
            group=self.group,
            run_id=123,
            referrer=AutofixReferrer.UNKNOWN,
            integration_id=456,
        )

        call_kwargs = mock_client.launch_coding_agents.call_args.kwargs
        assert call_kwargs["branch_name_base"] == f"seer/{self.group.title}"

    @patch("sentry.seer.autofix.autofix_agent.SeerAgentClient")
    def test_trigger_coding_agent_handoff_fetches_auto_create_pr_from_preferences(
        self, mock_client_class: MagicMock
    ) -> None:
        """Test that auto_create_pr is fetched from project preferences."""
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client
        mock_client.get_run.return_value = self._make_run_state()
        mock_client.launch_coding_agents.return_value = {
            "successes": [],
            "failures": [],
        }
        self._make_repo_and_projectrepo()
        self._make_handoff(auto_create_pr=True)

        trigger_coding_agent_handoff(
            group=self.group,
            run_id=123,
            referrer=AutofixReferrer.UNKNOWN,
            integration_id=456,
        )

        call_kwargs = mock_client.launch_coding_agents.call_args.kwargs
        assert call_kwargs["auto_create_pr"] is True

    @patch("sentry.seer.autofix.autofix_agent.SeerAgentClient")
    def test_trigger_coding_agent_handoff_defaults_auto_create_pr_false(
        self, mock_client_class: MagicMock
    ) -> None:
        """Test that auto_create_pr defaults to False when automation_handoff not configured."""
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client
        mock_client.get_run.return_value = self._make_run_state()
        mock_client.launch_coding_agents.return_value = {
            "successes": [],
            "failures": [],
        }
        # Repos are set but auto_create_pr=False (no handoff config)
        self._make_repo_and_projectrepo()

        trigger_coding_agent_handoff(
            group=self.group,
            run_id=123,
            referrer=AutofixReferrer.UNKNOWN,
            integration_id=456,
        )

        call_kwargs = mock_client.launch_coding_agents.call_args.kwargs
        assert call_kwargs["auto_create_pr"] is False

    @patch("sentry.seer.autofix.autofix_agent.SeerAgentClient")
    def test_trigger_coding_agent_handoff_uses_auto_create_pr_override(
        self, mock_client_class: MagicMock
    ) -> None:
        """Test that manual handoff can force PR creation independent of automation settings."""
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client
        mock_client.get_run.return_value = self._make_run_state()
        mock_client.launch_coding_agents.return_value = {
            "successes": [],
            "failures": [],
        }
        self._make_repo_and_projectrepo()
        self._make_handoff(auto_create_pr=False)

        trigger_coding_agent_handoff(
            group=self.group,
            run_id=123,
            referrer=AutofixReferrer.UNKNOWN,
            integration_id=456,
            auto_create_pr=True,
        )

        call_kwargs = mock_client.launch_coding_agents.call_args.kwargs
        assert call_kwargs["auto_create_pr"] is True

    @patch("sentry.seer.autofix.autofix_agent.SeerAgentClient")
    def test_trigger_coding_agent_handoff_filters_to_relevant_repo(
        self, mock_client_class: MagicMock
    ) -> None:
        """Test that only the repo named in relevant_repo is passed to launch_coding_agents."""
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client
        mock_client.get_run.return_value = self._make_run_state(
            [
                Artifact(
                    key="root_cause",
                    data={"one_line_description": "Bug", "relevant_repo": "owner/relevant-repo"},
                    reason="test",
                )
            ]
        )
        mock_client.launch_coding_agents.return_value = {"successes": [], "failures": []}
        self._make_repo_and_projectrepo(name="relevant-repo", external_id="1")
        self._make_repo_and_projectrepo(name="other-repo", external_id="2")

        trigger_coding_agent_handoff(
            group=self.group,
            run_id=123,
            referrer=AutofixReferrer.UNKNOWN,
            integration_id=456,
        )

        repos = mock_client.launch_coding_agents.call_args.kwargs["repos"]
        assert len(repos) == 1
        assert repos[0].name == "relevant-repo"

    @patch("sentry.seer.autofix.autofix_agent.SeerAgentClient")
    def test_single_run_handoff_uses_first_relevant_repo_and_root_cause(
        self, mock_client_class: MagicMock
    ) -> None:
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client
        state = self._make_run_state(
            [
                Artifact(
                    key="single_run_root_cause",
                    data={
                        "headline": "Checkout crashes on empty carts",
                        "cause": "The total is read before the cart loads.",
                        "details": "`get_total` in cart.py reads `items` before `load` sets it.",
                        "relevant_repos": ["owner/relevant-repo", "owner/other-repo"],
                    },
                    reason="test",
                )
            ]
        )
        state.metadata = {"group_id": self.group.id, "feature_id": SINGLE_RUN_FEATURE_ID}
        mock_client.get_run.return_value = state
        mock_client.launch_coding_agents.return_value = {"successes": [], "failures": []}
        self._make_repo_and_projectrepo(name="other-repo", external_id="1")
        self._make_repo_and_projectrepo(name="relevant-repo", external_id="2")

        trigger_coding_agent_handoff(
            group=self.group,
            run_id=123,
            referrer=AutofixReferrer.UNKNOWN,
            integration_id=456,
        )

        call_kwargs = mock_client.launch_coding_agents.call_args.kwargs
        assert [repo.name for repo in call_kwargs["repos"]] == ["relevant-repo"]
        assert "## Root Cause Analysis" in call_kwargs["prompt"]
        assert "Checkout crashes on empty carts" in call_kwargs["prompt"]
        assert "The total is read before the cart loads." in call_kwargs["prompt"]
        assert (
            "`get_total` in cart.py reads `items` before `load` sets it." in call_kwargs["prompt"]
        )

    @patch("sentry.seer.autofix.autofix_agent.SeerAgentClient")
    def test_single_run_handoff_skips_relevant_repos_the_project_lacks(
        self, mock_client_class: MagicMock
    ) -> None:
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client
        state = self._make_run_state(
            [
                Artifact(
                    key="single_run_root_cause",
                    data={
                        "headline": "Checkout crashes on empty carts",
                        "cause": "The total is read before the cart loads.",
                        "relevant_repos": ["owner/unconfigured-repo", "owner/relevant-repo"],
                    },
                    reason="test",
                )
            ]
        )
        state.metadata = {"group_id": self.group.id, "feature_id": SINGLE_RUN_FEATURE_ID}
        mock_client.get_run.return_value = state
        mock_client.launch_coding_agents.return_value = {"successes": [], "failures": []}
        self._make_repo_and_projectrepo(name="other-repo", external_id="1")
        self._make_repo_and_projectrepo(name="relevant-repo", external_id="2")

        trigger_coding_agent_handoff(
            group=self.group,
            run_id=123,
            referrer=AutofixReferrer.UNKNOWN,
            integration_id=456,
        )

        repos = mock_client.launch_coding_agents.call_args.kwargs["repos"]
        assert [repo.name for repo in repos] == ["relevant-repo"]

    @patch("sentry.seer.autofix.autofix_agent.logger")
    @patch("sentry.seer.autofix.autofix_agent.SeerAgentClient")
    def test_trigger_coding_agent_handoff_falls_back_to_first_repo_when_no_relevant_repo(
        self, mock_client_class: MagicMock, mock_logger: MagicMock
    ) -> None:
        """Test that when relevant_repo is absent, first configured repo is used and a warning is logged."""
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client
        mock_client.get_run.return_value = self._make_run_state(
            [Artifact(key="root_cause", data={"one_line_description": "Bug"}, reason="test")]
        )
        mock_client.launch_coding_agents.return_value = {"successes": [], "failures": []}
        self._make_repo_and_projectrepo(name="first-repo", external_id="1")
        self._make_repo_and_projectrepo(name="second-repo", external_id="2")

        trigger_coding_agent_handoff(
            group=self.group,
            run_id=123,
            referrer=AutofixReferrer.UNKNOWN,
            integration_id=456,
        )

        repos = mock_client.launch_coding_agents.call_args.kwargs["repos"]
        assert len(repos) == 1
        assert repos[0].name == "first-repo"
        mock_logger.warning.assert_called_once_with(
            "autofix.coding_agent_handoff.no_relevant_repo",
            extra={
                "organization_id": self.group.organization.id,
                "run_id": 123,
                "project_id": self.group.project_id,
            },
        )

    @patch("sentry.seer.autofix.autofix_agent.logger")
    @patch("sentry.seer.autofix.autofix_agent.SeerAgentClient")
    def test_trigger_coding_agent_handoff_falls_back_when_relevant_repo_doesnt_match(
        self, mock_client_class: MagicMock, mock_logger: MagicMock
    ) -> None:
        """Test that when relevant_repo doesn't match any configured repo, first repo is used."""
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client
        mock_client.get_run.return_value = self._make_run_state(
            [
                Artifact(
                    key="root_cause",
                    data={"one_line_description": "Bug", "relevant_repo": "owner/nonexistent-repo"},
                    reason="test",
                )
            ]
        )
        mock_client.launch_coding_agents.return_value = {"successes": [], "failures": []}
        self._make_repo_and_projectrepo(name="first-repo", external_id="1")
        self._make_repo_and_projectrepo(name="second-repo", external_id="2")

        trigger_coding_agent_handoff(
            group=self.group,
            run_id=123,
            referrer=AutofixReferrer.UNKNOWN,
            integration_id=456,
        )

        repos = mock_client.launch_coding_agents.call_args.kwargs["repos"]
        assert len(repos) == 1
        assert repos[0].name == "first-repo"
        mock_logger.warning.assert_called_once_with(
            "autofix.coding_agent_handoff.relevant_repo_not_found",
            extra={
                "organization_id": self.group.organization.id,
                "run_id": 123,
                "project_id": self.group.project_id,
                "relevant_repos": ["owner/nonexistent-repo"],
            },
        )

    def test_raises_permission_denied_when_coding_disabled(self) -> None:
        self.organization.update_option("sentry:enable_seer_coding", False)

        with pytest.raises(PermissionDenied, match="Code generation is disabled"):
            trigger_coding_agent_handoff(
                group=self.group,
                run_id=123,
                referrer=AutofixReferrer.UNKNOWN,
                integration_id=456,
            )

    @patch("sentry.seer.autofix.autofix_agent.SeerAgentClient")
    def test_trigger_coding_agent_handoff_keeps_branch_name_from_preferences_when_set(
        self, mock_client_class: MagicMock
    ) -> None:
        """Test that branch_name from preferences is used as-is when already set."""
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client
        mock_client.get_run.return_value = self._make_run_state()
        mock_client.launch_coding_agents.return_value = {"successes": [], "failures": []}
        self._make_repo_and_projectrepo(external_id="1", branch_name="release/v2")

        trigger_coding_agent_handoff(
            group=self.group,
            run_id=123,
            referrer=AutofixReferrer.UNKNOWN,
            integration_id=456,
        )

        repos = mock_client.launch_coding_agents.call_args.kwargs["repos"]
        assert repos[0].branch_name == "release/v2"

    @patch("sentry.seer.autofix.autofix_agent._resolve_default_branch", return_value="main")
    @patch("sentry.seer.autofix.autofix_agent.SeerAgentClient")
    def test_trigger_coding_agent_handoff_resolves_default_branch_when_empty(
        self, mock_client_class: MagicMock, mock_resolve: MagicMock
    ) -> None:
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client
        mock_client.get_run.return_value = self._make_run_state()
        mock_client.launch_coding_agents.return_value = {"successes": [], "failures": []}
        self._make_repo_and_projectrepo(external_id="1", branch_name="")

        trigger_coding_agent_handoff(
            group=self.group,
            run_id=123,
            referrer=AutofixReferrer.UNKNOWN,
            integration_id=456,
        )

        mock_resolve.assert_called_once()
        repos = mock_client.launch_coding_agents.call_args.kwargs["repos"]
        assert repos[0].branch_name == "main"


@override_settings(SENTRY_SELF_HOSTED=False)
class TestTriggerPushChanges(TestCase):
    """Tests for trigger_push_changes function."""

    def setUp(self) -> None:
        super().setUp()
        self.group = self.create_group(project=self.project)

    def _push(
        self,
        mock_post: MagicMock,
        features: dict[str, bool] | None = None,
        billing_feature: int | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Push with a minimal run state and return the payload sent to Seer."""
        mirror_autofix_run(self, self.group, 123)
        mock_post.return_value = MagicMock(status=200)
        state = SeerRunState(
            run_id=123,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
            repo_pr_states={},
            metadata={"group_id": self.group.id},
            billing_feature=billing_feature,
        )

        with self.feature(features or {}):
            trigger_push_changes(
                group=self.group,
                run_id=123,
                referrer=AutofixReferrer.UNKNOWN,
                state=state,
                **kwargs,
            )

        return mock_post.call_args[0][0]["payload"]

    def _fixes_line(self) -> str:
        issue_url = self.group.get_absolute_url(params={"seerDrawer": "true"})
        return (
            f"<!-- {SEER_FIXES_SENTRY_ISSUE_MARKER} -->\n"
            f"Fixes [{self.group.qualified_short_id}]({issue_url})\n"
            f"<!-- /{SEER_FIXES_SENTRY_ISSUE_MARKER} -->"
        )

    def _iteration_help(self) -> str:
        return (
            "\n<sub>`@sentry <feedback>`: Autofix iterates on these changes</sub>"
            "\n<sub>`@sentry stop iterating`: Autofix stops iterating on this run</sub>"
        )

    def test_raises_permission_denied_when_coding_disabled(self) -> None:
        self.organization.update_option("sentry:enable_seer_coding", False)

        with pytest.raises(PermissionDenied, match="Code generation is disabled"):
            trigger_push_changes(
                group=self.group,
                run_id=123,
                referrer=AutofixReferrer.UNKNOWN,
            )

    @with_feature("organizations:token-billed-seer-enabled")
    @patch(
        "sentry.seer_credit.backend.check_seer_credits",
        return_value=CheckSeerCreditsResponse(has_enough_credits=False),
    )
    @patch("sentry.seer.agent.client.make_agent_update_request")
    def test_raises_when_out_of_credits(
        self, mock_post: MagicMock, mock_check_seer_credits: MagicMock
    ) -> None:
        with pytest.raises(SeerOutOfCreditsException):
            self._push(mock_post)

        mock_post.assert_not_called()

    @patch(
        "sentry.seer_credit.backend.check_seer_credits",
        return_value=CheckSeerCreditsResponse(has_enough_credits=True),
    )
    @patch("sentry.seer.agent.client.make_agent_update_request")
    def test_checks_credits_under_the_run_billing_feature(
        self, mock_post: MagicMock, mock_check_seer_credits: MagicMock
    ) -> None:
        self._push(
            mock_post,
            features={"organizations:token-billed-seer-enabled": True},
            billing_feature=SEER_BILLING_FEATURE_AUTOFIX_AGENTIC_TRIAGE,
        )

        assert mock_check_seer_credits.call_args.args[0].feature_id == "autofix_agentic_triage"
        mock_post.assert_called_once()

    @patch("sentry.seer.agent.client.make_agent_update_request")
    def test_passes_pr_description_suffix_ready_state_and_author(
        self, mock_post: MagicMock
    ) -> None:
        author = SeerCommitAuthor(name="Mona", email="1+octocat@users.noreply.github.com")

        payload = self._push(mock_post, author=author)

        assert payload["pr_description_suffix"] == f"{self._fixes_line()}\n{self._iteration_help()}"
        assert payload["ready_for_review"] is True
        assert payload["author"] == author

    @patch("sentry.seer.agent.client.make_agent_update_request")
    def test_opens_as_draft_when_review_request_enabled(self, mock_post: MagicMock) -> None:
        payload = self._push(
            mock_post,
            features={
                "organizations:autofix-pr-iteration-review-request": True,
            },
        )

        assert payload["ready_for_review"] is False
        assert "author" not in payload

    @patch("sentry.seer.agent.client.make_agent_update_request")
    def test_pr_description_suffix_includes_linear_issue(self, mock_post: MagicMock) -> None:
        self.create_platform_external_issue(
            group=self.group,
            service_type="linear",
            display_name="PROJ#123",
            web_url="https://linear.app/proj/issue/PROJ-123",
        )

        payload = self._push(mock_post)

        assert payload["pr_description_suffix"] == (
            f"{self._fixes_line()}\nFixes [PROJ-123](https://linear.app/proj/issue/PROJ-123)"
            f"\n{self._iteration_help()}"
        )

    @patch("sentry.seer.agent.client.make_agent_update_request")
    def test_pr_description_suffix_linear_alphanumeric_prefix(self, mock_post: MagicMock) -> None:
        self.create_platform_external_issue(
            group=self.group,
            service_type="linear",
            display_name="PROJ2#456",
            web_url="https://linear.app/team/issue/PROJ2-456",
        )

        payload = self._push(mock_post)

        assert payload["pr_description_suffix"] == (
            f"{self._fixes_line()}\nFixes [PROJ2-456](https://linear.app/team/issue/PROJ2-456)"
            f"\n{self._iteration_help()}"
        )

    @patch("sentry.seer.agent.client.make_agent_update_request")
    def test_pr_description_suffix_skips_branch_commits_and_title_issues(
        self, mock_post: MagicMock
    ) -> None:
        jira = self.create_integration(
            organization=self.organization, external_id="jira:1", provider="jira"
        )
        self.create_integration_external_issue(group=self.group, integration=jira, key="APP-123")

        with patch(
            "sentry.seer.autofix.autofix_agent.integration_service.get_integrations"
        ) as mock_get_integrations:
            payload = self._push(mock_post)

        mock_get_integrations.assert_not_called()
        assert payload["pr_description_suffix"] == (
            f"{self._fixes_line()}\n{self._iteration_help()}"
        )

    @patch("sentry.seer.autofix.autofix_agent.is_free_cohort_org", return_value=True)
    @patch("sentry.seer.agent.client.make_agent_update_request")
    def test_pr_description_suffix_automated_free_cohort_run(
        self, mock_post: MagicMock, _mock_free_cohort: MagicMock
    ) -> None:
        self.create_seer_run(
            organization=self.organization,
            seer_run_state_id=123,
            referrer=AutofixReferrer.AGENTIC_TRIAGE.value,
        )

        payload = self._push(mock_post)

        settings_url = self.organization.absolute_url(
            f"/settings/{self.organization.slug}/projects/{self.group.project.slug}/seer/"
        )
        assert payload["pr_description_suffix"] == (
            f"{self._fixes_line()}\n{self._iteration_help()}\n"
            f"\n<sub>This PR was automatically generated by Sentry at no cost. "
            f"You can [adjust this setting]({settings_url}) at any time.</sub>"
        )

    @patch("sentry.seer.agent.client.make_agent_update_request")
    def test_pr_description_suffix_automated_paid_run(self, mock_post: MagicMock) -> None:
        self.create_seer_run(
            organization=self.organization,
            seer_run_state_id=123,
            referrer=AutofixReferrer.ISSUE_SUMMARY_POST_PROCESS_FIXABILITY.value,
        )

        payload = self._push(mock_post)

        settings_url = self.organization.absolute_url(
            f"/settings/{self.organization.slug}/projects/{self.group.project.slug}/seer/"
        )
        assert payload["pr_description_suffix"] == (
            f"{self._fixes_line()}\n{self._iteration_help()}\n"
            f"\n<sub>This PR was automatically generated by Sentry. "
            f"You can [adjust this setting]({settings_url}) at any time.</sub>"
        )

    @patch("sentry.seer.agent.client.make_agent_update_request")
    def test_pr_description_suffix_manual_run_has_no_automation_note(
        self, mock_post: MagicMock
    ) -> None:
        self.create_seer_run(
            organization=self.organization,
            seer_run_state_id=123,
            referrer=AutofixReferrer.WEB.value,
        )

        payload = self._push(mock_post)

        assert payload["pr_description_suffix"] == f"{self._fixes_line()}\n{self._iteration_help()}"


class TestBuildPrDescriptionSuffixAutomationNote(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.group = self.create_group(project=self.project)
        settings_url = self.organization.absolute_url(
            f"/settings/{self.organization.slug}/projects/{self.project.slug}/seer/"
        )
        self.paid_note = (
            f"<sub>This PR was automatically generated by Sentry. "
            f"You can [adjust this setting]({settings_url}) at any time.</sub>"
        )
        self.free_note = (
            f"<sub>This PR was automatically generated by Sentry at no cost. "
            f"You can [adjust this setting]({settings_url}) at any time.</sub>"
        )

    def _suffix(self, referrer: AutofixReferrer = AutofixReferrer.AGENTIC_TRIAGE) -> str:
        suffix = build_pr_description_suffix(self.group, referrer.value)
        assert suffix is not None
        return suffix

    def _set_cohort(self, cohort: AgenticTriageCohort) -> None:
        self.organization.update_option(AGENTIC_TRIAGE_COHORT_OPTION, cohort.value)

    @patch("sentry.seer.autofix.autofix_agent.is_free_cohort_org", return_value=True)
    def test_gating_off_free_cohort(self, _mock_free_cohort: MagicMock) -> None:
        assert self._suffix().endswith(self.free_note)

    @with_feature("organizations:token-billed-seer-enabled")
    def test_gating_off_ignores_cohort_option(self) -> None:
        self._set_cohort(AgenticTriageCohort.LEGACY)
        assert self._suffix().endswith(self.paid_note)

    @with_feature(
        {
            "organizations:seer-agentic-triage-cohort-gating": True,
            "organizations:token-billed-seer-enabled": True,
        }
    )
    def test_gating_on_each_cohort_is_free(self) -> None:
        for cohort in AgenticTriageCohort:
            self._set_cohort(cohort)
            assert self._suffix().endswith(self.free_note), cohort

    @with_feature(
        {
            "organizations:seer-agentic-triage-cohort-gating": True,
            "organizations:token-billed-seer-enabled": True,
        }
    )
    def test_gating_on_without_cohort(self) -> None:
        assert self._suffix().endswith(self.paid_note)

    @with_feature("organizations:seer-agentic-triage-cohort-gating")
    def test_gating_on_enterprise_legacy_post_process_pays(self) -> None:
        # Not token-billed, so the legacy cohort doesn't apply.
        self._set_cohort(AgenticTriageCohort.LEGACY)
        suffix = self._suffix(AutofixReferrer.ISSUE_SUMMARY_POST_PROCESS_FIXABILITY)
        assert suffix.endswith(self.paid_note)

    @with_feature(
        {
            "organizations:seer-agentic-triage-cohort-gating": True,
            "organizations:token-billed-seer-enabled": True,
        }
    )
    def test_gating_on_cohort_non_agentic_triage_pays(self) -> None:
        self._set_cohort(AgenticTriageCohort.LEGACY)
        for referrer in (
            AutofixReferrer.ISSUE_SUMMARY_POST_PROCESS_FIXABILITY,
            AutofixReferrer.ADMIN_AUTOMATED,
        ):
            assert self._suffix(referrer).endswith(self.paid_note), referrer

    @with_feature(
        {
            "organizations:seer-agentic-triage-cohort-gating": True,
            "organizations:token-billed-seer-enabled": True,
        }
    )
    def test_manual_run_has_no_automation_note(self) -> None:
        self._set_cohort(AgenticTriageCohort.FREE)
        assert "automatically generated" not in self._suffix(AutofixReferrer.WEB)


class TestAutofixFunnelAnalytics:
    @patch("sentry.seer.autofix.analytics.metrics.incr")
    @patch("sentry.seer.autofix.analytics.analytics.record")
    def test_records_solution_completion(
        self, mock_record: MagicMock, mock_metrics_incr: MagicMock
    ) -> None:
        event = AiAutofixSolutionCompletedEvent(
            organization_id=1,
            project_id=1,
            group_id=1,
            referrer="test",
        )

        record_autofix_event(event)

        mock_record.assert_called_once_with(event)
        mock_metrics_incr.assert_called_once_with("ai.autofix.solution.completed", sample_rate=1.0)


class TestSingleRunStartedEvents(TestCase):
    @patch("sentry.quotas.backend.check_seer_quota", return_value=True)
    @patch("sentry.seer.autofix.autofix_agent.SeerAutofixOperator.has_access", return_value=True)
    @patch("sentry.seer.autofix.autofix_agent.broadcast_webhooks_for_organization.delay")
    @patch("sentry.seer.autofix.autofix_agent.process_autofix_updates.apply_async")
    @patch("sentry.seer.autofix.autofix_agent.trigger_autofix_feature")
    def test_single_run_sends_root_cause_started(
        self,
        mock_feature: MagicMock,
        mock_process_autofix_updates: MagicMock,
        mock_broadcast: MagicMock,
        *_mocks: MagicMock,
    ) -> None:
        group = self.create_group(project=self.project)
        run = self.create_seer_run(organization=self.organization, seer_run_state_id=12345)
        self.create_seer_agent_run(
            run=run, source=SINGLE_RUN_FEATURE_ID, group=group, project=self.project
        )
        mock_feature.return_value = run

        trigger_autofix_agent(
            group=group,
            step=AutofixStep.ROOT_CAUSE,
            referrer=AutofixReferrer.UNKNOWN,
            single_run=True,
        )

        assert mock_feature.call_args.args[1].single_run is True
        assert mock_broadcast.call_args.kwargs["event_name"] == "root_cause_started"
        assert (
            mock_process_autofix_updates.call_args.kwargs["kwargs"]["event_type"]
            == SentryAppEventType.SEER_ROOT_CAUSE_STARTED
        )
        assert Activity.objects.filter(
            group=group, type=ActivityType.SEER_RCA_STARTED.value
        ).exists()
