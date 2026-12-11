from typing import Any, Literal, TypedDict
from unittest.mock import MagicMock, patch

from sentry_protos.billing.v1.services.seer_feature_billing.v1.endpoint_check_seer_credits_pb2 import (
    CheckSeerCreditsResponse,
)

from sentry.analytics.events.pr_iteration_events import (
    AiAutofixPrIterationFeedbackBatchCompletedEvent,
)
from sentry.models.activity import Activity
from sentry.models.repository import Repository
from sentry.seer.agent.client_models import (
    AgentFilePatch,
    Artifact,
    FilePatch,
    MemoryBlock,
    Message,
    PushLogEntry,
    RepoPRState,
    SeerRunState,
)
from sentry.seer.autofix.autofix_agent import _group_and_referrer_from_run, get_current_step
from sentry.seer.autofix.commit_author import SeerCommitAuthor
from sentry.seer.autofix.constants import AutofixReferrer
from sentry.seer.autofix.exceptions import SeerOutOfCreditsException
from sentry.seer.autofix.feature.models import FEATURE_ID, LEGACY_FEATURE_ID, SINGLE_RUN_FEATURE_ID
from sentry.seer.autofix.on_completion_hook import (
    PIPELINE_ORDER,
    PR_CREATION_FAILED_REASON,
    SINGLE_RUN_ANNOUNCED_STAGES_KEY,
    SINGLE_RUN_HANDED_OFF_KEY,
    STOPPING_POINT_TO_STEP,
    AutofixOnCompletionHook,
    _stopping_point_from_run,
)
from sentry.seer.autofix.pr_iteration.completion import (
    BRANCH_MOVED_RETRY_PROMPT,
    MAX_BRANCH_MOVED_RETRIES,
    Retrying,
    continue_pr_iteration,
    iteration_completed_webhook_fields,
    iteration_log_context,
    pr_iteration_push_outcome,
    redo_stranded_action,
)
from sentry.seer.autofix.pr_iteration.completion_reactions import react_to_completed_iteration
from sentry.seer.autofix.pr_iteration.constants import REVIEW_REQUEST_FLAG
from sentry.seer.autofix.pr_iteration.details_store import get_iteration
from sentry.seer.autofix.pr_iteration.emit import (
    PrIterationOutcome,
    bootstrap_iteration,
    record_pr_iteration_counts,
    trigger_pr_iteration_details,
)
from sentry.seer.autofix.pr_iteration.feedback import Feedback, serialize_feedback
from sentry.seer.autofix.pr_iteration.feedback_sources.base import ConsumeTriggerSource
from sentry.seer.autofix.pr_iteration.feedback_sources.github_comment import (
    GithubIssueComment,
    GithubPrCommentFeedbackSource,
    GithubPrReviewBodyFeedbackSource,
    GithubPrReviewCommentFeedbackSource,
    GithubPullRequestReviewComment,
    PrCommentSource,
    feedback_id,
)
from sentry.seer.autofix.pr_iteration.feedback_sources.user_ui import UserUIFeedbackSource
from sentry.seer.autofix.pr_iteration.out_of_credits import (
    OutOfCreditsMarker,
    StrandedAction,
    get_out_of_credits,
    mark_out_of_credits,
)
from sentry.seer.autofix.pr_iteration.pause import (
    PauseReason,
    get_pause_reason,
    is_pr_iteration_paused,
)
from sentry.seer.autofix.single_run import (
    CODING_AGENT_HANDOFF_KEY,
    SINGLE_RUN_ENABLE_CODING_KEY,
    is_single_run,
    single_run_root_cause_payload,
)
from sentry.seer.autofix.steps import AutofixStep
from sentry.seer.autofix.utils import AutofixStoppingPoint
from sentry.seer.credits import OUT_OF_CREDITS
from sentry.seer.milestones import reconcile_milestones
from sentry.seer.models import AutofixHandoffPoint, SeerAutomationHandoffConfiguration
from sentry.seer.models.run import (
    SeerRun,
    SeerRunFeedbackReaction,
    SeerRunMilestone,
    SeerRunMilestoneType,
)
from sentry.seer.models.seer_api_models import SeerApiError
from sentry.sentry_apps.event_types import SentryAppEventType
from sentry.sentry_apps.utils.webhooks import SeerActionType
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.analytics import assert_last_analytics_event
from sentry.testutils.helpers.datetime import before_now
from sentry.types.activity import ActivityType
from sentry.utils import json
from sentry.viewer_context import Actor, ActorType, ViewerContext, viewer_context_scope


def run_state(
    run_id: int = 123,
    blocks: list[MemoryBlock] | None = None,
    metadata: dict[str, Any] | None = None,
    status: Literal["processing", "completed", "error", "awaiting_user_input"] = "completed",
    failure_reason: str | None = None,
) -> SeerRunState:
    return SeerRunState(
        run_id=run_id,
        blocks=blocks if blocks is not None else [],
        status=status,
        failure_reason=failure_reason,
        updated_at="2026-02-10T00:00:00Z",
        metadata=metadata,
    )


def single_run_memory_block(
    root_cause: dict[str, Any] | None = None,
    block_id: str = "single-run",
    with_code: bool = False,
    stop: dict[str, Any] | None = None,
) -> MemoryBlock:
    return MemoryBlock(
        id=block_id,
        message=Message(
            role="assistant",
            content="done",
            metadata={"step": "single_run", "referrer": AutofixReferrer.AGENTIC_TRIAGE.value},
        ),
        timestamp="2026-02-10T00:00:00Z",
        artifacts=(
            [Artifact(key="single_run_root_cause", data=root_cause, reason="explorer")]
            if root_cause is not None
            else []
        )
        + ([Artifact(key="stop", data=stop, reason="explorer")] if stop else []),
        merged_file_patches=(
            [
                AgentFilePatch(
                    repo_name="test-repo",
                    patch=FilePatch(path="test.py", type="M", added=5, removed=2),
                )
            ]
            if with_code
            else []
        ),
    )


def root_cause_memory_block(referrer: str | None = None) -> MemoryBlock:
    metadata: dict[str, str] = {"step": "root_cause"}
    if referrer is not None:
        metadata["referrer"] = referrer
    return MemoryBlock(
        id="block-root-cause",
        message=Message(
            role="assistant",
            content="message root cause",
            metadata=metadata,
        ),
        timestamp="2026-02-10T00:00:00Z",
        artifacts=[
            Artifact(
                key="root_cause",
                data={
                    "headline": "Auth module dereferences a null user",
                    "one_line_description": "Null pointer in auth module",
                    "five_whys": ["Why 1"],
                },
                reason="explorer",
            )
        ],
    )


def solution_memory_block(referrer: str | None = None) -> MemoryBlock:
    metadata: dict[str, str] = {"step": "solution"}
    if referrer is not None:
        metadata["referrer"] = referrer
    return MemoryBlock(
        id="block-solution",
        message=Message(
            role="assistant",
            content="message solution",
            metadata=metadata,
        ),
        timestamp="2026-02-10T00:00:00Z",
        artifacts=[
            Artifact(
                key="solution",
                data={},  # TODO
                reason="explorer",
            )
        ],
    )


def code_changes_memory_block(referrer: str | None = None) -> MemoryBlock:
    metadata: dict[str, str] = {"step": "code_changes"}
    if referrer is not None:
        metadata["referrer"] = referrer
    return MemoryBlock(
        id="block-code-changes",
        message=Message(
            role="assistant",
            content="message code changes",
            metadata=metadata,
        ),
        timestamp="2026-02-10T00:00:00Z",
        merged_file_patches=[
            AgentFilePatch(
                repo_name="test-repo",
                patch=FilePatch(path="test.py", type="M", added=5, removed=2),
            )
        ],
    )


def pr_iteration_memory_block(
    referrer: str | None = None,
    iteration_index: int = 1,
    commit_sha: str | None = None,
    iteration_id: int | None = None,
) -> MemoryBlock:
    metadata: dict[str, str] = {
        "step": "pr_iteration",
        "iteration_index": str(iteration_index),
    }
    if referrer is not None:
        metadata["referrer"] = referrer
    if iteration_id is not None:
        metadata["iteration_id"] = str(iteration_id)
    return MemoryBlock(
        id="block-pr-iteration",
        message=Message(
            role="assistant",
            content="message pr iteration",
            metadata=metadata,
        ),
        timestamp="2026-02-10T00:00:00Z",
        merged_file_patches=[
            AgentFilePatch(
                repo_name="test-repo",
                diff="diff --git a/test.py b/test.py",
                patch=FilePatch(path="test.py", type="M", added=2, removed=1),
            )
        ],
        pr_commit_shas={"test-repo": commit_sha} if commit_sha is not None else None,
    )


class TestAutofixOnCompletionHookHelpers(TestCase):
    """Tests for helper methods in AutofixOnCompletionHook."""

    def test_get_current_step_root_cause(self) -> None:
        """Returns ROOT_CAUSE when root_cause artifact exists."""
        state = run_state(blocks=[root_cause_memory_block()])
        step, referrer = get_current_step(state)
        assert step == AutofixStep.ROOT_CAUSE
        assert referrer is None

    def test_get_current_step_solution(self) -> None:
        """Returns SOLUTION when solution artifact exists."""
        state = run_state(blocks=[root_cause_memory_block(), solution_memory_block()])
        step, referrer = get_current_step(state)
        assert step == AutofixStep.SOLUTION
        assert referrer is None

    def test_get_current_step_code_changes(self) -> None:
        """Returns CODE_CHANGES when code changes exist."""
        state = run_state(
            blocks=[
                root_cause_memory_block(),
                solution_memory_block(),
                code_changes_memory_block(),
            ]
        )
        step, referrer = get_current_step(state)
        assert step == AutofixStep.CODE_CHANGES
        assert referrer is None

    def test_get_current_step_none(self) -> None:
        """Returns None when no artifacts or code changes exist."""
        state = run_state()
        step, referrer = get_current_step(state)
        assert step is None
        assert referrer is None

    def test_get_current_step_extracts_referrer(self) -> None:
        """Returns the referrer from message metadata."""
        state = run_state(
            blocks=[root_cause_memory_block(referrer=AutofixReferrer.ON_COMPLETION_HOOK.value)]
        )
        step, referrer = get_current_step(state)
        assert step == AutofixStep.ROOT_CAUSE
        assert referrer == AutofixReferrer.ON_COMPLETION_HOOK

    def test_get_current_step_extracts_referrer_from_latest_block(self) -> None:
        """Returns the referrer from the most recent block with step metadata."""
        state = run_state(
            blocks=[
                root_cause_memory_block(referrer=AutofixReferrer.GROUP_AUTOFIX_ENDPOINT.value),
                solution_memory_block(referrer=AutofixReferrer.ON_COMPLETION_HOOK.value),
            ]
        )
        step, referrer = get_current_step(state)
        assert step == AutofixStep.SOLUTION
        assert referrer == AutofixReferrer.ON_COMPLETION_HOOK

    def test_get_current_step_invalid_referrer_returns_none(self) -> None:
        """Returns None referrer when referrer value is not a valid AutofixReferrer."""
        state = run_state(blocks=[root_cause_memory_block(referrer="not_a_valid_referrer")])
        step, referrer = get_current_step(state)
        assert step == AutofixStep.ROOT_CAUSE
        assert referrer is None

    def test_get_next_step_root_cause_to_solution(self) -> None:
        """Returns SOLUTION after ROOT_CAUSE."""
        result = AutofixOnCompletionHook._get_next_step(AutofixStep.ROOT_CAUSE)
        assert result == AutofixStep.SOLUTION

    def test_get_next_step_solution_to_code_changes(self) -> None:
        """Returns CODE_CHANGES after SOLUTION."""
        result = AutofixOnCompletionHook._get_next_step(AutofixStep.SOLUTION)
        assert result == AutofixStep.CODE_CHANGES

    def test_get_next_step_code_changes_is_last(self) -> None:
        """Returns None after CODE_CHANGES (last step)."""
        result = AutofixOnCompletionHook._get_next_step(AutofixStep.CODE_CHANGES)
        assert result is None

    def test_get_next_step_pr_iteration_is_terminal(self) -> None:
        result = AutofixOnCompletionHook._get_next_step(AutofixStep.PR_ITERATION)
        assert result is None


class TestStoppingPointFromRun(TestCase):
    """The stopping point falls back to the Sentry-side run mirror for runs Seer
    started without pipeline metadata (the autofix_rca feature)."""

    def setUp(self) -> None:
        super().setUp()
        self.group = self.create_group(project=self.project)

    def _create_run(
        self,
        seer_run_state_id: int,
        extras: dict[str, Any] | None = None,
        source: str = "autofix_rca",
    ) -> SeerRun:
        run = self.create_seer_run(
            organization=self.organization,
            type="feature_run",
            seer_run_state_id=seer_run_state_id,
        )
        self.create_seer_agent_run(run=run, source=source, group=self.group, extras=extras or {})
        return run

    def test_returns_none_when_no_run_exists(self) -> None:
        assert _stopping_point_from_run(self.organization, 999) is None

    def test_returns_none_when_run_has_no_stopping_point(self) -> None:
        self._create_run(123)
        assert _stopping_point_from_run(self.organization, 123) is None

    def test_returns_recorded_stopping_point(self) -> None:
        self._create_run(123, extras={"stopping_point": AutofixStoppingPoint.CODE_CHANGES.value})
        assert (
            _stopping_point_from_run(self.organization, 123)
            == AutofixStoppingPoint.CODE_CHANGES.value
        )

    def test_matches_runs_created_with_the_autofix_source(self) -> None:
        self._create_run(
            123,
            extras={"stopping_point": AutofixStoppingPoint.CODE_CHANGES.value},
            source="autofix",
        )
        assert (
            _stopping_point_from_run(self.organization, 123)
            == AutofixStoppingPoint.CODE_CHANGES.value
        )

    def test_is_scoped_to_the_organization(self) -> None:
        self._create_run(123, extras={"stopping_point": AutofixStoppingPoint.CODE_CHANGES.value})
        assert _stopping_point_from_run(self.create_organization(), 123) is None

    def test_stopping_point_ignores_other_feature_runs(self) -> None:
        self._create_run(
            123,
            extras={"stopping_point": AutofixStoppingPoint.CODE_CHANGES.value},
            source="night_shift",
        )
        assert _stopping_point_from_run(self.organization, 123) is None

    def test_group_and_referrer_returns_autofix_rca_context(self) -> None:
        self._create_run(123, extras={"referrer": AutofixReferrer.WEB.value})
        assert _group_and_referrer_from_run(self.organization, 123) == (
            self.group.id,
            AutofixReferrer.WEB,
        )

    def test_group_and_referrer_matches_the_autofix_source(self) -> None:
        self._create_run(123, extras={"referrer": AutofixReferrer.WEB.value}, source="autofix")
        assert _group_and_referrer_from_run(self.organization, 123) == (
            self.group.id,
            AutofixReferrer.WEB,
        )

    def test_group_and_referrer_ignores_other_feature_runs(self) -> None:
        self._create_run(
            123,
            extras={"referrer": AutofixReferrer.AGENTIC_TRIAGE.value},
            source="night_shift",
        )
        assert _group_and_referrer_from_run(self.organization, 123) == (None, None)

    @patch("sentry.seer.autofix.on_completion_hook.fetch_run_status")
    @patch("sentry.seer.autofix.on_completion_hook.trigger_autofix_agent")
    def test_referrer_falls_back_to_the_mirror_when_state_carries_a_group_id(
        self, mock_trigger: MagicMock, mock_fetch_run_status: MagicMock
    ) -> None:
        self._create_run(
            123,
            extras={
                "referrer": AutofixReferrer.AGENTIC_TRIAGE.value,
                "stopping_point": AutofixStoppingPoint.CODE_CHANGES.value,
            },
        )
        mock_fetch_run_status.return_value = run_state(
            blocks=[root_cause_memory_block()],
            metadata={"group_id": self.group.id},
        )

        AutofixOnCompletionHook.execute(self.organization, 123)

        assert mock_trigger.call_args.kwargs["referrer"] == AutofixReferrer.AGENTIC_TRIAGE

    @patch("sentry.seer.autofix.on_completion_hook.trigger_autofix_agent")
    def test_state_metadata_takes_precedence_over_the_run_mirror(
        self, mock_trigger: MagicMock
    ) -> None:
        """A legacy run carries its own stopping point; the mirror must not override
        it. Here state says stop at root cause while the mirror says continue."""
        self._create_run(123, extras={"stopping_point": AutofixStoppingPoint.CODE_CHANGES.value})
        state = run_state(
            blocks=[root_cause_memory_block()],
            metadata={
                "group_id": self.group.id,
                "stopping_point": AutofixStoppingPoint.ROOT_CAUSE.value,
            },
        )

        AutofixOnCompletionHook._maybe_continue_pipeline(self.organization, 123, state, self.group)

        mock_trigger.assert_not_called()


class TestAutofixOnCompletionHookPipeline(TestCase):
    """Tests for pipeline continuation logic."""

    def setUp(self) -> None:
        super().setUp()
        self.organization = self.create_organization()
        self.project = self.create_project(organization=self.organization)
        self.group = self.create_group(project=self.project)

    @patch("sentry.seer.autofix.on_completion_hook.trigger_autofix_agent")
    def test_maybe_continue_pipeline_no_metadata(self, mock_trigger: MagicMock) -> None:
        """Does not continue when metadata is missing."""
        state = run_state(blocks=[root_cause_memory_block()])
        AutofixOnCompletionHook._maybe_continue_pipeline(self.organization, 123, state, self.group)
        mock_trigger.assert_not_called()

    @patch("sentry.seer.autofix.on_completion_hook.trigger_autofix_agent")
    def test_maybe_continue_pipeline_no_stopping_point_in_metadata(
        self, mock_trigger: MagicMock
    ) -> None:
        """Does not continue when stopping_point is missing from metadata."""
        state = run_state(blocks=[root_cause_memory_block()], metadata={"group_id": self.group.id})
        AutofixOnCompletionHook._maybe_continue_pipeline(self.organization, 123, state, self.group)
        mock_trigger.assert_not_called()

    @patch("sentry.seer.autofix.on_completion_hook.trigger_autofix_agent")
    def test_maybe_continue_pipeline_at_stopping_point(self, mock_trigger: MagicMock) -> None:
        """Does not continue when current step matches stopping point."""
        state = run_state(
            blocks=[root_cause_memory_block()],
            metadata={
                "group_id": self.group.id,
                "stopping_point": AutofixStoppingPoint.ROOT_CAUSE.value,
            },
        )
        AutofixOnCompletionHook._maybe_continue_pipeline(self.organization, 123, state, self.group)
        mock_trigger.assert_not_called()

    @patch("sentry.seer.autofix.on_completion_hook.trigger_autofix_agent")
    def test_maybe_continue_pipeline_past_stopping_point(self, mock_trigger: MagicMock) -> None:
        """Does not continue when a user ran a step past the stopping point."""
        state = run_state(
            blocks=[root_cause_memory_block(), solution_memory_block()],
            metadata={
                "group_id": self.group.id,
                "stopping_point": AutofixStoppingPoint.ROOT_CAUSE.value,
            },
        )
        AutofixOnCompletionHook._maybe_continue_pipeline(self.organization, 123, state, self.group)
        mock_trigger.assert_not_called()

    @patch("sentry.seer.autofix.on_completion_hook.trigger_autofix_agent")
    def test_maybe_continue_pipeline_continues_from_a_later_step(
        self, mock_trigger: MagicMock
    ) -> None:
        """Continues from a step after the first one when the stopping point is still ahead."""
        state = run_state(
            blocks=[root_cause_memory_block(), solution_memory_block()],
            metadata={
                "group_id": self.group.id,
                "stopping_point": AutofixStoppingPoint.CODE_CHANGES.value,
            },
        )
        AutofixOnCompletionHook._maybe_continue_pipeline(self.organization, 123, state, self.group)
        mock_trigger.assert_called_once()
        assert mock_trigger.call_args.kwargs["step"] == AutofixStep.CODE_CHANGES

    @patch("sentry.seer.autofix.on_completion_hook.trigger_push_changes")
    @patch("sentry.seer.autofix.on_completion_hook.trigger_autofix_agent")
    def test_maybe_continue_pipeline_ignores_a_step_outside_the_pipeline(
        self, mock_trigger: MagicMock, mock_push_changes: MagicMock
    ) -> None:
        """Does nothing after a step that has no place in the pipeline order."""
        state = run_state(
            blocks=[root_cause_memory_block(), pr_iteration_memory_block()],
            metadata={
                "group_id": self.group.id,
                "stopping_point": AutofixStoppingPoint.ROOT_CAUSE.value,
            },
        )
        AutofixOnCompletionHook._maybe_continue_pipeline(self.organization, 123, state, self.group)
        mock_trigger.assert_not_called()
        mock_push_changes.assert_not_called()

    @patch("sentry.seer.autofix.on_completion_hook.trigger_autofix_agent")
    def test_maybe_continue_pipeline_continues_to_next_step(self, mock_trigger: MagicMock) -> None:
        """Continues to next step when not at stopping point."""
        # No handoff configured - should continue with normal pipeline.
        state = run_state(
            blocks=[root_cause_memory_block()],
            metadata={
                "group_id": self.group.id,
                "stopping_point": AutofixStoppingPoint.CODE_CHANGES.value,
            },
        )
        AutofixOnCompletionHook._maybe_continue_pipeline(self.organization, 123, state, self.group)
        mock_trigger.assert_called_once()
        call_kwargs = mock_trigger.call_args.kwargs
        assert call_kwargs["group"].id == self.group.id
        assert call_kwargs["step"] == AutofixStep.SOLUTION
        assert call_kwargs["run_id"] == 123

    @patch("sentry.seer.autofix.on_completion_hook.trigger_push_changes")
    def test_maybe_continue_pipeline_pushes_changes_for_open_pr(
        self, mock_push_changes: MagicMock
    ) -> None:
        """Pushes changes when stopping_point is open_pr and code_changes completed."""
        state = run_state(
            blocks=[
                root_cause_memory_block(),
                solution_memory_block(),
                code_changes_memory_block(),
            ],
            metadata={
                "group_id": self.group.id,
                "stopping_point": AutofixStoppingPoint.OPEN_PR.value,
            },
        )
        AutofixOnCompletionHook._maybe_continue_pipeline(self.organization, 123, state, self.group)
        mock_push_changes.assert_called_once_with(
            self.group,
            123,
            referrer=AutofixReferrer.ON_COMPLETION_HOOK,
            state=state,
            verify_content=True,
        )

    @patch("sentry.seer.autofix.on_completion_hook.broadcast_webhooks_for_organization.delay")
    @patch("sentry.seer.autofix.on_completion_hook.process_autofix_updates.apply_async")
    @patch(
        "sentry.seer.autofix.on_completion_hook.SeerAutofixOperator.has_access", return_value=True
    )
    @patch(
        "sentry.seer.autofix.on_completion_hook.trigger_autofix_agent",
        side_effect=SeerOutOfCreditsException("daily_cap_exceeded"),
    )
    def test_maybe_continue_pipeline_announces_a_next_step_refused_for_credits(
        self,
        mock_trigger: MagicMock,
        mock_has_access: MagicMock,
        mock_process: MagicMock,
        mock_broadcast: MagicMock,
    ) -> None:
        """Entrypoints and Sentry Apps hear that the run stopped, with the refusal's reason."""
        seer_run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        state = run_state(
            blocks=[root_cause_memory_block()],
            metadata={
                "group_id": self.group.id,
                "stopping_point": AutofixStoppingPoint.CODE_CHANGES.value,
            },
        )

        AutofixOnCompletionHook._maybe_continue_pipeline(self.organization, 123, state, self.group)

        mock_trigger.assert_called_once()
        payload = {
            "run_id": 123,
            "sentry_run_id": str(seer_run.uuid),
            "group_id": self.group.id,
            "failure_reason": "out_of_credits",
        }
        mock_process.assert_called_once_with(
            kwargs={
                "event_type": SentryAppEventType.SEER_ERRORED,
                "event_payload": {**payload, "denial_reason": "daily_cap_exceeded"},
                "organization_id": self.organization.id,
            }
        )
        mock_broadcast.assert_called_once_with(
            resource_name="seer",
            event_name="errored",
            organization_id=self.organization.id,
            payload=payload,
        )

    @patch("sentry.seer.autofix.on_completion_hook.broadcast_webhooks_for_organization.delay")
    @patch("sentry.seer.autofix.on_completion_hook.process_autofix_updates.apply_async")
    @patch(
        "sentry.seer.autofix.on_completion_hook.SeerAutofixOperator.has_access", return_value=True
    )
    @patch(
        "sentry.seer.autofix.on_completion_hook.trigger_push_changes",
        side_effect=SeerOutOfCreditsException(),
    )
    def test_maybe_continue_pipeline_announces_a_pr_refused_for_credits(
        self,
        mock_push_changes: MagicMock,
        mock_has_access: MagicMock,
        mock_process: MagicMock,
        mock_broadcast: MagicMock,
    ) -> None:
        """An automatic PR refused for credits is announced like a PR Seer couldn't open
        for credits. A refusal without a known reason sends none, even when Seer recorded a
        reason on the run earlier."""
        seer_run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        state = run_state(
            blocks=[
                root_cause_memory_block(),
                solution_memory_block(),
                code_changes_memory_block(),
            ],
            metadata={
                "group_id": self.group.id,
                "stopping_point": AutofixStoppingPoint.OPEN_PR.value,
            },
        )
        state.credit_denial_reason = "daily_cap_exceeded"

        AutofixOnCompletionHook._maybe_continue_pipeline(self.organization, 123, state, self.group)

        mock_push_changes.assert_called_once()
        payload = {
            "run_id": 123,
            "sentry_run_id": str(seer_run.uuid),
            "group_id": self.group.id,
            "failure_reason": "out_of_credits",
        }
        mock_process.assert_called_once_with(
            kwargs={
                "event_type": SentryAppEventType.SEER_ERRORED,
                "event_payload": {**payload, "denial_reason": None},
                "organization_id": self.organization.id,
            }
        )
        mock_broadcast.assert_called_once_with(
            resource_name="seer",
            event_name="errored",
            organization_id=self.organization.id,
            payload=payload,
        )

    @patch("sentry.seer.agent.client.has_seer_access_with_detail", return_value=(True, None))
    @patch("sentry.seer.agent.client.make_agent_update_request")
    def test_pipeline_and_iteration_send_distinct_push_sources(
        self, mock_post: MagicMock, _mock_access: MagicMock
    ) -> None:
        run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        self.create_seer_agent_run(
            run=run, group=self.group, project=self.project, source="autofix"
        )
        mock_post.return_value = MagicMock(status=200)
        state = run_state(
            blocks=[
                root_cause_memory_block(),
                solution_memory_block(),
                code_changes_memory_block(),
            ],
            metadata={
                "group_id": self.group.id,
                "stopping_point": AutofixStoppingPoint.OPEN_PR.value,
            },
        )

        AutofixOnCompletionHook._maybe_continue_pipeline(self.organization, 123, state, self.group)

        mock_post.assert_called_once()
        assert mock_post.call_args[0][0]["payload"]["source"] == "autofix"
        mock_post.reset_mock()
        state.blocks.append(pr_iteration_memory_block())
        state.repo_pr_states = {"test-repo": RepoPRState(repo_name="test-repo")}

        continue_pr_iteration(
            self.organization, self.group, 123, state, AutofixReferrer.ON_COMPLETION_HOOK
        )

        mock_post.assert_called_once()
        assert mock_post.call_args[0][0]["payload"]["source"] == "pr_iteration"

    @patch("sentry.seer.autofix.pr_iteration.completion.consume_queued_feedback")
    @patch("sentry.seer.autofix.pr_iteration.completion.trigger_push_changes")
    def test_pr_iteration_does_not_consume_feedback_when_just_pushed(
        self, mock_push_changes: MagicMock, mock_consume: MagicMock
    ) -> None:
        """A push that just landed waits for the next hook pass to consume feedback."""
        state = run_state(
            blocks=[pr_iteration_memory_block()],
            metadata={
                "group_id": self.group.id,
                "stopping_point": AutofixStoppingPoint.OPEN_PR.value,
            },
        )
        state.repo_pr_states = {"test-repo": RepoPRState(repo_name="test-repo")}
        continue_pr_iteration(
            self.organization, self.group, 123, state, AutofixReferrer.ON_COMPLETION_HOOK
        )
        mock_push_changes.assert_called_once()
        mock_consume.assert_not_called()

    @patch("sentry.seer.autofix.pr_iteration.completion.consume_queued_feedback")
    @patch("sentry.seer.autofix.pr_iteration.completion.trigger_push_changes")
    def test_pr_iteration_push_forwards_stored_commit_author(
        self, mock_push_changes: MagicMock, mock_consume: MagicMock
    ) -> None:
        """An iteration's push is attributed to the author stored on its opening block."""
        block = pr_iteration_memory_block()
        state = run_state(blocks=[block], metadata={"group_id": self.group.id})
        state.repo_pr_states = {"test-repo": RepoPRState(repo_name="test-repo")}
        author = SeerCommitAuthor(name="Mona", email="1+octocat@users.noreply.github.com")

        continue_pr_iteration(
            self.organization, self.group, 123, state, AutofixReferrer.ON_COMPLETION_HOOK
        )
        assert mock_push_changes.call_args.kwargs["author"] is None

        assert block.message.metadata is not None
        block.message.metadata["commit_author"] = json.dumps(author)

        continue_pr_iteration(
            self.organization, self.group, 123, state, AutofixReferrer.ON_COMPLETION_HOOK
        )
        assert mock_push_changes.call_args.kwargs["author"] == author

    @patch("sentry.seer.autofix.pr_iteration.completion.consume_queued_feedback")
    @patch("sentry.seer.autofix.pr_iteration.completion.trigger_push_changes")
    def test_pr_iteration_consumes_feedback_on_the_hand_back_pass(
        self, mock_push_changes: MagicMock, mock_consume: MagicMock
    ) -> None:
        """Seeing a prior push's changes already synced is what consumes feedback."""
        state = run_state(
            blocks=[pr_iteration_memory_block(commit_sha="synced-sha")],
            metadata={
                "group_id": self.group.id,
                "stopping_point": AutofixStoppingPoint.OPEN_PR.value,
            },
        )
        state.repo_pr_states = {
            "test-repo": RepoPRState(repo_name="test-repo", commit_sha="synced-sha")
        }
        continue_pr_iteration(
            self.organization, self.group, 123, state, AutofixReferrer.ON_COMPLETION_HOOK
        )
        mock_push_changes.assert_not_called()
        mock_consume.assert_called_once()

    @patch("sentry.seer.autofix.pr_iteration.completion.consume_queued_feedback")
    @patch("sentry.seer.autofix.pr_iteration.completion.trigger_push_changes")
    def test_pr_iteration_consumes_feedback_when_no_code_changes(
        self, mock_push_changes: MagicMock, mock_consume: MagicMock
    ) -> None:
        """There was never anything to push, so nothing landing is expected."""
        state = run_state(
            blocks=[
                MemoryBlock(
                    id="block-pr-iteration",
                    message=Message(
                        role="assistant", content="nothing to do", metadata={"step": "pr_iteration"}
                    ),
                    timestamp="2026-02-10T00:00:00Z",
                )
            ],
            metadata={
                "group_id": self.group.id,
                "stopping_point": AutofixStoppingPoint.OPEN_PR.value,
            },
        )
        state.repo_pr_states = {
            "test-repo": RepoPRState(repo_name="test-repo", commit_sha="synced-sha")
        }
        continue_pr_iteration(
            self.organization, self.group, 123, state, AutofixReferrer.ON_COMPLETION_HOOK
        )
        mock_push_changes.assert_not_called()
        mock_consume.assert_called_once()

    @patch("sentry.seer.autofix.on_completion_hook.trigger_push_changes")
    def test_push_changes_skips_when_all_unsynced_repos_errored(
        self, mock_push_changes: MagicMock
    ) -> None:
        """Does not re-push when every un-synced repo is already in pr_creation_status='error'."""
        state = run_state(
            blocks=[
                root_cause_memory_block(),
                solution_memory_block(),
                code_changes_memory_block(),
            ],
            metadata={
                "group_id": self.group.id,
                "stopping_point": AutofixStoppingPoint.OPEN_PR.value,
            },
        )
        state.repo_pr_states = {
            "test-repo": RepoPRState(
                repo_name="test-repo",
                pr_creation_status="error",
                pr_creation_error="No write access to repository test-repo",
            )
        }
        pushed = AutofixOnCompletionHook._push_changes(self.group, 123, state)
        assert pushed is False
        mock_push_changes.assert_not_called()

    @patch("sentry.seer.autofix.on_completion_hook.trigger_push_changes")
    def test_push_changes_pushes_when_any_unsynced_repo_not_errored(
        self, mock_push_changes: MagicMock
    ) -> None:
        """Still pushes when a repo with diffs has no PR state yet (e.g. newly added)."""
        state = run_state(
            blocks=[
                root_cause_memory_block(),
                solution_memory_block(),
                code_changes_memory_block(),
                MemoryBlock(
                    id="block-code-changes-2",
                    message=Message(
                        role="assistant",
                        content="more code changes",
                        metadata={"step": "code_changes"},
                    ),
                    timestamp="2026-02-10T00:00:00Z",
                    merged_file_patches=[
                        AgentFilePatch(
                            repo_name="other-repo",
                            patch=FilePatch(path="x.py", type="M", added=1, removed=0),
                        )
                    ],
                ),
            ],
            metadata={
                "group_id": self.group.id,
                "stopping_point": AutofixStoppingPoint.OPEN_PR.value,
            },
        )
        state.repo_pr_states = {
            "test-repo": RepoPRState(
                repo_name="test-repo",
                pr_creation_status="error",
                pr_creation_error="No write access to repository test-repo",
            )
        }
        pushed = AutofixOnCompletionHook._push_changes(self.group, 123, state)
        assert pushed is True
        mock_push_changes.assert_called_once()

    @patch("sentry.seer.autofix.on_completion_hook.trigger_push_changes")
    def test_push_changes_ignores_repo_whose_edits_cancelled_out(
        self, mock_push_changes: MagicMock
    ) -> None:
        """The PR's repo is synced. The other repo only had scratch files, created and deleted
        again, so Seer never pushes it and it never gets a PR. Waiting for one re-pushed the
        synced PR forever, re-announcing it each time."""
        block = code_changes_memory_block()
        block.merged_file_patches = [
            *(block.merged_file_patches or []),
            AgentFilePatch(
                repo_name="scratch-repo",
                patch=FilePatch(
                    path="scratch.py",
                    type="M",
                    added=0,
                    removed=0,
                    source_file="scratch.py",
                    target_file="scratch.py",
                ),
            ),
        ]
        block.pr_commit_shas = {"test-repo": "synced-sha"}
        state = run_state(
            blocks=[root_cause_memory_block(), solution_memory_block(), block],
            metadata={
                "group_id": self.group.id,
                "stopping_point": AutofixStoppingPoint.OPEN_PR.value,
            },
        )
        state.repo_pr_states = {
            "test-repo": RepoPRState(
                repo_name="test-repo", commit_sha="synced-sha", pr_creation_status="completed"
            )
        }

        pushed = AutofixOnCompletionHook._push_changes(self.group, 123, state)
        assert pushed is False
        mock_push_changes.assert_not_called()


HOOK_PATH = "sentry.seer.autofix.on_completion_hook"
COMPLETION_PATH = "sentry.seer.autofix.pr_iteration.completion"
PR_STATE_PATH = "sentry.seer.autofix.pr_iteration.pr_state"
COMMENT_TASK_DELAY = "sentry.tasks.seer.pr_iteration.comment_on_out_of_credits.delay"


class TestPrIterationCompletionHook(TestCase):
    """Push vs webhook behavior across the two hook passes of one iteration."""

    def setUp(self) -> None:
        super().setUp()
        self.organization = self.create_organization()
        self.project = self.create_project(organization=self.organization)
        self.group = self.create_group(project=self.project)

    def _pr_state(self, commit_sha: str | None, **kwargs: object) -> dict[str, RepoPRState]:
        return {
            "test-repo": RepoPRState(
                repo_name="test-repo",
                provider="github",
                pr_id=77,
                pr_number=7,
                pr_url="https://example.com/pull/7",
                pr_creation_status="completed",
                commit_sha=commit_sha,
                **kwargs,
            )
        }

    def _unsynced(self) -> SeerRunState:
        """The agent has finished, but its changes are not on the PR yet."""
        state = run_state(
            blocks=[pr_iteration_memory_block(commit_sha="iteration-sha")],
            metadata={"group_id": self.group.id},
        )
        state.repo_pr_states = self._pr_state("stale-sha")
        return state

    def _synced(self) -> SeerRunState:
        """The push landed: this is the pass that hands back to the queue."""
        state = run_state(
            blocks=[pr_iteration_memory_block(commit_sha="synced-sha")],
            metadata={"group_id": self.group.id},
        )
        state.repo_pr_states = self._pr_state("synced-sha")
        return state

    def _push(self, state: SeerRunState) -> bool:
        """True when a push happened (or was attempted and succeeded)."""
        outcome = pr_iteration_push_outcome(
            iteration_log_context(self.organization, self.group, state),
            self.group,
            123,
            state,
            AutofixReferrer.GITHUB_PR_COMMENT,
        )
        return outcome is None

    def _record_push(
        self, state: SeerRunState, queued_at: str, status: str, source: str = "pr_iteration"
    ) -> None:
        state.pr_push_log = [
            PushLogEntry.parse_obj(
                {
                    "request": {
                        "repo_name": "test-repo",
                        "action": "update",
                        "source": source,
                        "queued_at": queued_at,
                    },
                    "outcome": {"status": status},
                }
            )
        ]

    def _webhook(self, state: SeerRunState) -> None:
        iteration_fields = iteration_completed_webhook_fields(
            self.organization,
            self.group,
            state,
            AutofixOnCompletionHook._format_code_changes_payload,
            retrying=False,
        )
        if iteration_fields is not None:
            AutofixOnCompletionHook._send_step_webhook(
                self.organization, 123, state, self.group, iteration_fields=iteration_fields
            )

    @patch(f"{HOOK_PATH}.broadcast_webhooks_for_organization.delay")
    def test_a_pass_that_is_still_owed_a_push_does_not_emit_webhook(
        self, mock_broadcast: MagicMock
    ) -> None:
        self._webhook(self._unsynced())

        mock_broadcast.assert_not_called()

    @patch(f"{HOOK_PATH}.broadcast_webhooks_for_organization.delay")
    def test_the_pass_where_the_changes_landed_emits_iteration_completed(
        self, mock_broadcast: MagicMock
    ) -> None:
        self._webhook(self._synced())

        assert (
            mock_broadcast.call_args.kwargs["event_name"]
            == SeerActionType.ITERATION_COMPLETED.value
        )

    @patch(f"{HOOK_PATH}.broadcast_webhooks_for_organization.delay")
    def test_a_terminally_errored_repo_still_emits_the_webhook(
        self, mock_broadcast: MagicMock
    ) -> None:
        """We stop waiting for a sync a failed PR creation will never deliver."""
        state = self._unsynced()
        state.repo_pr_states = self._pr_state("stale-sha")
        state.repo_pr_states["test-repo"].pr_creation_status = "error"

        self._webhook(state)

        mock_broadcast.assert_called_once()

    @patch(f"{HOOK_PATH}.broadcast_webhooks_for_organization.delay")
    def test_a_seer_push_that_ran_out_of_credits_does_not_emit_webhook(
        self, mock_broadcast: MagicMock
    ) -> None:
        # The redo's push emits it once the changes land.
        self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        mark_out_of_credits(
            run_id=123, organization_id=self.organization.id, stranded_action=StrandedAction.PUSH
        )
        state = self._unsynced()
        repo_state = state.repo_pr_states["test-repo"]
        repo_state.pr_creation_status = "error"
        repo_state.pr_creation_error_code = "out_of_credits"

        self._webhook(state)

        mock_broadcast.assert_not_called()

    @patch(f"{HOOK_PATH}.broadcast_webhooks_for_organization.delay")
    def test_a_branch_moved_retry_refused_for_credits_does_not_emit_webhook(
        self, mock_broadcast: MagicMock
    ) -> None:
        # The redone retry's push emits it once the changes land.
        self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        mark_out_of_credits(
            run_id=123,
            organization_id=self.organization.id,
            stranded_action=StrandedAction.BRANCH_MOVED_RETRY,
        )
        state = self._unsynced()
        repo_state = state.repo_pr_states["test-repo"]
        repo_state.pr_creation_status = "error"
        repo_state.pr_creation_error_code = "branch_moved"

        self._webhook(state)

        mock_broadcast.assert_not_called()

    @patch(f"{HOOK_PATH}.broadcast_webhooks_for_organization.delay")
    def test_an_iteration_without_pr_states_does_not_take_down_the_hook(
        self, mock_broadcast: MagicMock
    ) -> None:
        """Was an assert, which took the rest of the hook -- push included -- with it."""
        state = run_state(
            blocks=[pr_iteration_memory_block()], metadata={"group_id": self.group.id}
        )

        self._webhook(state)

        mock_broadcast.assert_not_called()

    @patch(f"{COMPLETION_PATH}.consume_queued_feedback")
    @patch(f"{COMPLETION_PATH}.trigger_push_changes")
    def test_no_pr_states_does_not_open_a_new_pr(
        self, mock_push: MagicMock, mock_consume: MagicMock
    ) -> None:
        """Webhook return is not enough: execute() still reaches the pipeline."""
        state = run_state(
            blocks=[pr_iteration_memory_block()], metadata={"group_id": self.group.id}
        )

        AutofixOnCompletionHook._maybe_continue_pipeline(self.organization, 123, state, self.group)

        mock_push.assert_not_called()
        mock_consume.assert_not_called()

    @patch(f"{COMPLETION_PATH}.trigger_push_changes")
    def test_a_pass_that_pushes(self, mock_push: MagicMock) -> None:
        state = self._unsynced()

        pushed = self._push(state)

        assert pushed is True
        mock_push.assert_called_once()

    @patch(f"{COMPLETION_PATH}.trigger_push_changes")
    def test_the_hand_back_pass_does_not_push_again(self, mock_push: MagicMock) -> None:
        """Already synced is the previous push landing, not the agent idling."""
        state = self._synced()

        pushed = self._push(state)

        assert pushed is False
        mock_push.assert_not_called()

    @patch(f"{COMPLETION_PATH}.complete_pr_iteration_details")
    @patch(f"{COMPLETION_PATH}.consume_queued_feedback")
    @patch(f"{COMPLETION_PATH}.trigger_push_changes")
    @patch(f"{HOOK_PATH}.broadcast_webhooks_for_organization.delay")
    def test_a_push_that_found_nothing_finishes_the_iteration(
        self,
        mock_broadcast: MagicMock,
        mock_push: MagicMock,
        mock_consume: MagicMock,
        mock_complete: MagicMock,
    ) -> None:
        """Edits that cancel out make no commit, so the commit SHA never catches up. The push's
        outcome ends the iteration instead of queueing the same push again, forever."""
        state = self._unsynced()
        self._record_push(state, "2026-02-10T00:01:00Z", "no_changes")

        AutofixOnCompletionHook._complete_pr_iteration(
            self.organization, state.run_id, state, self.group.id, AutofixReferrer.GITHUB_PR_COMMENT
        )

        mock_push.assert_not_called()
        mock_consume.assert_called_once()
        assert mock_complete.call_args.kwargs["outcome"] == PrIterationOutcome.NO_CODE_CHANGES.value
        assert (
            mock_broadcast.call_args.kwargs["event_name"]
            == SeerActionType.ITERATION_COMPLETED.value
        )

    @patch(f"{COMPLETION_PATH}.trigger_push_changes")
    def test_an_empty_push_by_the_agent_does_not_cover_its_edits(
        self, mock_push: MagicMock
    ) -> None:
        """The agent can push mid-step and keep editing, so its edits may be newer than the push."""
        state = self._unsynced()
        self._record_push(state, "2026-02-10T00:01:00Z", "no_changes", source="agent")

        assert self._push(state) is True
        mock_push.assert_called_once()

    @patch(f"{COMPLETION_PATH}.trigger_push_changes")
    def test_a_push_that_found_nothing_does_not_cover_later_edits(
        self, mock_push: MagicMock
    ) -> None:
        state = self._unsynced()
        self._record_push(state, "2026-02-10T00:01:00Z", "no_changes")
        later_block = pr_iteration_memory_block(iteration_index=2)
        later_block.id = "block-next-iteration"
        later_block.timestamp = "2026-02-10T00:02:00Z"
        state.blocks.append(later_block)

        assert self._push(state) is True
        mock_push.assert_called_once()

    @patch(f"{COMPLETION_PATH}.trigger_push_changes")
    def test_an_iteration_that_changed_nothing_does_not_push(self, mock_push: MagicMock) -> None:
        """The run's cumulative diff is not the question -- the *latest*
        iteration's own blocks are, so a prior iteration's patches (still on
        the merged diff) must not make this one look like it pushed."""
        state = run_state(
            blocks=[
                pr_iteration_memory_block(iteration_index=1, commit_sha="stale-sha"),
                MemoryBlock(
                    id="block-pr-iteration-2",
                    message=Message(
                        role="assistant",
                        content="nothing to do",
                        metadata={
                            "step": "pr_iteration",
                            "iteration_index": "2",
                            "feedback": "double check the fix",
                        },
                    ),
                    timestamp="2026-02-10T00:00:00Z",
                ),
            ],
            metadata={"group_id": self.group.id},
        )
        state.repo_pr_states = self._pr_state("stale-sha")

        outcome = pr_iteration_push_outcome(
            iteration_log_context(self.organization, self.group, state),
            self.group,
            123,
            state,
            AutofixReferrer.GITHUB_PR_COMMENT,
        )

        assert outcome == PrIterationOutcome.NO_CODE_CHANGES
        mock_push.assert_not_called()

    @patch(f"{COMPLETION_PATH}.trigger_push_changes")
    def test_a_repo_whose_pr_creation_errored_stops_the_push(self, mock_push: MagicMock) -> None:
        """Re-pushing into it would re-fire this hook in a loop."""
        state = self._unsynced()
        state.repo_pr_states["test-repo"].pr_creation_status = "error"

        pushed = self._push(state)

        assert pushed is False
        mock_push.assert_not_called()

    def _github_repo(self, name: str = "test-repo", external_id: str = "1") -> None:
        Repository.objects.create(
            organization_id=self.organization.id,
            name=name,
            provider="integrations:github",
            external_id=external_id,
        )

    @patch(f"{PR_STATE_PATH}.metrics.incr")
    @patch(f"{COMPLETION_PATH}.pause_pr_iteration")
    @patch(f"{PR_STATE_PATH}.GetPullRequestProtocol", object)
    @patch(f"{PR_STATE_PATH}.scm_actions.get_pull_request")
    @patch(f"{PR_STATE_PATH}.make_scm")
    @patch(f"{COMPLETION_PATH}.trigger_push_changes")
    def test_a_closed_pr_stops_the_push(
        self,
        mock_push: MagicMock,
        mock_make_scm: MagicMock,
        mock_get_pull_request: MagicMock,
        mock_pause: MagicMock,
        mock_incr: MagicMock,
    ) -> None:
        """Closing the PR is the stop signal; pushing into it would talk past it."""
        self._github_repo()
        mock_get_pull_request.return_value = {"data": {"state": "closed"}}

        pushed = self._push(self._unsynced())

        assert pushed is False
        mock_push.assert_not_called()
        assert mock_pause.call_args.kwargs["reason"] == PauseReason.PR_CLOSED
        mock_incr.assert_any_call("autofix.pr_iteration.pr_closed", tags={"gate": "push"})

    @patch(f"{PR_STATE_PATH}.GetPullRequestProtocol", object)
    @patch(f"{PR_STATE_PATH}.scm_actions.get_pull_request")
    @patch(f"{PR_STATE_PATH}.make_scm")
    @patch(f"{COMPLETION_PATH}.trigger_push_changes")
    def test_an_open_pr_still_pushes(
        self, mock_push: MagicMock, mock_make_scm: MagicMock, mock_get_pull_request: MagicMock
    ) -> None:
        self._github_repo()
        mock_get_pull_request.return_value = {"data": {"state": "open"}}

        pushed = self._push(self._unsynced())

        assert pushed is True
        mock_push.assert_called_once()

    @patch(f"{PR_STATE_PATH}.GetPullRequestProtocol", object)
    @patch(f"{PR_STATE_PATH}.scm_actions.get_pull_request")
    @patch(f"{PR_STATE_PATH}.make_scm")
    @patch(f"{COMPLETION_PATH}.trigger_push_changes")
    def test_one_closed_pr_stops_a_multi_repo_push(
        self, mock_push: MagicMock, mock_make_scm: MagicMock, mock_get_pull_request: MagicMock
    ) -> None:
        """A push serves every repo at once, so it cannot skip just the closed one."""
        self._github_repo()
        self._github_repo("other-repo", external_id="2")
        state = self._unsynced()
        state.repo_pr_states["other-repo"] = RepoPRState(
            repo_name="other-repo",
            provider="github",
            pr_id=88,
            pr_number=8,
            pr_url="https://example.com/pull/8",
            pr_creation_status="completed",
            commit_sha="stale-sha",
        )
        mock_get_pull_request.side_effect = [
            {"data": {"state": "open"}},
            {"data": {"state": "closed"}},
        ]

        pushed = self._push(state)

        assert pushed is False
        mock_push.assert_not_called()

    @patch(f"{PR_STATE_PATH}.GetPullRequestProtocol", object)
    @patch(f"{PR_STATE_PATH}.scm_actions.get_pull_request", side_effect=ValueError("boom"))
    @patch(f"{PR_STATE_PATH}.make_scm")
    @patch(f"{COMPLETION_PATH}.trigger_push_changes")
    def test_a_pr_we_cannot_read_still_pushes(
        self, mock_push: MagicMock, mock_make_scm: MagicMock, mock_get_pull_request: MagicMock
    ) -> None:
        """A transient read failure must not silently drop the iteration's changes."""
        self._github_repo()

        pushed = self._push(self._unsynced())

        assert pushed is True
        mock_push.assert_called_once()

    @patch(f"{COMPLETION_PATH}.trigger_push_changes", side_effect=ValueError("boom"))
    def test_a_failed_push_is_swallowed(self, mock_push: MagicMock) -> None:
        state = self._unsynced()

        pushed = self._push(state)

        assert pushed is False

    @patch(
        f"{COMPLETION_PATH}.consume_queued_feedback",
    )
    @patch(f"{COMPLETION_PATH}.trigger_push_changes", side_effect=ValueError("boom"))
    def test_a_failed_push_does_not_consume_queued_feedback(
        self, mock_push: MagicMock, mock_consume: MagicMock
    ) -> None:
        """A broken push should not hand queued feedback off as if it landed."""
        AutofixOnCompletionHook._maybe_continue_pipeline(
            self.organization, 123, self._unsynced(), self.group
        )

        mock_consume.assert_not_called()

    @patch(f"{COMPLETION_PATH}.consume_queued_autofix_feedback.apply_async")
    def test_the_hand_back_to_the_queue_schedules_the_drain(self, mock_apply: MagicMock) -> None:
        state = self._synced()

        continue_pr_iteration(
            self.organization, self.group, 123, state, AutofixReferrer.ON_COMPLETION_HOOK
        )

        task_kwargs = mock_apply.call_args.kwargs["kwargs"]
        assert task_kwargs["run_id"] == 123
        assert task_kwargs["organization_id"] == self.organization.id
        assert task_kwargs["trigger_id"]
        assert task_kwargs["trigger_source"] == ConsumeTriggerSource.COMPLETION

    @patch(f"{COMPLETION_PATH}.complete_pr_iteration_details")
    def test_no_pull_request_reaches_completion_details_as_that_outcome(
        self, mock_complete: MagicMock
    ) -> None:
        state = run_state(
            blocks=[pr_iteration_memory_block()], metadata={"group_id": self.group.id}
        )

        continue_pr_iteration(
            self.organization, self.group, 123, state, AutofixReferrer.ON_COMPLETION_HOOK
        )

        assert mock_complete.call_args.kwargs["outcome"] == PrIterationOutcome.NO_PULL_REQUEST.value

    @patch(f"{COMPLETION_PATH}.complete_pr_iteration_details")
    def test_already_synced_reaches_completion_details_as_that_outcome(
        self, mock_complete: MagicMock
    ) -> None:
        continue_pr_iteration(
            self.organization, self.group, 123, self._synced(), AutofixReferrer.ON_COMPLETION_HOOK
        )

        assert mock_complete.call_args.kwargs["outcome"] == PrIterationOutcome.ALREADY_PUSHED.value

    @patch(f"{COMPLETION_PATH}.complete_pr_iteration_details")
    @patch(f"{COMPLETION_PATH}.trigger_push_changes")
    def test_a_terminally_errored_repo_reaches_completion_details_as_that_outcome(
        self, mock_push: MagicMock, mock_complete: MagicMock
    ) -> None:
        state = self._unsynced()
        state.repo_pr_states["test-repo"].pr_creation_status = "error"

        continue_pr_iteration(
            self.organization, self.group, 123, state, AutofixReferrer.ON_COMPLETION_HOOK
        )

        assert (
            mock_complete.call_args.kwargs["outcome"]
            == PrIterationOutcome.PR_CREATION_ERRORED.value
        )

    def _branch_moved(self, feedback: str = "[]", turns: int = 1) -> SeerRunState:
        """The iteration's push was refused because the PR's branch moved, on its ``turns``-th
        turn (each branch-moved retry adds one)."""
        state = self._unsynced()
        state.blocks[0].message.metadata = {
            **(state.blocks[0].message.metadata or {}),
            "iteration_id": "41",
            "feedback": feedback,
        }
        state.blocks = [state.blocks[0].copy(deep=True) for _ in range(turns)]
        pr_state = state.repo_pr_states["test-repo"]
        pr_state.pr_creation_status = "error"
        pr_state.pr_creation_error_code = "branch_moved"
        return state

    def _bot_feedback(self) -> str:
        return serialize_feedback(
            [
                Feedback(
                    source=GithubPrReviewCommentFeedbackSource(
                        comment=GithubPullRequestReviewComment(id=222, body="inline feedback"),
                        author_is_bot=True,
                    )
                )
            ]
        )

    def _branch_moved_push(
        self, state: SeerRunState
    ) -> tuple[PrIterationOutcome | Retrying | None, bool]:
        """The push outcome, and whether it asked Seer for another turn."""
        run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        self.create_seer_agent_run(
            run=run, source=LEGACY_FEATURE_ID, group=self.group, project=self.project
        )
        with (
            self.feature("organizations:autofix-pr-iteration-pin-to-pr-head"),
            patch("sentry.seer.autofix.feature.dispatch.SeerAgentClient") as mock_client_cls,
        ):
            mock_client_cls.return_value.continue_feature_run.return_value = run
            outcome = pr_iteration_push_outcome(
                iteration_log_context(self.organization, self.group, state),
                self.group,
                123,
                state,
                AutofixReferrer.ON_COMPLETION_HOOK,
            )
        return outcome, mock_client_cls.return_value.continue_feature_run.called

    def test_a_branch_moved_push_retries_up_to_the_retry_cap(self) -> None:
        state = self._branch_moved(turns=MAX_BRANCH_MOVED_RETRIES)

        assert self._branch_moved_push(state) == (Retrying.BRANCH_MOVED, True)

    def test_a_branch_moved_push_past_the_retry_cap_ends_the_iteration_as_errored(self) -> None:
        state = self._branch_moved(turns=MAX_BRANCH_MOVED_RETRIES + 1)

        assert self._branch_moved_push(state) == (PrIterationOutcome.PR_CREATION_ERRORED, False)

    def _complete(
        self, state: SeerRunState, seer_error: Exception | None = None
    ) -> tuple[bool, bool]:
        """Run the completion hook on ``state``: whether it asked Seer for another turn, and
        whether it emitted iteration_completed."""
        run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        self.create_seer_agent_run(
            run=run, source=LEGACY_FEATURE_ID, group=self.group, project=self.project
        )
        with (
            self.feature("organizations:autofix-pr-iteration-pin-to-pr-head"),
            patch("sentry.seer.autofix.feature.dispatch.SeerAgentClient") as mock_client_cls,
            patch(f"{HOOK_PATH}.fetch_run_status", return_value=state),
            patch(f"{HOOK_PATH}.broadcast_webhooks_for_organization.delay") as mock_broadcast,
            patch(f"{COMPLETION_PATH}.complete_pr_iteration_details"),
        ):
            continue_feature_run = mock_client_cls.return_value.continue_feature_run
            continue_feature_run.return_value = run
            continue_feature_run.side_effect = seer_error
            AutofixOnCompletionHook.execute(self.organization, 123)

        events = [call.kwargs["event_name"] for call in mock_broadcast.call_args_list]
        return continue_feature_run.called, SeerActionType.ITERATION_COMPLETED.value in events

    def test_a_branch_moved_retry_holds_the_webhook(self) -> None:
        """The retry turn finishes the iteration, and its completion emits the webhook."""
        assert self._complete(self._branch_moved()) == (True, False)

    def test_a_branch_moved_push_past_the_retry_cap_emits_the_webhook(self) -> None:
        state = self._branch_moved(turns=MAX_BRANCH_MOVED_RETRIES + 1)

        assert self._complete(state) == (False, True)

    def test_a_branch_moved_retry_that_seer_refuses_emits_the_webhook(self) -> None:
        state = self._branch_moved()

        assert self._complete(state, seer_error=SeerApiError("unavailable", 503)) == (True, True)

    @patch(f"{PR_STATE_PATH}.GetPullRequestProtocol", object)
    @patch(f"{PR_STATE_PATH}.scm_actions.get_pull_request")
    @patch(f"{PR_STATE_PATH}.make_scm")
    def test_a_branch_moved_push_on_a_closed_pr_emits_the_webhook(
        self, mock_make_scm: MagicMock, mock_get_pull_request: MagicMock
    ) -> None:
        self._github_repo()
        mock_get_pull_request.return_value = {"data": {"state": "closed"}}

        assert self._complete(self._branch_moved()) == (False, True)

    def test_an_automated_iteration_retries_with_pr_iteration_turned_off(self) -> None:
        """A retry finishes the iteration already running, so the iteration gates don't apply."""
        self.project.update_option("sentry:seer_pr_iteration", False)
        state = self._branch_moved(feedback=self._bot_feedback())

        assert self._branch_moved_push(state) == (Retrying.BRANCH_MOVED, True)

    def test_a_push_refused_because_the_branch_moved_retries_the_iteration_pinned(self) -> None:
        run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        self.create_seer_agent_run(
            run=run, source=LEGACY_FEATURE_ID, group=self.group, project=self.project
        )
        state = self._branch_moved()

        with (
            self.feature("organizations:autofix-pr-iteration-pin-to-pr-head"),
            patch("sentry.seer.autofix.feature.dispatch.SeerAgentClient") as mock_client_cls,
            patch(f"{COMPLETION_PATH}.trigger_push_changes") as mock_push,
        ):
            mock_client_cls.return_value.continue_feature_run.return_value = run
            outcome = pr_iteration_push_outcome(
                iteration_log_context(self.organization, self.group, state),
                self.group,
                123,
                state,
                AutofixReferrer.ON_COMPLETION_HOOK,
            )

        assert outcome == Retrying.BRANCH_MOVED
        mock_push.assert_not_called()
        kwargs = mock_client_cls.return_value.continue_feature_run.call_args.kwargs
        assert kwargs["agent_run_options"]["pin_to_pr_head"] is True
        payload = kwargs["payload"]
        assert payload["step"] == AutofixStep.PR_ITERATION
        assert payload["user_context"] == BRANCH_MOVED_RETRY_PROMPT
        assert payload["step_args"]["iteration_index"] == 1
        assert payload["step_args"]["iteration_id"] == 41
        assert payload["step_args"]["feedback"] == "[]"

    @patch(f"{COMPLETION_PATH}.pause_pr_iteration")
    @patch(f"{PR_STATE_PATH}.GetPullRequestProtocol", object)
    @patch(f"{PR_STATE_PATH}.scm_actions.get_pull_request")
    @patch(f"{PR_STATE_PATH}.make_scm")
    def test_a_closed_pr_stops_a_branch_moved_retry(
        self, mock_make_scm: MagicMock, mock_get_pull_request: MagicMock, mock_pause: MagicMock
    ) -> None:
        self._github_repo()
        mock_get_pull_request.return_value = {"data": {"state": "closed"}}
        state = self._branch_moved()

        with (
            self.feature("organizations:autofix-pr-iteration-pin-to-pr-head"),
            patch("sentry.seer.autofix.feature.dispatch.SeerAgentClient") as mock_client_cls,
        ):
            outcome = pr_iteration_push_outcome(
                iteration_log_context(self.organization, self.group, state),
                self.group,
                123,
                state,
                AutofixReferrer.ON_COMPLETION_HOOK,
            )

        assert outcome == PrIterationOutcome.PR_CLOSED
        assert mock_pause.call_args.kwargs["reason"] == PauseReason.PR_CLOSED
        mock_client_cls.return_value.continue_feature_run.assert_not_called()

    def test_a_branch_moved_retry_that_seer_refuses_ends_the_iteration_as_errored(self) -> None:
        run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        self.create_seer_agent_run(
            run=run, source=LEGACY_FEATURE_ID, group=self.group, project=self.project
        )
        state = self._branch_moved()
        error = SeerApiError("unavailable", 503)

        with (
            self.feature("organizations:autofix-pr-iteration-pin-to-pr-head"),
            patch("sentry.seer.autofix.feature.dispatch.SeerAgentClient") as mock_client_cls,
            patch(f"{COMPLETION_PATH}.record_pr_iteration_push_error") as mock_record_push_error,
        ):
            mock_client_cls.return_value.continue_feature_run.side_effect = error
            outcome = pr_iteration_push_outcome(
                iteration_log_context(self.organization, self.group, state),
                self.group,
                123,
                state,
                AutofixReferrer.ON_COMPLETION_HOOK,
            )

        assert outcome == PrIterationOutcome.PR_CREATION_ERRORED
        assert mock_record_push_error.call_args.kwargs["error"] is error

    @patch(
        "sentry.seer_credit.backend.check_seer_credits",
        return_value=CheckSeerCreditsResponse(has_enough_credits=False),
    )
    def test_a_branch_moved_retry_refused_for_credits_marks_the_run(
        self, mock_check_seer_credits: MagicMock
    ) -> None:
        with self.feature("organizations:token-billed-seer-enabled"):
            outcome, retried = self._branch_moved_push(self._branch_moved())

        assert outcome == PrIterationOutcome.SENTRY_OUT_OF_CREDITS
        assert retried is False
        assert get_out_of_credits(
            run_id=123, organization_id=self.organization.id
        ) == OutOfCreditsMarker(stranded_action=StrandedAction.BRANCH_MOVED_RETRY)

    @patch(COMMENT_TASK_DELAY)
    @patch(
        "sentry.seer_credit.backend.check_seer_credits",
        return_value=CheckSeerCreditsResponse(has_enough_credits=False),
    )
    def test_a_branch_moved_retry_refused_for_credits_comments_on_the_pr(
        self, mock_check_seer_credits: MagicMock, mock_comment: MagicMock
    ) -> None:
        with self.feature("organizations:token-billed-seer-enabled"):
            self._branch_moved_push(self._branch_moved())

        mock_comment.assert_called_once_with(
            run_id=123,
            organization_id=self.organization.id,
            pr_numbers_by_repo={"test-repo": 7},
            denial_reason=None,
        )

    @patch(f"{COMPLETION_PATH}.complete_pr_iteration_details")
    @patch(f"{COMPLETION_PATH}.consume_queued_feedback")
    @patch(f"{COMPLETION_PATH}.logger")
    def test_a_branch_moved_retry_that_lands_logs_its_result(
        self, mock_logger: MagicMock, mock_consume: MagicMock, mock_complete: MagicMock
    ) -> None:
        self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        state = self._synced()
        state.blocks = [state.blocks[0].copy(deep=True) for _ in range(2)]

        continue_pr_iteration(
            self.organization, self.group, 123, state, AutofixReferrer.ON_COMPLETION_HOOK
        )

        [result] = [
            call.kwargs["extra"]
            for call in mock_logger.info.call_args_list
            if call.args[0] == "autofix.pr_iteration.branch_moved.result"
        ]
        assert result["landed"] is True
        assert result["retries"] == 1

    @patch(f"{COMPLETION_PATH}.complete_pr_iteration_details")
    @patch(f"{COMPLETION_PATH}.consume_queued_feedback")
    @patch(f"{COMPLETION_PATH}.trigger_push_changes")
    @patch(f"{HOOK_PATH}.fetch_run_status")
    def test_a_finished_branch_moved_push_pauses_as_an_error(
        self,
        mock_fetch: MagicMock,
        mock_push: MagicMock,
        mock_consume: MagicMock,
        mock_complete: MagicMock,
    ) -> None:
        self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        state = self._unsynced()
        state.repo_pr_states["test-repo"] = RepoPRState.parse_obj(
            {
                **state.repo_pr_states["test-repo"].dict(),
                "pr_creation_status": "error",
                "pr_creation_error_code": "branch_moved",
                "pr_creation_error": "A different message from Seer.",
            }
        )
        mock_fetch.return_value = state

        AutofixOnCompletionHook.execute(self.organization, 123)

        assert (
            get_pause_reason(run_id=123, organization_id=self.organization.id)
            == PauseReason.RUN_ERRORED
        )
        assert (
            mock_complete.call_args.kwargs["outcome"]
            == PrIterationOutcome.PR_CREATION_ERRORED.value
        )
        mock_push.assert_not_called()
        mock_consume.assert_not_called()

    @patch(f"{COMPLETION_PATH}.complete_pr_iteration_details")
    @patch(f"{COMPLETION_PATH}.pause_pr_iteration")
    def test_another_push_error_does_not_pause_as_branch_moved(
        self, mock_pause: MagicMock, mock_complete: MagicMock
    ) -> None:
        state = self._unsynced()
        repo_state = state.repo_pr_states["test-repo"]
        repo_state.pr_creation_status = "error"
        repo_state.pr_creation_error_code = "another_error"
        repo_state.pr_creation_error = (
            "This branch has commits Seer didn't push, so Seer did not overwrite them."
        )

        continue_pr_iteration(
            self.organization, self.group, 123, state, AutofixReferrer.ON_COMPLETION_HOOK
        )

        mock_pause.assert_not_called()
        assert (
            mock_complete.call_args.kwargs["outcome"]
            == PrIterationOutcome.PR_CREATION_ERRORED.value
        )

    @patch(f"{COMPLETION_PATH}.complete_pr_iteration_details")
    @patch(f"{COMPLETION_PATH}.trigger_push_changes", side_effect=ValueError("boom"))
    def test_a_failed_push_reaches_completion_details_as_that_outcome(
        self, mock_push: MagicMock, mock_complete: MagicMock
    ) -> None:
        continue_pr_iteration(
            self.organization, self.group, 123, self._unsynced(), AutofixReferrer.ON_COMPLETION_HOOK
        )

        assert mock_complete.call_args.kwargs["outcome"] == PrIterationOutcome.PUSH_FAILED.value

    def test_a_failed_push_records_the_trigger_exception_on_the_iteration(self) -> None:
        run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        log_ctx = bootstrap_iteration(
            logger=MagicMock(),
            run_state=run_state(),
            organization_id=self.organization.id,
            group_id=self.group.id,
        )
        iteration_id = trigger_pr_iteration_details(
            log_ctx=log_ctx,
            run_id=123,
            organization_id=self.organization.id,
            trigger_source="feedback",
        )
        assert iteration_id is not None
        state = self._unsynced()
        state.blocks[0].message.metadata = {
            **(state.blocks[0].message.metadata or {}),
            "iteration_id": str(iteration_id),
        }

        with (
            patch(f"{HOOK_PATH}.fetch_run_status", return_value=state),
            patch(f"{COMPLETION_PATH}.trigger_push_changes", side_effect=ValueError("boom")),
            # Keep the row so we can check what the hook wrote before emission removes it.
            patch(f"{COMPLETION_PATH}.complete_pr_iteration_details"),
        ):
            AutofixOnCompletionHook.execute(self.organization, 123)

        row = get_iteration(run, iteration_id)
        assert row is not None
        assert row.data["push_trigger_exception_type"] == "ValueError"

    @patch(f"{COMPLETION_PATH}.complete_pr_iteration_details")
    @patch(f"{COMPLETION_PATH}.consume_queued_feedback")
    @patch(f"{COMPLETION_PATH}.trigger_push_changes", side_effect=SeerOutOfCreditsException())
    def test_a_push_refused_for_credits_marks_the_run(
        self, mock_push: MagicMock, mock_consume: MagicMock, mock_complete: MagicMock
    ) -> None:
        self.create_seer_run(organization=self.organization, seer_run_state_id=123)

        continue_pr_iteration(
            self.organization, self.group, 123, self._unsynced(), AutofixReferrer.ON_COMPLETION_HOOK
        )

        assert is_pr_iteration_paused(run_id=123, organization_id=self.organization.id) is False
        assert get_out_of_credits(
            run_id=123, organization_id=self.organization.id
        ) == OutOfCreditsMarker(stranded_action=StrandedAction.PUSH)
        assert (
            mock_complete.call_args.kwargs["outcome"]
            == PrIterationOutcome.SENTRY_OUT_OF_CREDITS.value
        )
        mock_consume.assert_not_called()

    @patch(COMMENT_TASK_DELAY)
    @patch(f"{COMPLETION_PATH}.consume_queued_feedback")
    @patch(
        f"{COMPLETION_PATH}.trigger_push_changes",
        side_effect=SeerOutOfCreditsException("daily_cap_exceeded"),
    )
    def test_a_push_refused_for_credits_comments_on_the_pr(
        self, mock_push: MagicMock, mock_consume: MagicMock, mock_comment: MagicMock
    ) -> None:
        self.create_seer_run(organization=self.organization, seer_run_state_id=123)

        continue_pr_iteration(
            self.organization, self.group, 123, self._unsynced(), AutofixReferrer.ON_COMPLETION_HOOK
        )

        mock_comment.assert_called_once_with(
            run_id=123,
            organization_id=self.organization.id,
            pr_numbers_by_repo={"test-repo": 7},
            denial_reason="daily_cap_exceeded",
        )

    @patch(f"{COMPLETION_PATH}.trigger_push_changes", side_effect=SeerOutOfCreditsException())
    def test_a_redone_push_refused_for_credits_marks_the_run_again(
        self, mock_push: MagicMock
    ) -> None:
        self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        state = self._unsynced()

        redo_stranded_action(
            iteration_log_context(self.organization, self.group, state),
            self.group,
            123,
            state,
            StrandedAction.PUSH,
        )

        mock_push.assert_called_once()
        assert get_out_of_credits(
            run_id=123, organization_id=self.organization.id
        ) == OutOfCreditsMarker(stranded_action=StrandedAction.PUSH)

    def test_a_redone_branch_moved_retry_past_the_retry_cap_pauses_as_an_error(self) -> None:
        self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        state = self._branch_moved(turns=MAX_BRANCH_MOVED_RETRIES + 1)

        redo_stranded_action(
            iteration_log_context(self.organization, self.group, state),
            self.group,
            123,
            state,
            StrandedAction.BRANCH_MOVED_RETRY,
        )

        assert (
            get_pause_reason(run_id=123, organization_id=self.organization.id)
            == PauseReason.RUN_ERRORED
        )

    @patch(f"{COMPLETION_PATH}.trigger_push_changes")
    def test_a_seer_push_that_ran_out_of_credits_marks_the_run(self, mock_push: MagicMock) -> None:
        self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        state = self._unsynced()
        repo_state = state.repo_pr_states["test-repo"]
        repo_state.pr_creation_status = "error"
        repo_state.pr_creation_error_code = "out_of_credits"

        continue_pr_iteration(
            self.organization, self.group, 123, state, AutofixReferrer.ON_COMPLETION_HOOK
        )

        assert is_pr_iteration_paused(run_id=123, organization_id=self.organization.id) is False
        assert get_out_of_credits(
            run_id=123, organization_id=self.organization.id
        ) == OutOfCreditsMarker(stranded_action=StrandedAction.PUSH)
        mock_push.assert_not_called()

    @patch(f"{COMPLETION_PATH}.trigger_push_changes")
    def test_a_seer_push_that_hit_the_daily_limit_records_the_reason(
        self, mock_push: MagicMock
    ) -> None:
        self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        state = self._unsynced()
        repo_state = state.repo_pr_states["test-repo"]
        repo_state.pr_creation_status = "error"
        # Seer reports every credit refusal as out_of_credits; the denial reason says which.
        repo_state.pr_creation_error_code = OUT_OF_CREDITS
        repo_state.credit_denial_reason = "daily_cap_exceeded"

        continue_pr_iteration(
            self.organization, self.group, 123, state, AutofixReferrer.ON_COMPLETION_HOOK
        )

        assert get_out_of_credits(
            run_id=123, organization_id=self.organization.id
        ) == OutOfCreditsMarker(
            stranded_action=StrandedAction.PUSH, denial_reason="daily_cap_exceeded"
        )

    @patch(COMMENT_TASK_DELAY)
    @patch(f"{COMPLETION_PATH}.trigger_push_changes")
    def test_a_seer_push_that_ran_out_of_credits_comments_on_the_pr(
        self, mock_push: MagicMock, mock_comment: MagicMock
    ) -> None:
        self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        state = self._unsynced()
        repo_state = state.repo_pr_states["test-repo"]
        repo_state.pr_creation_status = "error"
        repo_state.pr_creation_error_code = OUT_OF_CREDITS
        repo_state.credit_denial_reason = "daily_cap_exceeded"

        continue_pr_iteration(
            self.organization, self.group, 123, state, AutofixReferrer.ON_COMPLETION_HOOK
        )

        mock_comment.assert_called_once_with(
            run_id=123,
            organization_id=self.organization.id,
            pr_numbers_by_repo={"test-repo": 7},
            denial_reason="daily_cap_exceeded",
        )

    @patch(f"{COMPLETION_PATH}.complete_pr_iteration_details")
    @patch(f"{COMPLETION_PATH}.trigger_push_changes")
    def test_a_single_run_seer_push_that_ran_out_of_credits_marks_the_run_without_a_push(
        self, mock_push: MagicMock, mock_complete: MagicMock
    ) -> None:
        # The agent pushes a single run's PR itself, so Sentry has no push to redo.
        self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        state = self._unsynced()
        state.metadata = {**(state.metadata or {}), "feature_id": SINGLE_RUN_FEATURE_ID}
        repo_state = state.repo_pr_states["test-repo"]
        repo_state.pr_creation_status = "error"
        repo_state.pr_creation_error_code = "out_of_credits"

        continue_pr_iteration(
            self.organization, self.group, 123, state, AutofixReferrer.ON_COMPLETION_HOOK
        )

        assert get_out_of_credits(
            run_id=123, organization_id=self.organization.id
        ) == OutOfCreditsMarker(stranded_action=None)
        mock_push.assert_not_called()


class TestFailedRunCompletionHook(TestCase):
    """What the hook does with a run that Seer marked ``error``."""

    def setUp(self) -> None:
        super().setUp()
        self.organization = self.create_organization()
        self.project = self.create_project(organization=self.organization)
        self.group = self.create_group(project=self.project)

    def _errored(
        self,
        blocks: list[MemoryBlock],
        failure_reason: str | None = None,
    ) -> SeerRunState:
        state = run_state(
            blocks=blocks,
            metadata={"group_id": self.group.id},
            status="error",
            failure_reason=failure_reason,
        )
        # Un-synced, so a leak into the pipeline would attempt a push.
        state.repo_pr_states = {
            "test-repo": RepoPRState(
                repo_name="test-repo",
                provider="github",
                pr_id=77,
                pr_number=7,
                pr_url="https://example.com/pull/7",
                pr_creation_status="completed",
                commit_sha="stale-sha",
            )
        }
        return state

    def _triggered_iteration(self) -> int:
        """A claimed row that carries everything the completed event needs."""
        self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        bootstrap_iteration(
            logger=MagicMock(),
            run_state=run_state(),
            organization_id=self.organization.id,
            group_id=self.group.id,
        )
        iteration_id = trigger_pr_iteration_details(
            log_ctx=MagicMock(),
            run_id=123,
            organization_id=self.organization.id,
            trigger_source="feedback",
        )
        assert iteration_id is not None
        record_pr_iteration_counts(
            log_ctx=MagicMock(),
            run_id=123,
            organization_id=self.organization.id,
            iteration_id=iteration_id,
            referrer="github_pr_comment",
            feedback_types="github_pr_comment",
            feedback_count=2,
            queued_count=1,
            dropped_count=0,
            automated_feedback_count=1,
            feedback_bot_logins=["coderabbitai[bot]"],
        )
        return iteration_id

    @patch("sentry.analytics.record")
    @patch(f"{HOOK_PATH}.fetch_run_status")
    def test_a_failed_iteration_records_its_batch_under_the_failure_reason(
        self, mock_fetch: MagicMock, mock_record: MagicMock
    ) -> None:
        iteration_id = self._triggered_iteration()
        mock_fetch.return_value = self._errored(
            [pr_iteration_memory_block(iteration_id=iteration_id)],
            failure_reason="timeout",
        )

        AutofixOnCompletionHook.execute(self.organization, 123)

        assert_last_analytics_event(
            mock_record,
            AiAutofixPrIterationFeedbackBatchCompletedEvent(
                iteration_id=iteration_id,
                organization_id=self.organization.id,
                project_id=self.project.id,
                group_id=self.group.id,
                run_id=123,
                referrer="github_pr_comment",
                feedback_types="github_pr_comment",
                trigger_source="feedback",
                feedback_count=2,
                queued_count=1,
                dropped_count=0,
                automated_feedback_count=1,
                outcome="timeout",
                feedback_bot_logins=["coderabbitai[bot]"],
            ),
        )

    @patch(f"{HOOK_PATH}.fetch_run_status")
    def test_a_seer_iteration_that_ran_out_of_credits_marks_the_run_instead_of_pausing(
        self, mock_fetch: MagicMock
    ) -> None:
        self.create_seer_run(
            organization=self.organization, seer_run_state_id=123, user_id=self.user.id
        )
        mock_fetch.return_value = self._errored(
            [pr_iteration_memory_block()], failure_reason="out_of_credits"
        )

        AutofixOnCompletionHook.execute(self.organization, 123)

        assert is_pr_iteration_paused(run_id=123, organization_id=self.organization.id) is False
        # Nothing was refused in Sentry: the next iteration pushes the partial changes.
        assert get_out_of_credits(
            run_id=123, organization_id=self.organization.id
        ) == OutOfCreditsMarker(stranded_action=None)

    @patch(f"{HOOK_PATH}.fetch_run_status")
    def test_a_seer_iteration_that_hit_the_daily_limit_records_the_reason(
        self, mock_fetch: MagicMock
    ) -> None:
        self.create_seer_run(
            organization=self.organization, seer_run_state_id=123, user_id=self.user.id
        )
        # Seer reports every credit refusal as out_of_credits; the denial reason says which.
        state = self._errored([pr_iteration_memory_block()], failure_reason=OUT_OF_CREDITS)
        state.credit_denial_reason = "daily_cap_exceeded"
        mock_fetch.return_value = state

        AutofixOnCompletionHook.execute(self.organization, 123)

        assert get_out_of_credits(
            run_id=123, organization_id=self.organization.id
        ) == OutOfCreditsMarker(stranded_action=None, denial_reason="daily_cap_exceeded")

    @patch(f"{HOOK_PATH}.react_to_completed_iteration")
    @patch(COMMENT_TASK_DELAY)
    @patch(f"{HOOK_PATH}.fetch_run_status")
    def test_a_seer_iteration_that_ran_out_of_credits_comments_and_reacts(
        self, mock_fetch: MagicMock, mock_comment: MagicMock, mock_react: MagicMock
    ) -> None:
        self.create_seer_run(
            organization=self.organization, seer_run_state_id=123, user_id=self.user.id
        )
        state = self._errored([pr_iteration_memory_block()], failure_reason=OUT_OF_CREDITS)
        state.credit_denial_reason = "not_enough_credits"
        mock_fetch.return_value = state

        AutofixOnCompletionHook.execute(self.organization, 123)

        mock_comment.assert_called_once_with(
            run_id=123,
            organization_id=self.organization.id,
            pr_numbers_by_repo={"test-repo": 7},
            denial_reason="not_enough_credits",
        )

        mock_react.assert_called_once_with(self.organization, 123, state)

    @patch(f"{COMPLETION_PATH}.consume_queued_feedback")
    @patch(f"{COMPLETION_PATH}.trigger_push_changes")
    @patch(f"{HOOK_PATH}.fetch_run_status")
    def test_a_failed_iteration_pauses_instead_of_pushing(
        self, mock_fetch: MagicMock, mock_push: MagicMock, mock_consume: MagicMock
    ) -> None:
        self.create_seer_run(
            organization=self.organization, seer_run_state_id=123, user_id=self.user.id
        )
        mock_fetch.return_value = self._errored([pr_iteration_memory_block()])

        AutofixOnCompletionHook.execute(self.organization, 123)

        mock_push.assert_not_called()
        mock_consume.assert_not_called()
        assert is_pr_iteration_paused(run_id=123, organization_id=self.organization.id) is True
        assert (
            get_pause_reason(run_id=123, organization_id=self.organization.id)
            == PauseReason.RUN_ERRORED
        )

    @patch(f"{COMPLETION_PATH}.consume_queued_feedback")
    @patch(f"{COMPLETION_PATH}.trigger_push_changes")
    @patch(f"{HOOK_PATH}.fetch_run_status")
    def test_a_failed_iteration_without_a_run_row_still_stops(
        self, mock_fetch: MagicMock, mock_push: MagicMock, mock_consume: MagicMock
    ) -> None:
        mock_fetch.return_value = self._errored([pr_iteration_memory_block()])

        AutofixOnCompletionHook.execute(self.organization, 123)

        mock_push.assert_not_called()
        mock_consume.assert_not_called()

    @patch(f"{HOOK_PATH}.AutofixOnCompletionHook._maybe_continue_pipeline")
    @patch(f"{HOOK_PATH}.fetch_run_status")
    def test_a_failed_iteration_does_not_reach_the_pipeline(
        self, mock_fetch: MagicMock, mock_continue: MagicMock
    ) -> None:
        self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        mock_fetch.return_value = self._errored([pr_iteration_memory_block()])

        AutofixOnCompletionHook.execute(self.organization, 123)

        mock_continue.assert_not_called()

    @patch(f"{HOOK_PATH}.metrics.incr")
    @patch(f"{COMPLETION_PATH}.complete_pr_iteration_details")
    @patch(f"{HOOK_PATH}.fetch_run_status")
    def test_a_failed_run_on_another_step_stops_at_the_guard(
        self, mock_fetch: MagicMock, mock_complete: MagicMock, mock_incr: MagicMock
    ) -> None:
        self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        mock_fetch.return_value = run_state(
            blocks=[root_cause_memory_block()],
            metadata={"group_id": self.group.id},
            status="error",
            failure_reason="timeout",
        )

        AutofixOnCompletionHook.execute(self.organization, 123)

        mock_complete.assert_not_called()
        assert is_pr_iteration_paused(run_id=123, organization_id=self.organization.id) is False
        mock_incr.assert_any_call(
            "autofix.on_completion_hook.run_not_completed", tags={"status": "error"}
        )

    @patch(f"{HOOK_PATH}.continue_pr_iteration")
    @patch(f"{HOOK_PATH}.fetch_run_status")
    def test_a_completed_iteration_still_reaches_the_pipeline(
        self, mock_fetch: MagicMock, mock_continue: MagicMock
    ) -> None:
        self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        mock_fetch.return_value = run_state(
            blocks=[pr_iteration_memory_block()],
            metadata={"group_id": self.group.id},
        )

        AutofixOnCompletionHook.execute(self.organization, 123)

        mock_continue.assert_called_once()
        assert is_pr_iteration_paused(run_id=123, organization_id=self.organization.id) is False

    @patch(f"{COMPLETION_PATH}.complete_pr_iteration_details")
    @patch(f"{HOOK_PATH}.fetch_run_status")
    def test_a_failed_run_reaches_completion_details_under_its_reason(
        self, mock_fetch: MagicMock, mock_complete: MagicMock
    ) -> None:
        for failure_reason, expected in (
            ("timeout", PrIterationOutcome.TIMEOUT.value),
            ("stalled", PrIterationOutcome.STALLED.value),
            ("out_of_credits", PrIterationOutcome.SEER_OUT_OF_CREDITS.value),
            (None, PrIterationOutcome.ERRORED.value),
        ):
            with self.subTest(failure_reason=failure_reason):
                mock_complete.reset_mock()
                mock_fetch.return_value = self._errored(
                    [pr_iteration_memory_block(commit_sha="iteration-sha")],
                    failure_reason=failure_reason,
                )

                AutofixOnCompletionHook.execute(self.organization, 123)

                assert mock_complete.call_args.kwargs["outcome"] == expected

    @patch(f"{COMPLETION_PATH}.complete_pr_iteration_details")
    @patch(f"{HOOK_PATH}.fetch_run_status")
    def test_a_run_awaiting_user_input_is_not_treated_as_a_failure(
        self, mock_fetch: MagicMock, mock_complete: MagicMock
    ) -> None:
        """Pausing here would abandon feedback the agent can still act on."""
        mock_fetch.return_value = run_state(
            blocks=[pr_iteration_memory_block(commit_sha="iteration-sha")],
            metadata={"group_id": self.group.id},
            status="awaiting_user_input",
        )

        AutofixOnCompletionHook.execute(self.organization, 123)

        mock_complete.assert_not_called()

    @patch(f"{HOOK_PATH}.trigger_autofix_agent")
    @patch(f"{HOOK_PATH}.broadcast_webhooks_for_organization.delay")
    @patch(f"{HOOK_PATH}.process_autofix_updates.apply_async")
    @patch(f"{HOOK_PATH}.SeerAutofixOperator.has_access", return_value=True)
    @patch(f"{HOOK_PATH}.fetch_run_status")
    def test_a_failed_run_notifies_entrypoints_and_sentry_apps(
        self,
        mock_fetch: MagicMock,
        mock_has_access: MagicMock,
        mock_process: MagicMock,
        mock_broadcast: MagicMock,
        mock_trigger: MagicMock,
    ) -> None:
        seer_run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        mock_fetch.return_value = run_state(
            blocks=[root_cause_memory_block()],
            metadata={
                "group_id": self.group.id,
                "stopping_point": AutofixStoppingPoint.CODE_CHANGES.value,
            },
            status="error",
            failure_reason="timeout",
        )

        AutofixOnCompletionHook.execute(self.organization, 123)

        payload = {
            "run_id": 123,
            "sentry_run_id": str(seer_run.uuid),
            "group_id": self.group.id,
            "failure_reason": "timeout",
        }
        mock_process.assert_called_once_with(
            kwargs={
                "event_type": SentryAppEventType.SEER_ERRORED,
                "event_payload": payload,
                "organization_id": self.organization.id,
            }
        )
        mock_broadcast.assert_called_once_with(
            resource_name="seer",
            event_name="errored",
            organization_id=self.organization.id,
            payload=payload,
        )
        mock_trigger.assert_not_called()

    @patch(f"{HOOK_PATH}.broadcast_webhooks_for_organization.delay")
    @patch(f"{HOOK_PATH}.process_autofix_updates.apply_async")
    @patch(f"{HOOK_PATH}.SeerAutofixOperator.has_access", return_value=False)
    @patch(f"{HOOK_PATH}.fetch_run_status")
    def test_a_failed_run_without_entrypoint_access_still_notifies_sentry_apps(
        self,
        mock_fetch: MagicMock,
        mock_has_access: MagicMock,
        mock_process: MagicMock,
        mock_broadcast: MagicMock,
    ) -> None:
        mock_fetch.return_value = run_state(
            blocks=[root_cause_memory_block()],
            metadata={"group_id": self.group.id},
            status="error",
        )

        AutofixOnCompletionHook.execute(self.organization, 123)

        mock_process.assert_not_called()
        mock_broadcast.assert_called_once_with(
            resource_name="seer",
            event_name="errored",
            organization_id=self.organization.id,
            payload={
                "run_id": 123,
                "sentry_run_id": None,
                "group_id": self.group.id,
                "failure_reason": None,
            },
        )

    @patch(f"{HOOK_PATH}.process_autofix_updates.apply_async")
    @patch(f"{HOOK_PATH}.SeerAutofixOperator.has_access", return_value=True)
    @patch(f"{HOOK_PATH}.fetch_run_status")
    def test_a_run_awaiting_user_input_does_not_notify_entrypoints(
        self, mock_fetch: MagicMock, mock_has_access: MagicMock, mock_process: MagicMock
    ) -> None:
        mock_fetch.return_value = run_state(
            blocks=[root_cause_memory_block()],
            metadata={"group_id": self.group.id},
            status="awaiting_user_input",
        )

        AutofixOnCompletionHook.execute(self.organization, 123)

        mock_process.assert_not_called()


class TestPipelineConstants(TestCase):
    """Tests for pipeline constants."""

    def test_pipeline_order(self) -> None:
        """Pipeline order is root_cause -> solution -> code_changes."""
        assert PIPELINE_ORDER == [
            AutofixStep.ROOT_CAUSE,
            AutofixStep.SOLUTION,
            AutofixStep.CODE_CHANGES,
        ]

    def test_stopping_point_to_step_mapping(self) -> None:
        """Stopping points map to correct steps."""
        assert STOPPING_POINT_TO_STEP[AutofixStoppingPoint.ROOT_CAUSE] == AutofixStep.ROOT_CAUSE
        assert STOPPING_POINT_TO_STEP[AutofixStoppingPoint.SOLUTION] == AutofixStep.SOLUTION
        assert STOPPING_POINT_TO_STEP[AutofixStoppingPoint.CODE_CHANGES] == AutofixStep.CODE_CHANGES
        assert AutofixStoppingPoint.OPEN_PR not in STOPPING_POINT_TO_STEP


class TestAutofixOnCompletionHookWebhooks(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.organization = self.create_organization()
        self.project = self.create_project(organization=self.organization)
        self.group = self.create_group(project=self.project)

    @patch("sentry.seer.autofix.on_completion_hook.broadcast_webhooks_for_organization.delay")
    def test_send_step_webhook_artifact_types(self, mock_broadcast: MagicMock) -> None:
        """Tests webhook sending for all artifact-based step types."""
        run_id = 123
        seer_run = self.create_seer_run(organization=self.organization, seer_run_state_id=run_id)

        class TestCaseDict(TypedDict):
            block: MemoryBlock
            expected_event: SeerActionType
            expected_payload_key: str

        test_cases: list[TestCaseDict] = [
            {
                "block": root_cause_memory_block(),
                "expected_event": SeerActionType.ROOT_CAUSE_COMPLETED,
                "expected_payload_key": "root_cause",
            },
            {
                "block": solution_memory_block(),
                "expected_event": SeerActionType.SOLUTION_COMPLETED,
                "expected_payload_key": "solution",
            },
        ]

        for i, test_case in enumerate(test_cases):
            mock_broadcast.reset_mock()
            state = run_state(blocks=[test_case["block"]])
            AutofixOnCompletionHook._send_step_webhook(self.organization, run_id, state, self.group)

            mock_broadcast.assert_called_once()
            call_kwargs = mock_broadcast.call_args.kwargs
            if i == 0:  # First test - verify common fields
                assert call_kwargs["resource_name"] == "seer"
                assert call_kwargs["organization_id"] == self.organization.id
                assert call_kwargs["payload"]["run_id"] == run_id
                assert call_kwargs["payload"]["sentry_run_id"] == str(seer_run.uuid)
            assert call_kwargs["event_name"] == test_case["expected_event"].value
            assert (
                call_kwargs["payload"][test_case["expected_payload_key"]]
                == test_case["block"].artifacts[0].data
            )

    @patch("sentry.seer.autofix.on_completion_hook.broadcast_webhooks_for_organization.delay")
    def test_send_step_webhook_coding(self, mock_broadcast: MagicMock) -> None:
        """Sends coding_completed webhook when file patches exist."""
        state = run_state(
            blocks=[
                root_cause_memory_block(),
                solution_memory_block(),
                code_changes_memory_block(),
            ]
        )
        AutofixOnCompletionHook._send_step_webhook(self.organization, 123, state, self.group)

        mock_broadcast.assert_called_once()
        call_kwargs = mock_broadcast.call_args.kwargs
        assert call_kwargs["event_name"] == SeerActionType.CODING_COMPLETED.value
        assert call_kwargs["payload"]["code_changes"]["test-repo"][0]["path"] == "test.py"
        assert call_kwargs["payload"]["code_changes"]["test-repo"][0]["added"] == 5
        assert call_kwargs["payload"]["code_changes"]["test-repo"][0]["removed"] == 2

    @patch("sentry.seer.autofix.analytics.analytics.record")
    @patch("sentry.seer.autofix.analytics.metrics.incr")
    @patch("sentry.seer.autofix.on_completion_hook.process_autofix_updates.apply_async")
    @patch("sentry.seer.autofix.on_completion_hook.SeerAutofixOperator.has_access")
    @patch("sentry.seer.autofix.on_completion_hook.broadcast_webhooks_for_organization.delay")
    def test_send_step_webhook_pr_iteration(
        self,
        mock_broadcast: MagicMock,
        mock_has_access: MagicMock,
        mock_process_autofix_updates: MagicMock,
        mock_metrics_incr: MagicMock,
        mock_analytics: MagicMock,
    ) -> None:
        mock_has_access.return_value = True

        def assert_activity_exists(**_kwargs: object) -> None:
            assert Activity.objects.filter(
                group=self.group,
                type=ActivityType.SEER_ITERATION_COMPLETED.value,
            ).exists()

        mock_process_autofix_updates.side_effect = assert_activity_exists
        state = run_state(
            blocks=[
                root_cause_memory_block(),
                solution_memory_block(),
                code_changes_memory_block(),
                pr_iteration_memory_block(
                    referrer=AutofixReferrer.GROUP_AUTOFIX_ENDPOINT.value,
                    commit_sha="synced-sha",
                ),
            ]
        )
        state.repo_pr_states = {
            "test-repo": RepoPRState(
                repo_name="test-repo",
                provider="github",
                pr_id=77,
                pr_number=7,
                pr_url="https://example.com/pull/7",
                pr_creation_status="completed",
                commit_sha="synced-sha",
            )
        }

        AutofixOnCompletionHook._send_step_webhook(
            self.organization,
            123,
            state,
            self.group,
            iteration_fields=iteration_completed_webhook_fields(
                self.organization,
                self.group,
                state,
                AutofixOnCompletionHook._format_code_changes_payload,
                retrying=False,
            ),
        )

        mock_broadcast.assert_called_once()
        call_kwargs = mock_broadcast.call_args.kwargs
        assert call_kwargs["event_name"] == SeerActionType.ITERATION_COMPLETED.value
        assert call_kwargs["payload"]["code_changes"]["test-repo"][0]["path"] == "test.py"
        assert call_kwargs["payload"]["pull_requests"][0]["provider"] == "github"
        assert call_kwargs["payload"]["pull_requests"][0]["pull_request"]["pr_number"] == 7
        mock_process_autofix_updates.assert_called_once()
        task_kwargs = mock_process_autofix_updates.call_args.kwargs["kwargs"]
        assert task_kwargs["activity_already_recorded"] is True
        assert "activity_datetime" not in task_kwargs
        assert (
            mock_analytics.call_args.args[0].referrer
            == AutofixReferrer.GROUP_AUTOFIX_ENDPOINT.value
        )
        mock_metrics_incr.assert_any_call("ai.autofix.pr_iteration.completed", sample_rate=1.0)

    @patch("sentry.seer.autofix.analytics.analytics.record")
    @patch("sentry.seer.autofix.on_completion_hook.broadcast_webhooks_for_organization.delay")
    def test_send_step_webhook_pr_iteration_does_not_emit_pr_created(
        self, mock_broadcast: MagicMock, mock_analytics: MagicMock
    ) -> None:
        state = run_state(
            blocks=[
                code_changes_memory_block(),
                pr_iteration_memory_block(commit_sha="synced-sha"),
            ]
        )
        state.repo_pr_states = {
            "test-repo": RepoPRState(
                repo_name="test-repo",
                pr_id=77,
                pr_number=7,
                pr_url="https://example.com/pull/7",
                pr_creation_status="completed",
                commit_sha="synced-sha",
            )
        }

        AutofixOnCompletionHook._send_step_webhook(
            self.organization,
            123,
            state,
            self.group,
            iteration_fields=iteration_completed_webhook_fields(
                self.organization,
                self.group,
                state,
                AutofixOnCompletionHook._format_code_changes_payload,
                retrying=False,
            ),
        )

        assert (
            mock_broadcast.call_args.kwargs["event_name"]
            == SeerActionType.ITERATION_COMPLETED.value
        )
        event_names = [call.args[0].type for call in mock_analytics.call_args_list]
        assert "ai.autofix.pr_created.completed" not in event_names

    @patch("sentry.seer.autofix.on_completion_hook.broadcast_webhooks_for_organization.delay")
    def test_send_step_webhook_pr_iteration_skips_until_synced(
        self, mock_broadcast: MagicMock
    ) -> None:
        """Does not emit iteration_completed until the pushed PR is synced to the iteration."""
        state = run_state(
            blocks=[
                root_cause_memory_block(),
                solution_memory_block(),
                code_changes_memory_block(),
                pr_iteration_memory_block(
                    referrer=AutofixReferrer.GROUP_AUTOFIX_ENDPOINT.value,
                    commit_sha="iteration-sha",
                ),
            ]
        )
        state.repo_pr_states = {
            "test-repo": RepoPRState(
                repo_name="test-repo",
                pr_id=77,
                pr_number=7,
                pr_url="https://example.com/pull/7",
                pr_creation_status="completed",
                commit_sha="stale-sha",
            )
        }

        AutofixOnCompletionHook._send_step_webhook(self.organization, 123, state, self.group)

        mock_broadcast.assert_not_called()

    @patch("sentry.seer.autofix.on_completion_hook.broadcast_webhooks_for_organization.delay")
    def test_send_step_webhook_no_artifacts_no_webhook(self, mock_broadcast: MagicMock) -> None:
        """Does not send webhook when no artifacts or file patches exist."""
        block = MemoryBlock(
            id="block_empty",
            message=Message(role="tool_use", content="test"),
            timestamp="2024-01-01T00:00:00Z",
            artifacts=[],
        )
        state = run_state(blocks=[block])
        AutofixOnCompletionHook._send_step_webhook(self.organization, 123, state, self.group)

        mock_broadcast.assert_not_called()

    def _pr_created_state(self) -> SeerRunState:
        state = run_state(blocks=[code_changes_memory_block()])
        state.repo_pr_states = {
            "test-repo": RepoPRState(
                repo_name="test-repo",
                provider="github",
                pr_id=77,
                pr_number=7,
                pr_url="https://example.com/pull/7",
                pr_creation_status="completed",
            )
        }
        return state

    @patch("sentry.seer.autofix.on_completion_hook.process_autofix_updates.apply_async")
    @patch("sentry.seer.autofix.on_completion_hook.emit_pr_ready_for_review")
    @patch("sentry.seer.autofix.on_completion_hook.broadcast_webhooks_for_organization.delay")
    def test_failed_pr_creation_notifies_entrypoints_and_sentry_apps(
        self, mock_broadcast: MagicMock, mock_emit: MagicMock, mock_process: MagicMock
    ) -> None:
        state = run_state(blocks=[code_changes_memory_block()])
        state.repo_pr_states = {
            "test-repo": RepoPRState(
                repo_name="test-repo",
                pr_creation_status="error",
            )
        }

        seer_run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        with patch(
            "sentry.seer.autofix.on_completion_hook.SeerAutofixOperator.has_access",
            return_value=True,
        ):
            AutofixOnCompletionHook._send_step_webhook(self.organization, 123, state, self.group)

        mock_emit.assert_not_called()
        assert not Activity.objects.filter(
            group=self.group,
            type=ActivityType.SEER_PR_CREATED.value,
        ).exists()
        mock_process.assert_called_once_with(
            kwargs={
                "event_type": SentryAppEventType.SEER_ERRORED,
                "event_payload": {
                    "run_id": 123,
                    "sentry_run_id": str(seer_run.uuid),
                    "group_id": self.group.id,
                    "failure_reason": PR_CREATION_FAILED_REASON,
                },
                "organization_id": self.organization.id,
            }
        )
        mock_broadcast.assert_called_once_with(
            resource_name="seer",
            event_name="errored",
            organization_id=self.organization.id,
            payload=mock_process.call_args.kwargs["kwargs"]["event_payload"],
        )

    @patch("sentry.seer.autofix.on_completion_hook.process_autofix_updates.apply_async")
    @patch("sentry.seer.autofix.on_completion_hook.broadcast_webhooks_for_organization.delay")
    def test_pr_creation_out_of_credits_notifies_entrypoints_and_sentry_apps(
        self, mock_broadcast: MagicMock, mock_process: MagicMock
    ) -> None:
        state = run_state(blocks=[code_changes_memory_block()])
        state.repo_pr_states = {
            "test-repo": RepoPRState(
                repo_name="test-repo",
                pr_creation_status="error",
                pr_creation_error_code="out_of_credits",
                credit_denial_reason="daily_cap_exceeded",
            )
        }

        seer_run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        with patch(
            "sentry.seer.autofix.on_completion_hook.SeerAutofixOperator.has_access",
            return_value=True,
        ):
            AutofixOnCompletionHook._send_step_webhook(self.organization, 123, state, self.group)

        mock_process.assert_called_once_with(
            kwargs={
                "event_type": SentryAppEventType.SEER_ERRORED,
                "event_payload": {
                    "run_id": 123,
                    "sentry_run_id": str(seer_run.uuid),
                    "group_id": self.group.id,
                    "failure_reason": "out_of_credits",
                    "denial_reason": "daily_cap_exceeded",
                },
                "organization_id": self.organization.id,
            }
        )
        mock_broadcast.assert_called_once_with(
            resource_name="seer",
            event_name="errored",
            organization_id=self.organization.id,
            payload={
                "run_id": 123,
                "sentry_run_id": str(seer_run.uuid),
                "group_id": self.group.id,
                "failure_reason": "out_of_credits",
            },
        )

    @patch("sentry.seer.autofix.on_completion_hook.emit_pr_ready_for_review")
    @patch("sentry.seer.autofix.on_completion_hook.broadcast_webhooks_for_organization.delay")
    def test_pr_is_ready_on_open(self, mock_broadcast: MagicMock, mock_emit: MagicMock) -> None:
        state = self._pr_created_state()
        with patch(
            "sentry.seer.autofix.on_completion_hook.SeerAutofixOperator.has_access",
            return_value=True,
        ):
            AutofixOnCompletionHook._send_step_webhook(
                organization=self.organization,
                run_id=123,
                state=state,
                group=self.group,
                fallback_referrer=AutofixReferrer.WEB,
                actor_user_id=self.user.id,
            )

        mock_emit.assert_called_once()
        kwargs = mock_emit.call_args.kwargs
        assert kwargs["group"] == self.group
        assert kwargs["state"] is state
        activity = Activity.objects.get(group=self.group, type=ActivityType.SEER_PR_CREATED.value)
        assert activity.user_id == self.user.id

    @patch("sentry.seer.autofix.on_completion_hook.emit_pr_ready_for_review")
    @patch("sentry.seer.autofix.on_completion_hook.broadcast_webhooks_for_organization.delay")
    def test_draft_pr_is_not_ready_on_open(
        self, mock_broadcast: MagicMock, mock_emit: MagicMock
    ) -> None:
        state = self._pr_created_state()
        with self.feature(REVIEW_REQUEST_FLAG):
            AutofixOnCompletionHook._send_step_webhook(self.organization, 123, state, self.group)

        mock_emit.assert_not_called()
        assert mock_broadcast.call_args.kwargs["event_name"] == SeerActionType.PR_CREATED.value


class TestAutofixOnCompletionHookHandoff(TestCase):
    """Tests for coding agent handoff logic in AutofixOnCompletionHook."""

    def setUp(self) -> None:
        super().setUp()
        self.organization = self.create_organization()
        self.project = self.create_project(organization=self.organization)
        self.group = self.create_group(project=self.project)

    def _make_handoff_config(
        self,
        handoff_point: AutofixHandoffPoint = AutofixHandoffPoint.ROOT_CAUSE,
        integration_id: int = 123,
    ) -> SeerAutomationHandoffConfiguration:
        """Helper to create a handoff configuration in ProjectOptions.

        Returns the expected SeerAutomationHandoffConfiguration."""
        self.project.update_option("sentry:seer_automation_handoff_point", handoff_point.value)
        self.project.update_option(
            "sentry:seer_automation_handoff_target", "cursor_background_agent"
        )
        self.project.update_option("sentry:seer_automation_handoff_integration_id", integration_id)
        self.project.update_option("sentry:seer_automation_handoff_auto_create_pr", True)

        return SeerAutomationHandoffConfiguration(
            handoff_point=handoff_point,
            target="cursor_background_agent",
            integration_id=integration_id,
            auto_create_pr=True,
        )

    @patch("sentry.seer.autofix.on_completion_hook.get_automation_handoff")
    def test_get_handoff_config_returns_none_when_not_root_cause_step(
        self, mock_get_handoff: MagicMock
    ) -> None:
        """Returns None without reading preferences when current step is not ROOT_CAUSE."""
        result = AutofixOnCompletionHook._get_handoff_config_if_applicable(
            stopping_point=AutofixStoppingPoint.CODE_CHANGES,
            current_step=AutofixStep.SOLUTION,  # Not ROOT_CAUSE
            group=self.group,
        )

        assert result is None
        mock_get_handoff.assert_not_called()

    @patch("sentry.seer.autofix.on_completion_hook.get_automation_handoff")
    def test_get_handoff_config_returns_none_when_stopping_at_root_cause(
        self, mock_get_handoff: MagicMock
    ) -> None:
        """Returns None without reading preferences when stopping point is ROOT_CAUSE."""
        result = AutofixOnCompletionHook._get_handoff_config_if_applicable(
            stopping_point=AutofixStoppingPoint.ROOT_CAUSE,
            current_step=AutofixStep.ROOT_CAUSE,
            group=self.group,
        )

        assert result is None
        mock_get_handoff.assert_not_called()

    def test_get_handoff_config_returns_none_when_no_handoff_configured(self) -> None:
        """Returns None when project has no automation handoff configured."""
        result = AutofixOnCompletionHook._get_handoff_config_if_applicable(
            stopping_point=AutofixStoppingPoint.CODE_CHANGES,
            current_step=AutofixStep.ROOT_CAUSE,
            group=self.group,
        )

        assert result is None

    def test_get_handoff_config_returns_config_when_applicable(self) -> None:
        """Returns handoff config when options are set and conditions are met."""
        expected_handoff_config = self._make_handoff_config()

        result = AutofixOnCompletionHook._get_handoff_config_if_applicable(
            stopping_point=AutofixStoppingPoint.CODE_CHANGES,
            current_step=AutofixStep.ROOT_CAUSE,
            group=self.group,
        )

        assert result == expected_handoff_config

    @patch("sentry.seer.autofix.on_completion_hook.trigger_coding_agent_handoff")
    def test_maybe_continue_pipeline_triggers_handoff_when_configured(
        self, mock_trigger_handoff: MagicMock
    ) -> None:
        """Triggers handoff instead of continuing pipeline when handoff is configured."""
        self._make_handoff_config()
        mock_trigger_handoff.return_value = {"successes": [], "failures": []}

        state = run_state(
            blocks=[
                root_cause_memory_block(
                    referrer=AutofixReferrer.ISSUE_SUMMARY_POST_PROCESS_FIXABILITY.value
                )
            ],
            metadata={
                "group_id": self.group.id,
                "stopping_point": AutofixStoppingPoint.CODE_CHANGES.value,
            },
        )

        AutofixOnCompletionHook._maybe_continue_pipeline(self.organization, 123, state, self.group)

        mock_trigger_handoff.assert_called_once()
        assert (
            mock_trigger_handoff.call_args.kwargs["referrer"]
            == AutofixReferrer.ISSUE_SUMMARY_POST_PROCESS_FIXABILITY
        )

    @patch("sentry.seer.autofix.on_completion_hook.trigger_coding_agent_handoff")
    def test_trigger_coding_agent_handoff_clears_preference_on_not_found(
        self, mock_trigger: MagicMock
    ) -> None:
        """When IntegrationNotFound is raised, automation_handoff is cleared from preferences."""
        from sentry.seer.autofix.coding_agent import IntegrationNotFound

        mock_trigger.side_effect = IntegrationNotFound()
        handoff_config = self._make_handoff_config()

        AutofixOnCompletionHook._trigger_coding_agent_handoff(
            organization=self.organization,
            run_id=123,
            group=self.group,
            handoff_config=handoff_config,
        )

        assert self.project.get_option("sentry:seer_automation_handoff_point") is None
        assert self.project.get_option("sentry:seer_automation_handoff_target") is None
        assert self.project.get_option("sentry:seer_automation_handoff_integration_id") is None

    @patch("sentry.seer.autofix.on_completion_hook.trigger_coding_agent_handoff")
    def test_trigger_coding_agent_handoff_calls_function(self, mock_trigger: MagicMock) -> None:
        """Test _trigger_coding_agent_handoff calls the trigger function correctly."""
        mock_trigger.return_value = {
            "successes": [{"repo": "owner/repo"}],
            "failures": [],
        }
        handoff_config = self._make_handoff_config()

        AutofixOnCompletionHook._trigger_coding_agent_handoff(
            organization=self.organization,
            run_id=123,
            group=self.group,
            handoff_config=handoff_config,
            referrer=AutofixReferrer.AGENTIC_TRIAGE,
        )

        mock_trigger.assert_called_once()
        call_kwargs = mock_trigger.call_args.kwargs
        assert call_kwargs["run_id"] == 123
        assert call_kwargs["integration_id"] == 123
        assert call_kwargs["referrer"] == AutofixReferrer.AGENTIC_TRIAGE


class AutofixOnCompletionHookTest(TestCase):
    """Test the AutofixOnCompletionHook behavior."""

    @patch(
        "sentry.seer.autofix.on_completion_hook.AutofixOnCompletionHook._maybe_continue_pipeline"
    )
    @patch("sentry.seer.autofix.on_completion_hook.AutofixOnCompletionHook._send_step_webhook")
    @patch("sentry.seer.autofix.on_completion_hook.fetch_run_status")
    def test_passes_viewer_actor_to_step_webhook(
        self,
        mock_fetch_run_status: MagicMock,
        mock_send_webhook: MagicMock,
        mock_continue_pipeline: MagicMock,
    ) -> None:
        group = self.create_group(project=self.project)
        mock_fetch_run_status.return_value = run_state(
            blocks=[code_changes_memory_block()],
            metadata={"group_id": group.id},
        )

        with viewer_context_scope(
            ViewerContext(
                actor=Actor(type=ActorType.USER, actor_id=self.user.id),
                organization_id=self.organization.id,
            )
        ):
            AutofixOnCompletionHook.execute(self.organization, 123)

        assert mock_send_webhook.call_args.kwargs["actor_user_id"] == self.user.id

    @patch("sentry.seer.autofix.on_completion_hook.fetch_run_status")
    @patch("sentry.seer.autofix.on_completion_hook.trigger_autofix_agent")
    def test_next_step_not_triggered_when_coding_disabled(
        self, mock_trigger_autofix: MagicMock, mock_fetch_run_status: MagicMock
    ) -> None:
        """Test that next step is not triggered if next step is CODE_CHANGES and sentry:enable_seer_coding is disabled."""
        self.organization.update_option("sentry:enable_seer_coding", False)
        group = self.create_group(project=self.project)

        # Mock run state: SOLUTION step just completed
        state = run_state(
            blocks=[solution_memory_block()],
            metadata={
                "stopping_point": AutofixStoppingPoint.CODE_CHANGES.value,
                "group_id": group.id,
            },
        )
        mock_fetch_run_status.return_value = state

        # Execute the hook
        AutofixOnCompletionHook.execute(self.organization, 123)

        # Verify: trigger_autofix_agent was NOT called (next step blocked)
        mock_trigger_autofix.assert_not_called()

    @patch("sentry.seer.autofix.on_completion_hook.fetch_run_status")
    @patch("sentry.seer.autofix.on_completion_hook.trigger_autofix_agent")
    def test_next_step_triggered_when_coding_enabled(
        self, mock_trigger_autofix: MagicMock, mock_fetch_run_status: MagicMock
    ) -> None:
        """Test that next step IS triggered when next step is CODE_CHANGES and sentry:enable_seer_coding is enabled."""
        self.organization.update_option("sentry:enable_seer_coding", True)
        group = self.create_group(project=self.project)

        seer_run = self.create_seer_run(
            organization=self.organization,
            seer_run_state_id=123,
            last_triggered_at=before_now(days=1),
        )

        # Mock run state: SOLUTION step just completed
        state = run_state(
            blocks=[solution_memory_block()],
            metadata={
                "stopping_point": AutofixStoppingPoint.CODE_CHANGES.value,
                "group_id": group.id,
            },
        )
        mock_fetch_run_status.return_value = state

        # Execute the hook
        AutofixOnCompletionHook.execute(self.organization, 123)

        # Verify: trigger_autofix_agent WAS called with CODE_CHANGES step
        mock_trigger_autofix.assert_called_once()
        call_kwargs = mock_trigger_autofix.call_args.kwargs
        assert call_kwargs["step"] == AutofixStep.CODE_CHANGES
        assert call_kwargs["group"] == group
        assert call_kwargs["run_id"] == 123

        seer_run.refresh_from_db()
        group.refresh_from_db()
        assert seer_run.last_triggered_at == group.seer_explorer_autofix_last_triggered

    @patch(
        "sentry.seer.autofix.on_completion_hook.AutofixOnCompletionHook._maybe_continue_pipeline"
    )
    @patch("sentry.seer.autofix.on_completion_hook.AutofixOnCompletionHook._send_step_webhook")
    @patch("sentry.seer.autofix.on_completion_hook.fetch_run_status")
    def test_error_status_skips_success_path(
        self,
        mock_fetch_run_status: MagicMock,
        mock_send_webhook: MagicMock,
        mock_continue_pipeline: MagicMock,
    ) -> None:
        mock_fetch_run_status.return_value = run_state(
            status="error",
            failure_reason="timeout",
            metadata={"group_id": 1},
        )

        AutofixOnCompletionHook.execute(self.organization, 123)

        mock_send_webhook.assert_not_called()
        mock_continue_pipeline.assert_not_called()

    @patch(
        "sentry.seer.autofix.on_completion_hook.AutofixOnCompletionHook._maybe_continue_pipeline"
    )
    @patch("sentry.seer.autofix.on_completion_hook.AutofixOnCompletionHook._send_step_webhook")
    @patch("sentry.seer.autofix.on_completion_hook.fetch_run_status")
    def test_unclassified_error_still_skips_success_path(
        self,
        mock_fetch_run_status: MagicMock,
        mock_send_webhook: MagicMock,
        mock_continue_pipeline: MagicMock,
    ) -> None:
        mock_fetch_run_status.return_value = run_state(
            status="error",
            metadata={"group_id": 1},
        )

        AutofixOnCompletionHook.execute(self.organization, 123)

        mock_send_webhook.assert_not_called()
        mock_continue_pipeline.assert_not_called()


REACT_PATH = "sentry.seer.autofix.pr_iteration.completion_reactions"


class TestMaybeReactToCompletedIteration(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.repo = self.create_repo(
            project=self.project,
            provider="integrations:github",
            external_id="123",
            name="owner/repo",
        )
        self.seer_run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)

    def _seed(
        self, source: PrCommentSource, reaction: str = "eyes", *, turn_failed: bool = False
    ) -> None:
        external_id = feedback_id(source)
        assert external_id is not None
        SeerRunFeedbackReaction.objects.create(
            seer_run=self.seer_run,
            source_type=source.type,
            external_id=external_id,
            reaction=reaction,
            reaction_id=None if source.type == "github-pr-review-body" else f"r{external_id}",
            turn_failed=turn_failed,
        )

    def _feedback_metadata(self, sources: list[PrCommentSource]) -> dict[str, str]:
        return {
            "step": AutofixStep.PR_ITERATION.value,
            "iteration_index": "0",
            "feedback": serialize_feedback([Feedback(source=s) for s in sources]),
        }

    def _synced_pr_iteration_block(
        self,
        sources: list[PrCommentSource],
        repo_name: str = "owner/repo",
        commit_sha: str = "synced-sha",
    ) -> MemoryBlock:
        return MemoryBlock(
            id="block-pr-iteration",
            message=Message(
                role="assistant",
                content="message pr iteration",
                metadata=self._feedback_metadata(sources),
            ),
            timestamp="2026-02-10T00:00:00Z",
            merged_file_patches=[
                AgentFilePatch(
                    repo_name=repo_name,
                    diff="diff --git a/test.py b/test.py",
                    patch=FilePatch(path="test.py", type="M", added=2, removed=1),
                )
            ],
            pr_commit_shas={repo_name: commit_sha},
        )

    def _top_level_source(self, comment_id: int = 111) -> GithubPrCommentFeedbackSource:
        return GithubPrCommentFeedbackSource(
            comment=GithubIssueComment(id=comment_id, body="@sentry fix it"),
            repo_name="owner/repo",
        )

    def _review_source(
        self, comment_id: int = 222, unique_id: str | None = "PRRC_222"
    ) -> GithubPrReviewCommentFeedbackSource:
        return GithubPrReviewCommentFeedbackSource(
            comment=GithubPullRequestReviewComment(
                id=comment_id, body="inline feedback", unique_id=unique_id
            ),
        )

    def _review_body_source(self) -> GithubPrReviewBodyFeedbackSource:
        return GithubPrReviewBodyFeedbackSource(review_id=333, body="please rename this")

    def _state_with(
        self,
        sources: list[PrCommentSource],
        *,
        status: Literal["processing", "completed", "error", "awaiting_user_input"] = "completed",
        commit_sha: str = "synced-sha",
        repo_pr_states: dict[str, RepoPRState] | None = None,
    ) -> SeerRunState:
        state = run_state(blocks=[self._synced_pr_iteration_block(sources, commit_sha=commit_sha)])
        state.status = status
        for source in sources:
            if feedback_id(source) is not None:
                self._seed(source)
        state.repo_pr_states = (
            repo_pr_states
            if repo_pr_states is not None
            else {
                "owner/repo": RepoPRState(
                    repo_name="owner/repo", pr_number=7, commit_sha=commit_sha
                )
            }
        )
        return state

    def _run(self, state: SeerRunState) -> None:
        react_to_completed_iteration(self.organization, 123, state)

    def _reaction_outcomes(self, mock_incr: MagicMock) -> list[str]:
        return [
            call.kwargs["tags"]["outcome"]
            for call in mock_incr.call_args_list
            if call.args[0] == "autofix.on_completion_hook.completion_reaction"
        ]

    @patch(f"{REACT_PATH}.make_scm")
    @patch(f"{REACT_PATH}._add_comment_reaction", return_value="r-new")
    def test_reacts_hooray_on_top_level_and_review_comments(
        self, mock_react: MagicMock, mock_make_scm: MagicMock
    ) -> None:
        scm = MagicMock()
        mock_make_scm.return_value = scm
        state = self._state_with([self._top_level_source(111), self._review_source(222)])

        self._run(state)

        reacted = {
            call.kwargs["comment_id"]: call.kwargs["source_type"]
            for call in mock_react.call_args_list
        }
        assert reacted == {111: "github-pr-comment", 222: "github-pr-review-comment"}
        for call in mock_react.call_args_list:
            assert call.args[0] is scm
            assert call.kwargs["reaction"] == "hooray"
            assert call.kwargs["pr_number"] == 7

    @patch(f"{REACT_PATH}.make_scm")
    @patch(f"{REACT_PATH}._add_comment_reaction", return_value="r-new")
    def test_noop_on_error_status(self, mock_react: MagicMock, mock_make_scm: MagicMock) -> None:
        state = self._state_with([self._top_level_source(), self._review_source()], status="error")
        self._run(state)
        mock_react.assert_not_called()

    @patch(f"{HOOK_PATH}.AutofixOnCompletionHook._maybe_continue_pipeline")
    @patch(f"{HOOK_PATH}.AutofixOnCompletionHook._send_step_webhook")
    @patch(f"{HOOK_PATH}.fetch_run_status")
    @patch(f"{HOOK_PATH}.react_to_completed_iteration")
    def test_noop_when_step_not_pr_iteration(
        self,
        mock_react: MagicMock,
        mock_fetch_run_status: MagicMock,
        mock_send_webhook: MagicMock,
        mock_continue_pipeline: MagicMock,
    ) -> None:
        group = self.create_group(project=self.project)
        mock_fetch_run_status.return_value = run_state(
            blocks=[solution_memory_block()], metadata={"group_id": group.id}
        )
        AutofixOnCompletionHook.execute(self.organization, 123)
        mock_react.assert_not_called()

    @patch(f"{REACT_PATH}.make_scm")
    @patch(f"{REACT_PATH}._add_comment_reaction", return_value="r-new")
    def test_noop_when_not_synced(self, mock_react: MagicMock, mock_make_scm: MagicMock) -> None:
        # PR commit sha differs from the pushed state, so changes aren't synced yet.
        state = self._state_with(
            [self._top_level_source()],
            commit_sha="new-sha",
            repo_pr_states={
                "owner/repo": RepoPRState(repo_name="owner/repo", pr_number=7, commit_sha="old-sha")
            },
        )
        self._run(state)
        mock_react.assert_not_called()

    @patch(f"{REACT_PATH}.make_scm")
    @patch(f"{REACT_PATH}._add_comment_reaction", return_value="r-new")
    def test_multi_repo_skips_source_without_repo_name(
        self, mock_react: MagicMock, mock_make_scm: MagicMock
    ) -> None:
        scm = MagicMock()
        mock_make_scm.return_value = scm
        legacy_source = GithubPrCommentFeedbackSource(
            comment=GithubIssueComment(id=111, body="@sentry fix it"),
        )
        assert legacy_source.repo_name is None
        state = run_state(
            blocks=[self._synced_pr_iteration_block([legacy_source, self._top_level_source(333)])]
        )
        state.repo_pr_states = {
            "owner/repo": RepoPRState(repo_name="owner/repo", pr_number=7, commit_sha="synced-sha"),
            "owner/other": RepoPRState(
                repo_name="owner/other", pr_number=9, commit_sha="other-sha"
            ),
        }
        self._seed(self._top_level_source(333))

        self._run(state)

        # Only the source that carries repo_name is reacted on; the legacy one is
        # skipped rather than reacted on the wrong repo.
        assert mock_react.call_count == 1
        assert mock_react.call_args.kwargs["comment_id"] == 333
        assert mock_react.call_args.kwargs["source_type"] == "github-pr-comment"

    @patch(f"{REACT_PATH}.make_scm")
    @patch(f"{REACT_PATH}._add_comment_reaction", return_value="r-new")
    def test_skips_reaction_when_pr_number_missing(
        self, mock_react: MagicMock, mock_make_scm: MagicMock
    ) -> None:
        # A repo can be synced without a pr_number (e.g. after a repo rename).
        # Reacting with an invalid ``0`` would just fail and capture noise, so
        # the source is skipped instead.
        scm = MagicMock()
        mock_make_scm.return_value = scm
        state = self._state_with(
            [self._top_level_source()],
            repo_pr_states={
                "owner/repo": RepoPRState(
                    repo_name="owner/repo", pr_number=None, commit_sha="synced-sha"
                )
            },
        )

        self._run(state)

        mock_react.assert_not_called()

    @patch(f"{REACT_PATH}.make_scm")
    @patch(f"{REACT_PATH}._add_comment_reaction", return_value="r-new")
    def test_skips_reaction_when_repo_name_ambiguous(
        self, mock_react: MagicMock, mock_make_scm: MagicMock
    ) -> None:
        # The same slug can exist under multiple providers in one org; rather than
        # guess and react on the wrong repo, the source is skipped.
        self.create_repo(
            project=self.project,
            provider="integrations:gitlab",
            external_id="456",
            name="owner/repo",
        )
        state = self._state_with([self._top_level_source(), self._review_source()])

        self._run(state)

        mock_make_scm.assert_not_called()
        mock_react.assert_not_called()

    @patch(f"{REACT_PATH}.is_github_rate_limit_sensitive", return_value=False)
    @patch(f"{REACT_PATH}._delete_comment_reaction")
    @patch(f"{REACT_PATH}.make_scm")
    @patch(f"{REACT_PATH}._add_comment_reaction", return_value="r-new")
    def test_deletes_own_eyes_on_both_comment_types(
        self,
        mock_react: MagicMock,
        mock_make_scm: MagicMock,
        mock_delete_eyes: MagicMock,
        mock_sensitive: MagicMock,
    ) -> None:
        scm = MagicMock()
        mock_make_scm.return_value = scm
        state = self._state_with([self._top_level_source(111), self._review_source(222)])

        self._run(state)

        # :eyes: removed from both comment types, each via its own namespace.
        assert {
            (call.kwargs["comment_id"], call.kwargs["source_type"], call.kwargs["reaction_id"])
            for call in mock_delete_eyes.call_args_list
        } == {(111, "github-pr-comment", "r111"), (222, "github-pr-review-comment", "r222")}
        for call in mock_delete_eyes.call_args_list:
            assert call.args[0] is scm
            assert call.kwargs["pr_number"] == 7

    @patch(f"{REACT_PATH}.is_github_rate_limit_sensitive", return_value=True)
    @patch(f"{REACT_PATH}._delete_own_review_reactions")
    @patch(f"{REACT_PATH}._delete_comment_reaction")
    @patch(f"{REACT_PATH}._add_review_reaction")
    @patch(f"{REACT_PATH}.make_scm")
    @patch(f"{REACT_PATH}._add_comment_reaction", return_value="r-new")
    def test_only_adds_hooray_for_rate_limit_sensitive_org(
        self,
        mock_react: MagicMock,
        mock_make_scm: MagicMock,
        mock_review_react: MagicMock,
        mock_delete: MagicMock,
        mock_review_delete: MagicMock,
        mock_sensitive: MagicMock,
    ) -> None:
        scm = MagicMock()
        mock_make_scm.return_value = scm
        state = self._state_with(
            [self._top_level_source(111), self._review_source(222), self._review_body_source()]
        )
        rows_before = list(
            SeerRunFeedbackReaction.objects.order_by("id").values_list("reaction", "reaction_id")
        )

        self._run(state)

        assert {
            (call.kwargs["comment_id"], call.kwargs["reaction"])
            for call in mock_react.call_args_list
        } == {(111, "hooray"), (222, "hooray")}
        mock_review_react.assert_called_once_with(
            scm, pr_number=7, review_id=333, reaction="hooray"
        )
        # Nothing is removed or recorded: that costs the extra GitHub calls these orgs skip.
        mock_delete.assert_not_called()
        mock_review_delete.assert_not_called()
        assert rows_before == list(
            SeerRunFeedbackReaction.objects.order_by("id").values_list("reaction", "reaction_id")
        )

    @patch(f"{REACT_PATH}.metrics.incr")
    @patch(f"{REACT_PATH}.is_github_rate_limit_sensitive", return_value=True)
    @patch(f"{REACT_PATH}._add_review_reaction")
    @patch(f"{REACT_PATH}.make_scm")
    @patch(f"{REACT_PATH}._add_comment_reaction", return_value="r-new")
    def test_rate_limit_sensitive_org_skips_review_feedback_when_its_repo_made_no_changes(
        self,
        mock_react: MagicMock,
        mock_make_scm: MagicMock,
        mock_review_react: MagicMock,
        mock_sensitive: MagicMock,
        mock_incr: MagicMock,
    ) -> None:
        state = self._state_with(
            [self._top_level_source(111), self._review_source(222), self._review_body_source()]
        )
        state.blocks[0].merged_file_patches = []

        self._run(state)

        assert [call.kwargs["comment_id"] for call in mock_react.call_args_list] == [111]
        mock_review_react.assert_not_called()
        assert sorted(self._reaction_outcomes(mock_incr)) == [
            "react_skipped_no_changes",
            "react_skipped_no_changes",
            "reacted",
        ]

    @patch(f"{REACT_PATH}.is_github_rate_limit_sensitive", return_value=True)
    @patch(f"{REACT_PATH}.make_scm")
    @patch(f"{REACT_PATH}._add_comment_reaction", return_value="r-new")
    def test_rate_limit_sensitive_org_gets_no_confused_when_credits_stop_the_turn(
        self, mock_react: MagicMock, mock_make_scm: MagicMock, mock_sensitive: MagicMock
    ) -> None:
        state = self._state_with([self._top_level_source(111)], status="error")
        state.failure_reason = OUT_OF_CREDITS
        mark_out_of_credits(run_id=123, organization_id=self.organization.id)

        self._run(state)

        mock_react.assert_not_called()

    @patch(f"{HOOK_PATH}.react_to_completed_iteration", side_effect=Exception("boom"))
    def test_hook_survives_a_reaction_error(self, mock_react: MagicMock) -> None:
        state = self._state_with([self._top_level_source(111)])

        AutofixOnCompletionHook._react_to_completed_iteration(self.organization, 123, state)

        mock_react.assert_called_once()

    @patch(f"{REACT_PATH}.is_github_rate_limit_sensitive", return_value=False)
    @patch(f"{REACT_PATH}._delete_own_review_reactions")
    @patch(f"{REACT_PATH}._add_review_reaction")
    @patch(f"{REACT_PATH}.make_scm")
    @patch(f"{REACT_PATH}._add_comment_reaction", return_value="r-new")
    def test_reacts_hooray_on_review_body(
        self,
        mock_react: MagicMock,
        mock_make_scm: MagicMock,
        mock_review_react: MagicMock,
        mock_delete_eyes: MagicMock,
        mock_sensitive: MagicMock,
    ) -> None:
        scm = MagicMock()
        mock_make_scm.return_value = scm
        state = self._state_with([self._review_body_source()])

        self._run(state)

        mock_review_react.assert_called_once_with(
            scm, pr_number=7, review_id=333, reaction="hooray"
        )
        mock_delete_eyes.assert_called_once_with(
            scm, pr_number=7, review_id=333, reactions=("eyes",)
        )
        mock_react.assert_not_called()

    @patch(f"{REACT_PATH}.metrics.incr")
    @patch(f"{REACT_PATH}.is_github_rate_limit_sensitive", return_value=False)
    @patch(f"{REACT_PATH}._delete_own_review_reactions")
    @patch(f"{REACT_PATH}._add_review_reaction")
    @patch(f"{REACT_PATH}.make_scm")
    def test_reacts_to_review_body_when_its_repo_made_no_changes(
        self,
        mock_make_scm: MagicMock,
        mock_review_react: MagicMock,
        mock_delete_eyes: MagicMock,
        mock_sensitive: MagicMock,
        mock_incr: MagicMock,
    ) -> None:
        scm = MagicMock()
        mock_make_scm.return_value = scm
        state = self._state_with([self._review_body_source()])
        state.blocks[0].merged_file_patches = []

        self._run(state)

        mock_review_react.assert_called_once_with(
            scm, pr_number=7, review_id=333, reaction="hooray"
        )
        assert self._reaction_outcomes(mock_incr) == ["reacted"]
        mock_delete_eyes.assert_called_once_with(
            scm, pr_number=7, review_id=333, reactions=("eyes",)
        )

    @patch(f"{REACT_PATH}._add_review_reaction")
    @patch(f"{REACT_PATH}.make_scm")
    def test_skips_review_body_without_review_id(
        self, mock_make_scm: MagicMock, mock_review_react: MagicMock
    ) -> None:
        state = self._state_with([GithubPrReviewBodyFeedbackSource(body="no id")])

        self._run(state)

        mock_review_react.assert_not_called()

    @patch(f"{REACT_PATH}.metrics.incr")
    @patch(f"{REACT_PATH}.is_github_rate_limit_sensitive", return_value=False)
    @patch(f"{REACT_PATH}._delete_comment_reaction")
    @patch(f"{REACT_PATH}.make_scm")
    @patch(f"{REACT_PATH}._add_comment_reaction", return_value="r-new")
    def test_reacts_to_review_comment_when_its_repo_made_no_changes(
        self,
        mock_react: MagicMock,
        mock_make_scm: MagicMock,
        mock_delete_eyes: MagicMock,
        mock_sensitive: MagicMock,
        mock_incr: MagicMock,
    ) -> None:
        # Every comment the iteration handled gets :tada:, whichever repo it pushed to.
        state = self._state_with([self._top_level_source(111), self._review_source(222)])
        state.blocks[0].merged_file_patches = []

        self._run(state)

        assert {call.kwargs["comment_id"] for call in mock_react.call_args_list} == {111, 222}
        assert self._reaction_outcomes(mock_incr) == ["reacted", "reacted"]
        assert {call.kwargs["comment_id"] for call in mock_delete_eyes.call_args_list} == {
            111,
            222,
        }

    @patch(f"{REACT_PATH}.make_scm")
    @patch(f"{REACT_PATH}._add_comment_reaction", return_value="r-new")
    def test_skips_review_reaction_when_repo_ambiguous_multi_repo(
        self, mock_react: MagicMock, mock_make_scm: MagicMock
    ) -> None:
        # Review-comment sources don't carry ``repo_name``; with more than one repo
        # in the run their repo can't be inferred, so the reaction is skipped.
        scm = MagicMock()
        mock_make_scm.return_value = scm
        state = run_state(blocks=[self._synced_pr_iteration_block([self._review_source(222)])])
        state.repo_pr_states = {
            "owner/repo": RepoPRState(repo_name="owner/repo", pr_number=7, commit_sha="synced-sha"),
            "owner/other": RepoPRState(
                repo_name="owner/other", pr_number=9, commit_sha="other-sha"
            ),
        }

        self._run(state)

        mock_react.assert_not_called()

    def _mark_out_of_credits(self, stranded_action: StrandedAction | None = None) -> None:
        mark_out_of_credits(
            run_id=123, organization_id=self.organization.id, stranded_action=stranded_action
        )

    @patch(f"{REACT_PATH}.is_github_rate_limit_sensitive", return_value=False)
    @patch(f"{REACT_PATH}._delete_comment_reaction")
    @patch(f"{REACT_PATH}.make_scm")
    @patch(f"{REACT_PATH}._add_comment_reaction", return_value="r-new")
    def test_swaps_eyes_for_confused_when_credits_stop_the_turn(
        self,
        mock_react: MagicMock,
        mock_make_scm: MagicMock,
        mock_delete: MagicMock,
        mock_sensitive: MagicMock,
    ) -> None:
        scm = MagicMock()
        mock_make_scm.return_value = scm
        self._mark_out_of_credits()
        state = self._state_with([self._top_level_source(111), self._review_source(222)])
        state.status = "error"
        state.failure_reason = "out_of_credits"

        self._run(state)

        assert {
            call.kwargs["comment_id"]: call.kwargs["reaction"] for call in mock_react.call_args_list
        } == {111: "confused", 222: "confused"}
        assert {
            call.kwargs["comment_id"]: call.kwargs["reaction_id"]
            for call in mock_delete.call_args_list
        } == {111: "r111", 222: "r222"}

    @patch(f"{REACT_PATH}.is_github_rate_limit_sensitive", return_value=False)
    @patch(f"{REACT_PATH}._delete_own_review_reactions")
    @patch(f"{REACT_PATH}._add_review_reaction")
    @patch(f"{REACT_PATH}.make_scm")
    def test_swaps_eyes_for_confused_on_a_review_body_when_credits_refuse_the_push(
        self,
        mock_make_scm: MagicMock,
        mock_review_react: MagicMock,
        mock_delete: MagicMock,
        mock_sensitive: MagicMock,
    ) -> None:
        scm = MagicMock()
        mock_make_scm.return_value = scm
        self._mark_out_of_credits(StrandedAction.PUSH)
        # The changes never reached the PR.
        state = self._state_with(
            [self._review_body_source()],
            commit_sha="new-sha",
            repo_pr_states={
                "owner/repo": RepoPRState(repo_name="owner/repo", pr_number=7, commit_sha="old-sha")
            },
        )

        self._run(state)

        mock_review_react.assert_called_once_with(
            scm, pr_number=7, review_id=333, reaction="confused"
        )
        mock_delete.assert_called_once_with(scm, pr_number=7, review_id=333, reactions=("eyes",))

    @patch(f"{REACT_PATH}.metrics.incr")
    @patch(f"{REACT_PATH}.make_scm")
    @patch(f"{REACT_PATH}._add_comment_reaction", return_value="r-new")
    def test_no_reaction_when_a_turn_errors_for_another_reason(
        self, mock_react: MagicMock, mock_make_scm: MagicMock, mock_incr: MagicMock
    ) -> None:
        self._mark_out_of_credits()
        state = self._state_with([self._top_level_source()], status="error")
        state.failure_reason = "agent_crashed"

        self._run(state)

        mock_react.assert_not_called()
        assert self._reaction_outcomes(mock_incr) == []

    @patch(f"{REACT_PATH}.make_scm")
    @patch(f"{REACT_PATH}._add_comment_reaction", return_value="r-new")
    def test_hooray_on_earlier_feedback_still_waiting(
        self, mock_react: MagicMock, mock_make_scm: MagicMock
    ) -> None:
        # Credits stopped 999's turn, so this one finished it; 888's pushed. 111's iteration
        # pushes now.
        state = self._state_with([self._top_level_source(111)])
        state.blocks = [
            self._synced_pr_iteration_block([self._top_level_source(888)]),
            self._synced_pr_iteration_block([self._top_level_source(999)]),
            *state.blocks,
        ]
        self._seed(self._top_level_source(888), "hooray")
        self._seed(self._top_level_source(999), "confused")

        self._run(state)

        assert {call.kwargs["comment_id"] for call in mock_react.call_args_list} == {111, 999}

    @patch(f"{REACT_PATH}.make_scm")
    @patch(f"{REACT_PATH}._add_comment_reaction", return_value="r-new")
    def test_no_hooray_on_earlier_feedback_whose_turn_failed(
        self, mock_react: MagicMock, mock_make_scm: MagicMock
    ) -> None:
        # 777's turn failed, so nothing made its changes. Credits stopped 999's, so a later
        # turn finished it. 111's iteration pushes now.
        state = self._state_with([self._top_level_source(111)])
        state.blocks = [
            self._synced_pr_iteration_block([self._top_level_source(777)]),
            self._synced_pr_iteration_block([self._top_level_source(999)]),
            *state.blocks,
        ]
        self._seed(self._top_level_source(777), "eyes", turn_failed=True)
        self._seed(self._top_level_source(999), "confused")

        self._run(state)

        assert [call.kwargs["comment_id"] for call in mock_react.call_args_list] == [111, 999]

    @patch(f"{REACT_PATH}.make_scm")
    @patch(f"{REACT_PATH}._add_comment_reaction", return_value="r-new")
    def test_a_failed_turn_marks_its_feedback(
        self, mock_react: MagicMock, mock_make_scm: MagicMock
    ) -> None:
        state = self._state_with([self._top_level_source(111)], status="error")
        state.failure_reason = "agent_crashed"

        self._run(state)

        mock_react.assert_not_called()
        assert SeerRunFeedbackReaction.objects.get(external_id=111).turn_failed

    @patch(f"{REACT_PATH}.make_scm")
    @patch(f"{REACT_PATH}._add_comment_reaction", return_value="r-new")
    def test_a_turn_credits_stopped_leaves_its_feedback_unmarked(
        self, mock_react: MagicMock, mock_make_scm: MagicMock
    ) -> None:
        state = self._state_with([self._top_level_source(111)], status="error")
        state.failure_reason = "out_of_credits"

        self._run(state)

        assert not SeerRunFeedbackReaction.objects.get(external_id=111).turn_failed

    @patch(f"{REACT_PATH}.make_scm")
    @patch(f"{REACT_PATH}._add_comment_reaction", return_value="r-new")
    def test_a_finished_turn_leaves_its_feedback_unmarked(
        self, mock_react: MagicMock, mock_make_scm: MagicMock
    ) -> None:
        state = self._state_with([self._top_level_source(111)])

        self._run(state)

        assert not SeerRunFeedbackReaction.objects.get(external_id=111).turn_failed

    @patch(f"{REACT_PATH}.make_scm")
    @patch(f"{REACT_PATH}._add_comment_reaction", return_value="r-new")
    def test_hooray_on_earlier_feedback_when_ui_feedback_finishes_the_work(
        self, mock_react: MagicMock, mock_make_scm: MagicMock
    ) -> None:
        state = self._state_with([])
        state.blocks[0].message.metadata = {
            **self._feedback_metadata([]),
            "feedback": serialize_feedback(
                [Feedback(source=UserUIFeedbackSource(user_id=1, user_feedback="x"))]
            ),
        }
        state.blocks = [
            self._synced_pr_iteration_block([self._top_level_source(999)]),
            *state.blocks,
        ]
        self._seed(self._top_level_source(999), "eyes")

        self._run(state)

        assert [
            (call.kwargs["comment_id"], call.kwargs["reaction"])
            for call in mock_react.call_args_list
        ] == [(999, "hooray")]


class TestAutofixOnCompletionHookMilestones(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.organization = self.create_organization()
        self.project = self.create_project(organization=self.organization)
        self.group = self.create_group(project=self.project)
        self.run_id = 123
        self.seer_run = self.create_seer_run(
            organization=self.organization, seer_run_state_id=self.run_id
        )

    def _recorded_milestones(self) -> set[str]:
        return set(
            SeerRunMilestone.objects.filter(seer_run=self.seer_run).values_list(
                "milestone", flat=True
            )
        )

    def _run_hook(self, state: SeerRunState) -> None:
        AutofixOnCompletionHook._send_step_webhook(
            self.organization, self.run_id, state, self.group
        )

    @patch("sentry.seer.autofix.on_completion_hook.broadcast_webhooks_for_organization.delay")
    def test_reconciles_milestones_from_state(self, mock_broadcast: MagicMock) -> None:
        # The hook wires state through to reconcile_milestones; firing twice on the
        # same state is idempotent, matching webhook redelivery.
        state = run_state(
            blocks=[
                root_cause_memory_block(),
                solution_memory_block(),
                code_changes_memory_block(),
            ]
        )
        self._run_hook(state)
        self._run_hook(state)
        assert self._recorded_milestones() == {
            SeerRunMilestoneType.ROOT_CAUSE,
            SeerRunMilestoneType.SOLUTION,
            SeerRunMilestoneType.CODE_CHANGES,
        }
        assert SeerRunMilestone.objects.filter(seer_run=self.seer_run).count() == 3

    @patch("sentry.seer.autofix.on_completion_hook.broadcast_webhooks_for_organization.delay")
    def test_skips_reconcile_when_no_step_completed(self, mock_broadcast: MagicMock) -> None:
        # A block with a reached artifact but no step metadata would derive
        # ROOT_CAUSE, but the hook returns before reconcile when no step matches.
        block = MemoryBlock(
            id="b",
            message=Message(role="assistant", content="c"),
            timestamp="2026-02-10T00:00:00Z",
            artifacts=[Artifact(key="root_cause", data={}, reason="explorer")],
        )
        self._run_hook(run_state(blocks=[block]))
        assert self._recorded_milestones() == set()


class TestSingleRunRootCause(TestCase):
    def test_is_single_run_follows_the_latest_turns_feature(self) -> None:
        assert is_single_run(run_state(blocks=[], metadata={"feature_id": SINGLE_RUN_FEATURE_ID}))
        assert not is_single_run(run_state(blocks=[], metadata={"feature_id": FEATURE_ID}))

    def test_single_run_root_cause_payload_maps_fields(self) -> None:
        state = run_state(blocks=[single_run_memory_block({"headline": "H", "cause": "C"})])

        assert single_run_root_cause_payload(state) == {
            "headline": "H",
            "cause": "C",
            "one_line_description": "H",
            "five_whys": [],
            "reproduction_steps": [],
        }
        assert single_run_root_cause_payload(run_state(blocks=[single_run_memory_block()])) is None

    def test_reconcile_milestones_reads_single_run_root_cause(self) -> None:
        seer_run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        state = run_state(blocks=[single_run_memory_block({"headline": "H", "cause": "C"})])

        reconcile_milestones(seer_run, state)

        milestone = SeerRunMilestone.objects.get(
            seer_run=seer_run, milestone=SeerRunMilestoneType.ROOT_CAUSE
        )
        assert milestone.extras == {
            "root_cause_artifact": {"one_line_description": "C", "headline": "H"}
        }


class TestCompletionMode(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.group = self.create_group(project=self.project)

    @patch("sentry.seer.autofix.analytics.analytics.record")
    @patch(f"{HOOK_PATH}.metrics.incr")
    @patch(f"{HOOK_PATH}.broadcast_webhooks_for_organization.delay")
    def test_step_completion_tags_mode_steps(
        self, mock_broadcast: MagicMock, mock_metrics: MagicMock, mock_analytics: MagicMock
    ) -> None:
        AutofixOnCompletionHook._send_step_webhook(
            self.organization, 123, run_state(blocks=[root_cause_memory_block()]), self.group
        )

        (complete_call,) = [
            c for c in mock_metrics.call_args_list if c.args[0] == "autofix.explorer.complete"
        ]
        assert complete_call.kwargs["tags"]["mode"] == "steps"
        (event,) = [
            c.args[0]
            for c in mock_analytics.call_args_list
            if c.args[0].type == "ai.autofix.root_cause.completed"
        ]
        assert event.mode == "steps"

    @patch("sentry.seer.autofix.analytics.analytics.record")
    @patch(f"{HOOK_PATH}.metrics.incr")
    @patch(f"{HOOK_PATH}.broadcast_webhooks_for_organization.delay")
    def test_announce_tags_mode_single_run(
        self, mock_broadcast: MagicMock, mock_metrics: MagicMock, mock_analytics: MagicMock
    ) -> None:
        AutofixOnCompletionHook._announce(
            organization=self.organization,
            run_id=123,
            state=run_state(blocks=[root_cause_memory_block()]),
            group=self.group,
            seer_run=None,
            action_type=SeerActionType.ROOT_CAUSE_COMPLETED,
            payload={"run_id": 123, "group_id": self.group.id},
            step=AutofixStep.ROOT_CAUSE,
            referrer=None,
            actor_user_id=None,
            mode="single_run",
        )

        (complete_call,) = [
            c for c in mock_metrics.call_args_list if c.args[0] == "autofix.explorer.complete"
        ]
        assert complete_call.kwargs["tags"]["mode"] == "single_run"
        (event,) = [
            c.args[0]
            for c in mock_analytics.call_args_list
            if c.args[0].type == "ai.autofix.root_cause.completed"
        ]
        assert event.mode == "single_run"


_ROOT_CAUSE = {"headline": "H", "cause": "C"}
_HANDOFF_ROOT_CAUSE = {**_ROOT_CAUSE, "relevant_repos": ["owner/repo"]}


def _created_pr() -> dict[str, RepoPRState]:
    return {
        "test-repo": RepoPRState(
            repo_name="test-repo",
            pr_id=77,
            pr_number=7,
            pr_url="https://example.com/pull/7",
            pr_creation_status="completed",
        )
    }


class TestSingleRunCompletion(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.group = self.create_group(project=self.project)
        self.seer_run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)

    def _state(self, block: MemoryBlock, **kwargs: Any) -> SeerRunState:
        return run_state(
            blocks=[block],
            metadata={"group_id": self.group.id, "feature_id": SINGLE_RUN_FEATURE_ID},
            **kwargs,
        )

    def _execute(self, state: SeerRunState) -> dict[str, MagicMock]:
        with (
            patch(f"{HOOK_PATH}.fetch_run_status", return_value=state),
            patch(f"{HOOK_PATH}.broadcast_webhooks_for_organization.delay") as broadcast,
            patch(f"{HOOK_PATH}.process_autofix_updates.apply_async") as updates,
            patch(f"{HOOK_PATH}.SeerAutofixOperator.has_access", return_value=True),
            patch(f"{HOOK_PATH}.emit_pr_ready_for_review") as ready,
            patch(f"{HOOK_PATH}.trigger_autofix_agent") as trigger,
            patch(f"{HOOK_PATH}.trigger_push_changes") as push,
            patch(f"{HOOK_PATH}.metrics.incr") as metrics_incr,
        ):
            AutofixOnCompletionHook.execute(self.organization, 123)
        return {
            "broadcast": broadcast,
            "updates": updates,
            "ready": ready,
            "trigger": trigger,
            "push": push,
            "metrics": metrics_incr,
        }

    @staticmethod
    def _events(mocks: dict[str, MagicMock]) -> list[str]:
        return [c.kwargs["event_name"] for c in mocks["broadcast"].call_args_list]

    def test_root_cause_only_announces_root_cause(self) -> None:
        mocks = self._execute(self._state(single_run_memory_block(_ROOT_CAUSE)))

        assert self._events(mocks) == ["root_cause_completed"]
        payload = mocks["broadcast"].call_args.kwargs["payload"]
        assert payload["root_cause"]["headline"] == "H"
        assert payload["root_cause"]["cause"] == "C"
        assert payload["root_cause"]["one_line_description"] == "H"
        assert Activity.objects.filter(
            group=self.group, type=ActivityType.SEER_RCA_COMPLETED.value
        ).exists()
        mocks["trigger"].assert_not_called()
        mocks["push"].assert_not_called()

    def test_pr_announces_all_three_and_ready_for_review(self) -> None:
        state = self._state(single_run_memory_block(_ROOT_CAUSE, with_code=True))
        state.repo_pr_states = _created_pr()

        mocks = self._execute(state)

        assert self._events(mocks) == ["root_cause_completed", "coding_completed", "pr_created"]
        mocks["ready"].assert_called_once()
        mocks["push"].assert_not_called()

    def test_pr_sends_one_combined_entrypoint_update(self) -> None:
        state = self._state(single_run_memory_block(_ROOT_CAUSE, with_code=True))
        state.repo_pr_states = _created_pr()

        mocks = self._execute(state)

        (call,) = mocks["updates"].call_args_list
        kwargs = call.kwargs["kwargs"]
        assert kwargs["event_type"] == SentryAppEventType.SEER_PR_CREATED
        assert [s["event_type"] for s in kwargs["event_payload"]["earlier_stages"]] == [
            "seer.root_cause_completed",
            "seer.coding_completed",
        ]
        assert Activity.objects.filter(
            group=self.group, type=ActivityType.SEER_RCA_COMPLETED.value
        ).exists()
        assert Activity.objects.filter(
            group=self.group, type=ActivityType.SEER_CODING_COMPLETED.value
        ).exists()
        for c in mocks["broadcast"].call_args_list:
            assert "earlier_stages" not in c.kwargs["payload"]

    def test_failed_pr_sends_one_failure_with_earlier_stages(self) -> None:
        state = self._state(single_run_memory_block(_ROOT_CAUSE, with_code=True))
        state.repo_pr_states = {
            "test-repo": RepoPRState(repo_name="test-repo", pr_creation_status="error")
        }

        mocks = self._execute(state)

        (call,) = mocks["updates"].call_args_list
        kwargs = call.kwargs["kwargs"]
        assert kwargs["event_type"] == SentryAppEventType.SEER_ERRORED
        assert [s["event_type"] for s in kwargs["event_payload"]["earlier_stages"]] == [
            "seer.root_cause_completed",
            "seer.coding_completed",
        ]

    def test_draft_pr_is_not_marked_ready(self) -> None:
        state = self._state(single_run_memory_block(_ROOT_CAUSE, with_code=True))
        state.repo_pr_states = _created_pr()

        with self.feature(REVIEW_REQUEST_FLAG):
            mocks = self._execute(state)

        mocks["ready"].assert_not_called()

    def test_second_execute_announces_nothing_new(self) -> None:
        state = self._state(single_run_memory_block(_ROOT_CAUSE, with_code=True))

        self._execute(state)
        mocks = self._execute(state)

        assert self._events(mocks) == []
        mocks["updates"].assert_not_called()

    def test_pr_after_first_completion_announces_only_pr(self) -> None:
        state = self._state(single_run_memory_block(_ROOT_CAUSE, with_code=True))
        self._execute(state)
        state.repo_pr_states = _created_pr()

        mocks = self._execute(state)

        assert self._events(mocks) == ["pr_created"]

    def test_changed_root_cause_is_announced_again(self) -> None:
        self._execute(self._state(single_run_memory_block(_ROOT_CAUSE)))

        mocks = self._execute(self._state(single_run_memory_block({**_ROOT_CAUSE, "cause": "C2"})))

        assert self._events(mocks) == ["root_cause_completed"]
        payload = mocks["broadcast"].call_args.kwargs["payload"]
        assert payload["root_cause"]["cause"] == "C2"

    def test_root_cause_announced_before_hashing_is_not_announced_again(self) -> None:
        SeerRun.objects.filter(id=self.seer_run.id).update(
            extras={SINGLE_RUN_ANNOUNCED_STAGES_KEY: ["root_cause"]}
        )

        mocks = self._execute(self._state(single_run_memory_block(_ROOT_CAUSE)))

        assert self._events(mocks) == []

    def test_pr_still_creating_or_failed_still_announces_earlier_stages(self) -> None:
        for status, ended in (("creating", []), ("error", ["errored"])):
            with self.subTest(status=status):
                SeerRun.objects.filter(id=self.seer_run.id).update(extras={})
                state = self._state(single_run_memory_block(_ROOT_CAUSE, with_code=True))
                state.repo_pr_states = {
                    "test-repo": RepoPRState(repo_name="test-repo", pr_creation_status=status)
                }

                mocks = self._execute(state)

                assert self._events(mocks) == ["root_cause_completed", "coding_completed", *ended]

    def test_failed_pr_is_sent_to_entrypoints_once(self) -> None:
        for error_code, reason in (
            ("out_of_credits", "out_of_credits"),
            (None, "pr_creation_failed"),
        ):
            with self.subTest(error_code=error_code):
                SeerRun.objects.filter(id=self.seer_run.id).update(extras={})
                state = self._state(single_run_memory_block(_ROOT_CAUSE, with_code=True))
                state.repo_pr_states = {
                    "test-repo": RepoPRState(
                        repo_name="test-repo",
                        pr_creation_status="error",
                        pr_creation_error_code=error_code,
                    )
                }

                failures = [
                    c.kwargs["kwargs"]["event_payload"]["failure_reason"]
                    for mocks in (self._execute(state), self._execute(state))
                    for c in mocks["updates"].call_args_list
                    if c.kwargs["kwargs"]["event_type"] == SentryAppEventType.SEER_ERRORED
                ]

                assert failures == [reason]

    def test_code_without_root_cause_announces_only_coding(self) -> None:
        mocks = self._execute(self._state(single_run_memory_block(with_code=True)))

        assert self._events(mocks) == ["coding_completed"]

    def test_nothing_saved_announces_nothing(self) -> None:
        mocks = self._execute(self._state(single_run_memory_block()))

        assert self._events(mocks) == []
        assert not Activity.objects.filter(group=self.group).exists()

    def test_awaiting_user_input_announces_reached_stages(self) -> None:
        mocks = self._execute(
            self._state(single_run_memory_block(_ROOT_CAUSE), status="awaiting_user_input")
        )

        assert self._events(mocks) == ["root_cause_completed"]

    def test_awaiting_user_input_with_nothing_saved_announces_nothing(self) -> None:
        mocks = self._execute(self._state(single_run_memory_block(), status="awaiting_user_input"))

        assert self._events(mocks) == []
        mocks["updates"].assert_not_called()

    def test_stop_is_sent_to_entrypoints_and_sentry_apps_once(self) -> None:
        stop = {"reason": "The API key expired.", "suggestion": "Rotate the key."}
        state = self._state(single_run_memory_block(stop=stop))

        mocks = self._execute(state)
        again = self._execute(state)

        assert self._events(mocks) == ["stopped"]
        assert mocks["broadcast"].call_args.kwargs["payload"] == {
            "run_id": 123,
            "sentry_run_id": str(self.seer_run.uuid),
            "group_id": self.group.id,
            "stop": stop,
        }
        (call,) = mocks["updates"].call_args_list
        assert call.kwargs["kwargs"]["event_type"] == SentryAppEventType.SEER_STOPPED
        assert call.kwargs["kwargs"]["event_payload"]["stop"] == stop
        assert self._events(again) == []
        again["updates"].assert_not_called()

    def test_stop_after_root_cause_sends_one_stop_with_earlier_stages(self) -> None:
        stop = {"reason": "R", "suggestion": "N"}
        mocks = self._execute(self._state(single_run_memory_block(_ROOT_CAUSE, stop=stop)))

        (call,) = mocks["updates"].call_args_list
        kwargs = call.kwargs["kwargs"]
        assert kwargs["event_type"] == SentryAppEventType.SEER_STOPPED
        assert [s["event_type"] for s in kwargs["event_payload"]["earlier_stages"]] == [
            "seer.root_cause_completed"
        ]
        for c in mocks["broadcast"].call_args_list:
            assert "earlier_stages" not in c.kwargs["payload"]

    def test_stop_is_not_sent_once_the_run_has_code_changes(self) -> None:
        stop = {"reason": "R", "suggestion": "N"}
        state = self._state(single_run_memory_block(_ROOT_CAUSE, with_code=True, stop=stop))

        mocks = self._execute(state)

        sent = [c.kwargs["kwargs"]["event_type"] for c in mocks["updates"].call_args_list]
        assert SentryAppEventType.SEER_STOPPED not in sent

    def _record_coding(self, enabled: bool) -> None:
        self.create_seer_agent_run(
            run=self.seer_run,
            source=SINGLE_RUN_FEATURE_ID,
            project=self.project,
            group=self.group,
            extras={SINGLE_RUN_ENABLE_CODING_KEY: enabled},
        )

    def test_coding_off_run_with_edits_does_not_announce_coding(self) -> None:
        self._record_coding(False)

        mocks = self._execute(self._state(single_run_memory_block(_ROOT_CAUSE, with_code=True)))

        assert self._events(mocks) == ["root_cause_completed"]
        assert not Activity.objects.filter(
            group=self.group, type=ActivityType.SEER_CODING_COMPLETED.value
        ).exists()

    def test_coding_off_run_with_edits_and_stop_announces_stopped(self) -> None:
        self._record_coding(False)
        stop = {"reason": "R", "suggestion": "N"}

        mocks = self._execute(
            self._state(single_run_memory_block(_ROOT_CAUSE, with_code=True, stop=stop))
        )

        assert self._events(mocks) == ["root_cause_completed", "stopped"]

    def test_run_without_coding_key_still_announces_coding(self) -> None:
        self.create_seer_agent_run(
            run=self.seer_run,
            source=SINGLE_RUN_FEATURE_ID,
            project=self.project,
            group=self.group,
            extras={},
        )

        mocks = self._execute(self._state(single_run_memory_block(_ROOT_CAUSE, with_code=True)))

        assert self._events(mocks) == ["root_cause_completed", "coding_completed"]

    def test_errored_run_announces_nothing_but_the_failure(self) -> None:
        mocks = self._execute(self._state(single_run_memory_block(_ROOT_CAUSE), status="error"))

        assert self._events(mocks) == ["errored"]
        (call,) = mocks["updates"].call_args_list
        assert call.kwargs["kwargs"]["event_type"] == SentryAppEventType.SEER_ERRORED

    def test_errored_run_with_a_root_cause_records_the_root_cause_milestone(self) -> None:
        self._execute(self._state(single_run_memory_block(_ROOT_CAUSE), status="error"))

        milestone = SeerRunMilestone.objects.get(
            seer_run=self.seer_run, milestone=SeerRunMilestoneType.ROOT_CAUSE
        )
        assert milestone.extras == {
            "root_cause_artifact": {"one_line_description": "C", "headline": "H"}
        }

    def test_processing_run_records_the_root_cause_milestone_and_announces_nothing(self) -> None:
        mocks = self._execute(
            self._state(single_run_memory_block(_ROOT_CAUSE), status="processing")
        )

        milestone = SeerRunMilestone.objects.get(
            seer_run=self.seer_run, milestone=SeerRunMilestoneType.ROOT_CAUSE
        )
        assert milestone.extras == {
            "root_cause_artifact": {"one_line_description": "C", "headline": "H"}
        }
        assert self._events(mocks) == []
        mocks["updates"].assert_not_called()
        assert not Activity.objects.filter(group=self.group).exists()

        completed = self._execute(self._state(single_run_memory_block(_ROOT_CAUSE)))

        assert self._events(completed) == ["root_cause_completed"]

    def _set_up_handoff(self, *, flagged: bool = True) -> None:
        self.project.update_option("sentry:seer_automation_handoff_point", "root_cause")
        self.project.update_option(
            "sentry:seer_automation_handoff_target", "cursor_background_agent"
        )
        self.project.update_option("sentry:seer_automation_handoff_integration_id", 456)
        self.create_seer_agent_run(
            run=self.seer_run,
            source=SINGLE_RUN_FEATURE_ID,
            project=self.project,
            group=self.group,
            extras={CODING_AGENT_HANDOFF_KEY: True} if flagged else {},
        )

    def _execute_handing_off(self, state: SeerRunState) -> MagicMock:
        with patch(f"{HOOK_PATH}.trigger_coding_agent_handoff") as handoff:
            self._execute(state)
        return handoff

    def test_handoff_run_launches_the_coding_agent_once(self) -> None:
        self._set_up_handoff()
        state = self._state(single_run_memory_block(_HANDOFF_ROOT_CAUSE))
        state.metadata = {
            **(state.metadata or {}),
            "referrer": AutofixReferrer.AGENTIC_TRIAGE.value,
        }

        handoff = self._execute_handing_off(state)
        again = self._execute_handing_off(state)

        handoff.assert_called_once_with(
            group=self.group,
            run_id=123,
            referrer=AutofixReferrer.AGENTIC_TRIAGE,
            integration_id=456,
        )
        again.assert_not_called()

    def test_handoff_waits_for_the_run_to_complete(self) -> None:
        self._set_up_handoff()
        paused = self._state(
            single_run_memory_block(_HANDOFF_ROOT_CAUSE), status="awaiting_user_input"
        )

        assert not self._execute_handing_off(paused).called
        self._execute_handing_off(self._state(single_run_memory_block(_HANDOFF_ROOT_CAUSE)))
        handoff = self._execute_handing_off(
            self._state(single_run_memory_block(_HANDOFF_ROOT_CAUSE))
        )

        handoff.assert_not_called()
        assert SeerRun.objects.get(id=self.seer_run.id).extras[SINGLE_RUN_HANDED_OFF_KEY] is True

    def test_handoff_run_without_a_repo_or_after_a_stop_does_not_launch(self) -> None:
        self._set_up_handoff()
        stop = {"reason": "The outage was upstream.", "suggestion": "Check the provider."}
        for block in (
            single_run_memory_block(_ROOT_CAUSE),
            single_run_memory_block({**_ROOT_CAUSE, "relevant_repos": []}),
            single_run_memory_block(_HANDOFF_ROOT_CAUSE, stop=stop),
        ):
            with self.subTest(block=block.artifacts):
                handoff = self._execute_handing_off(self._state(block))

                handoff.assert_not_called()

    def test_run_not_flagged_for_handoff_does_not_launch(self) -> None:
        self._set_up_handoff(flagged=False)

        handoff = self._execute_handing_off(
            self._state(single_run_memory_block(_HANDOFF_ROOT_CAUSE))
        )

        handoff.assert_not_called()

    def test_handoff_removed_mid_run_does_not_launch(self) -> None:
        self._set_up_handoff()
        self.project.delete_option("sentry:seer_automation_handoff_point")

        handoff = self._execute_handing_off(
            self._state(single_run_memory_block(_HANDOFF_ROOT_CAUSE))
        )

        handoff.assert_not_called()

    def test_single_run_metric_tagged_single_run(self) -> None:
        mocks = self._execute(self._state(single_run_memory_block(_ROOT_CAUSE)))

        complete_tags = [
            c.kwargs["tags"]
            for c in mocks["metrics"].call_args_list
            if c.args[0] == "autofix.explorer.complete"
        ]
        assert complete_tags and all(tags["mode"] == "single_run" for tags in complete_tags)

    def _pr_feedback_turn(self) -> MemoryBlock:
        return MemoryBlock(
            id="pr-feedback",
            message=Message(
                role="user",
                content="rename it",
                metadata={
                    "step": "pr_iteration",
                    "iteration_index": "1",
                    "feedback": serialize_feedback(
                        [Feedback(source=UserUIFeedbackSource(user_id=1, user_feedback="x"))]
                    ),
                },
            ),
            timestamp="2026-02-10T00:00:00Z",
        )

    def _execute_pr_feedback(self, state: SeerRunState) -> dict[str, MagicMock]:
        state.repo_pr_states = _created_pr()
        with (
            patch(f"{COMPLETION_PATH}.consume_queued_feedback") as consume,
            patch(f"{COMPLETION_PATH}.complete_pr_iteration_details") as complete,
            patch(f"{HOOK_PATH}.react_to_completed_iteration") as react,
            patch(f"{HOOK_PATH}.fail_pr_iteration") as fail,
        ):
            mocks = self._execute(state)
        return {**mocks, "consume": consume, "complete": complete, "react": react, "fail": fail}

    def test_pr_feedback_turn_drains_queue_closes_iteration_and_reacts(self) -> None:
        state = run_state(
            blocks=[single_run_memory_block(_ROOT_CAUSE), self._pr_feedback_turn()],
            metadata={"group_id": self.group.id, "feature_id": SINGLE_RUN_FEATURE_ID},
        )

        mocks = self._execute_pr_feedback(state)

        mocks["consume"].assert_called_once()
        assert mocks["complete"].call_args.kwargs["outcome"] == "no_code_changes"
        mocks["react"].assert_called_once()
        mocks["fail"].assert_not_called()
        mocks["trigger"].assert_not_called()
        mocks["push"].assert_not_called()

    def test_pr_feedback_turn_that_errors_fails_the_iteration(self) -> None:
        state = run_state(
            blocks=[single_run_memory_block(_ROOT_CAUSE), self._pr_feedback_turn()],
            metadata={"group_id": self.group.id, "feature_id": SINGLE_RUN_FEATURE_ID},
            status="error",
        )

        mocks = self._execute_pr_feedback(state)

        mocks["fail"].assert_called_once()
        mocks["consume"].assert_not_called()
        mocks["react"].assert_called_once()

    def test_pr_feedback_turn_without_a_group_finalizes_the_iteration(self) -> None:
        state = run_state(
            blocks=[single_run_memory_block(_ROOT_CAUSE), self._pr_feedback_turn()],
            metadata={"group_id": 999999999, "feature_id": SINGLE_RUN_FEATURE_ID},
        )

        mocks = self._execute_pr_feedback(state)

        complete_mock = mocks["complete"]
        assert complete_mock.call_args.kwargs["outcome"] == "missing_group_id"
        mocks["consume"].assert_not_called()

    def _unpushed_edits_state(self) -> SeerRunState:
        edits = MemoryBlock(
            id="edits",
            message=Message(role="assistant", content="Renamed"),
            timestamp="2026-02-10T00:00:00Z",
            merged_file_patches=[
                AgentFilePatch(
                    repo_name="test-repo",
                    patch=FilePatch(path="test.py", type="M", added=1, removed=1),
                )
            ],
        )
        return run_state(
            blocks=[single_run_memory_block(_ROOT_CAUSE), self._pr_feedback_turn(), edits],
            metadata={"group_id": self.group.id, "feature_id": SINGLE_RUN_FEATURE_ID},
        )

    def test_pr_feedback_edits_the_agent_left_unpushed_are_recorded_not_pushed(self) -> None:
        mocks = self._execute_pr_feedback(self._unpushed_edits_state())

        mocks["push"].assert_not_called()
        assert mocks["complete"].call_args.kwargs["outcome"] == "not_pushed"
        mocks["consume"].assert_called_once()
        checkpoints = [
            c.kwargs.get("tags", {}).get("checkpoint") for c in mocks["metrics"].call_args_list
        ]
        assert "single_run_unpushed_edits" in checkpoints

    def test_plain_reply_drains_feedback_queued_while_it_ran(self) -> None:
        with patch(f"{COMPLETION_PATH}.count_queued_autofix_feedback", return_value=1):
            mocks = self._execute_pr_feedback(self._state(single_run_memory_block(_ROOT_CAUSE)))

        mocks["consume"].assert_called_once()
        mocks["complete"].assert_not_called()

    def test_plain_reply_does_not_touch_pr_iteration(self) -> None:
        mocks = self._execute_pr_feedback(self._state(single_run_memory_block(_ROOT_CAUSE)))

        mocks["consume"].assert_not_called()
        mocks["complete"].assert_not_called()
        mocks["react"].assert_not_called()
        mocks["fail"].assert_not_called()
