from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from sentry.seer.agent.on_completion_hook import OnCompletionHookDefinition
from sentry.seer.autofix.commit_author import SeerCommitAuthor
from sentry.seer.autofix.steps import AutofixStep

# Keep models in sync with src/seer/automation/features/autofix/models.py in Seer

FEATURE_ID = "autofix"
# In-flight runs started before the rename still deliver and persist this id.
LEGACY_FEATURE_ID = "autofix_rca"
SINGLE_RUN_FEATURE_ID = "autofix_single_run"
AUTOFIX_FEATURE_IDS = frozenset({FEATURE_ID, LEGACY_FEATURE_ID, SINGLE_RUN_FEATURE_ID})


class RepoPin(BaseModel):
    class Config:
        extra = "forbid"

    sha: str
    branch: str | None = None
    # Deprecated: this is the same as sha, but poorly named.
    base_sha: str
    # Deprecated: this is the same as branch, but poorly named.
    base_branch: str | None = None


RepoPins = dict[str, RepoPin]


class RCAStepArgs(BaseModel):
    """RCA-specific arguments for the generic Autofix feature payload."""

    class Config:
        extra = "ignore"

    intelligence_level: Literal["low", "medium", "high"] = "medium"
    reasoning_effort: Literal["low", "medium", "high"] = "medium"
    repo_pins: RepoPins | None = None


class SolutionStepArgs(BaseModel):
    class Config:
        extra = "ignore"

    should_run_repo_checks: bool = False


class CodeChangesStepArgs(BaseModel):
    class Config:
        extra = "ignore"

    should_run_repo_checks: bool = False


class PrIterationStepArgs(BaseModel):
    class Config:
        extra = "ignore"

    iteration_index: int
    iteration_id: int | None = None
    feedback: str | None = None
    commit_author: str | None = None
    # Seer could read these from its own run state; passed in to avoid a new run_state reader.
    pr_urls: dict[str, str] = Field(default_factory=dict)


class AutofixFeaturePayload(BaseModel):
    class Config:
        extra = "ignore"
        smart_union = True

    # Universal params across all steps
    group_id: int
    project_id: int
    short_id: str
    title: str
    culprit: str
    on_completion_hook: OnCompletionHookDefinition
    step: AutofixStep
    step_args: RCAStepArgs | SolutionStepArgs | CodeChangesStepArgs | PrIterationStepArgs
    existing_run_id: int | None = None
    insert_index: int | None = None
    # Not to be confused with user_org_context, this is free-form context added by the user.
    user_context: str | None = None
    stopping_point: str | None = None


class AutofixSingleRunPrInternalSettings(BaseModel):
    # Appended to the PR description: "Fixes" issue links and the `@sentry` command hints.
    description_suffix: str | None
    # False opens the PR as a draft.
    ready_for_review: bool
    # Credits pushed commits to this person instead of the Seer bot.
    commit_author: SeerCommitAuthor | None = None


class AutofixSingleRunFeaturePayload(BaseModel):
    class Config:
        extra = "ignore"

    group_id: int
    project_id: int
    short_id: str
    title: str
    culprit: str
    on_completion_hook: OnCompletionHookDefinition
    intelligence_level: Literal["low", "medium", "high"] = "medium"
    reasoning_effort: Literal["low", "medium", "high"] = "medium"
    repo_pins: RepoPins | None = None
    user_context: str | None = None
    should_run_repo_checks: bool = False
    pr_internal_settings: AutofixSingleRunPrInternalSettings | None = None
    # The project's coding agent writes the fix, so Seer finishes after the root cause instead of
    # stopping for its missing code tools.
    coding_agent_handoff: bool = False
    existing_run_id: int | None = None
    reply: str | None = None
    retry_block_id: str | None = None
    retry_input_revision: int | None = None
    # Marks the reply as a PR feedback turn, so Sentry can close out the iteration when it ends.
    pr_feedback: PrIterationStepArgs | None = None
