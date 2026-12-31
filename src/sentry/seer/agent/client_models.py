"""
Pydantic models for Seer Agent client.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Any, Literal, NamedTuple, TypeVar

from pydantic import BaseModel, Field, ValidationError, parse_obj_as, validator
from sentry_protos.billing.v1.common.v1.seer_billing_feature_pb2 import (
    SEER_BILLING_FEATURE_SUPERUSER,
    SEER_BILLING_FEATURE_SYSTEM,
    SEER_BILLING_FEATURE_UNSPECIFIED,
    SeerBillingFeature,
)

T = TypeVar("T", bound=BaseModel)

# Only the proxy can assign actor exemptions after verifying ViewerContext.
RUN_BILLING_FEATURES = frozenset(SeerBillingFeature.values()) - {
    SEER_BILLING_FEATURE_UNSPECIFIED,
    SEER_BILLING_FEATURE_SYSTEM,
    SEER_BILLING_FEATURE_SUPERUSER,
}


class ToolCall(BaseModel):
    """A tool call in a message."""

    id: str | None = None
    function: str
    args: str

    class Config:
        extra = "ignore"


class Message(BaseModel):
    """A message in the conversation."""

    role: Literal["user", "assistant", "tool_use"]
    content: str | None = None
    thinking_content: str | None = None
    tool_calls: list[ToolCall] | None = None
    metadata: dict[str, str] | None = None

    class Config:
        extra = "ignore"


class Artifact(BaseModel):
    """An artifact generated during an agent run."""

    key: str
    data: dict[str, Any] | None = None
    reason: str

    class Config:
        extra = "ignore"


class DiffLine(BaseModel):
    """A single line in a diff hunk."""

    diff_line_no: int | None = None
    source_line_no: int | None = None
    target_line_no: int | None = None
    line_type: Literal["+", "-", " "]
    value: str

    class Config:
        extra = "ignore"


class Hunk(BaseModel):
    """A hunk in a file patch."""

    source_start: int
    source_length: int
    target_start: int
    target_length: int
    section_header: str
    lines: list[DiffLine]

    class Config:
        extra = "ignore"


class FilePatch(BaseModel):
    """A file patch from code editing."""

    path: str
    type: Literal["A", "M", "D"]  # A=add, M=modify, D=delete
    added: int
    removed: int
    source_file: str = ""
    target_file: str = ""
    hunks: list[Hunk] = []

    class Config:
        extra = "ignore"

    @property
    def is_noop(self) -> bool:
        """Whether the file's net change is nothing, e.g. a scratch file created and deleted again.

        Seer leaves these out of a new PR, so a repo with only these gets none. Matches Seer's
        ``FilePatch.is_noop``.
        """
        return (
            self.type == "M"
            and self.added == 0
            and self.removed == 0
            and not self.hunks
            and self.source_file == self.target_file == self.path
        )


class AgentFilePatch(BaseModel):
    """A file patch associated with a repository."""

    repo_name: str
    patch: FilePatch
    diff: str = ""
    code_url: str | None = None

    class Config:
        extra = "ignore"


class RepoPRState(BaseModel):
    """PR state for a single repository."""

    repo_name: str
    provider: str | None = None
    branch_name: str | None = None
    pr_number: int | None = None
    pr_url: str | None = None
    pr_id: str | None = None
    commit_sha: str | None = None
    pr_creation_status: Literal["creating", "completed", "error"] | None = None
    pr_creation_error: str | None = None
    pr_creation_error_code: str | None = None
    credit_denial_reason: str | None = None
    title: str | None = None
    description: str | None = None
    integration_id: str | None = None
    idempotency_key: str | None = Field(default=None, exclude=True)

    class Config:
        extra = "ignore"


class PushRequest(BaseModel):
    """What a push was asked to do, fixed when Seer queues it."""

    repo_name: str
    # typing the following fields as strings makes it easy to add more values later
    action: str
    source: str | None = None
    idempotency_key: str | None = None
    queued_at: datetime | None = None
    # Set for an update: the PR the push lands on.
    target_pr_number: int | None = None
    target_pr_url: str | None = None

    class Config:
        extra = "ignore"


class PushOutcome(BaseModel):
    """How a finished push ended: "completed", "no_changes" or "error"."""

    status: str
    pr_number: int | None = None
    pr_url: str | None = None
    error: str | None = None

    class Config:
        extra = "ignore"


class PushLogEntry(BaseModel):
    """One push Seer attempted to a repo's PR."""

    request: PushRequest
    # None while the push is still running.
    outcome: PushOutcome | None = None

    class Config:
        extra = "ignore"


class TodoItem(BaseModel):
    """A todo item tracked by the agent."""

    content: str
    status: Literal["pending", "in_progress", "completed"]

    class Config:
        extra = "ignore"


class ToolLink(BaseModel):
    """A link to a Sentry resource referenced by a tool call."""

    kind: str
    params: dict[str, Any]

    class Config:
        extra = "ignore"


class LibCallRecord(BaseModel):
    """One library call made inside a code-mode execute, e.g. write_pull_request."""

    kind: Literal["lib"]
    name: str
    params: dict[str, Any] = Field(default_factory=dict)

    class Config:
        extra = "ignore"

    @validator("params", pre=True)
    def _params_or_empty(cls, value: Any) -> Any:
        # Seer's CallRecord allows `params: null`.
        return {} if value is None else value


class ApiCallRecord(BaseModel):
    """One HTTP request made inside a code-mode execute."""

    kind: Literal["api"]

    class Config:
        extra = "ignore"


class NoteCallRecord(BaseModel):
    """A line the agent wrote itself inside a code-mode execute."""

    kind: Literal["note"]

    class Config:
        extra = "ignore"


# One record in a code-mode execute's `structuredContent.calls`, mirroring Seer's CallRecord.
AnyCallRecord = LibCallRecord | ApiCallRecord | NoteCallRecord
CallRecord = Annotated[AnyCallRecord, Field(discriminator="kind")]


class ToolResult(BaseModel):
    """The result of a tool call execution."""

    tool_call_id: str
    tool_call_function: str
    content: str | None = None
    # Standard MCP-style structured payload carried from seer (openspec:
    # code-mode-effects-registry). Opaque pass-through: frontend-only effects like
    # `navigation` (RENDERED) ride this to the client. Additive/optional — absent on old
    # seer responses, ignored by old clients.
    structuredContent: dict[str, Any] | None = None

    class Config:
        extra = "ignore"

    def get_code_mode_calls(self) -> list[LibCallRecord]:
        """The library calls a code-mode execute made, in order."""
        lib_calls: list[LibCallRecord] = []
        for raw in (self.structuredContent or {}).get("calls") or []:
            try:
                # pydantic v1 only types parse_obj_as for classes, not unions.
                record: AnyCallRecord = parse_obj_as(CallRecord, raw)  # type: ignore[arg-type]
            except ValidationError:
                # A kind added by a newer Seer, or a record that doesn't fit its kind. Neither
                # tells us which library call ran, so it shouldn't stop the rest from matching.
                continue
            if isinstance(record, LibCallRecord):
                lib_calls.append(record)
        return lib_calls


class MemoryBlock(BaseModel):
    """A block in the agent's conversation/memory."""

    id: str
    message: Message
    timestamp: str
    loading: bool = False
    artifacts: list[Artifact] = []
    file_patches: list[AgentFilePatch] | None = None  # Incremental patches (per edit)
    merged_file_patches: list[AgentFilePatch] | None = (
        None  # Unified patches (original → current) for files touched in this block; merges all file_patches for a given file across all blocks into a single patch
    )
    pr_commit_shas: dict[str, str] | None = (
        None  # repository name -> commit SHA. Used to track which commit was associated with each repo's PR at the time this block was created.
    )
    todos: list[TodoItem] | None = None
    tool_links: list[ToolLink | None] | None = None
    tool_results: list[ToolResult | None] | None = None
    live_calls: list[dict[str, Any]] | None = None
    progress: list[dict[str, Any]] | None = None

    class Config:
        extra = "ignore"


@dataclass
class AgentTurn:
    """A user message and every block the agent added in reply."""

    blocks: list[MemoryBlock]

    @property
    def answer(self) -> MemoryBlock | None:
        """The agent's last message in the turn."""
        for block in reversed(self.blocks):
            if block.message.role == "assistant" and block.message.content:
                return block
        return None

    def get_code_mode_calls(self) -> list[LibCallRecord]:
        """Every library call the agent made in the turn, in order."""
        calls: list[LibCallRecord] = []
        for block in self.blocks:
            for result in block.tool_results or []:
                if result:
                    calls.extend(result.get_code_mode_calls())
        return calls


class PendingUserInput(BaseModel):
    """A pending user input request from the agent."""

    id: str
    input_type: str
    data: dict[str, Any]

    class Config:
        extra = "ignore"


class CodingAgentResult(BaseModel):
    """Result from a coding agent.

    ``pr_url`` points at a pull request when ``pr_number`` is set and at a pushed branch
    otherwise, except on results recorded before Seer reported the number -- so a missing
    number does not by itself mean the URL is a branch.
    """

    description: str
    repo_provider: str
    repo_full_name: str
    pr_number: int | None = None
    pr_url: str | None = None

    class Config:
        extra = "ignore"


class CodingAgentState(BaseModel):
    """State of a coding agent launched from an agent run."""

    id: str
    status: Literal["pending", "running", "completed", "failed"]
    agent_url: str | None = None
    provider: str  # e.g., "cursor_background_agent"
    name: str
    started_at: datetime
    results: list[CodingAgentResult] = Field(default_factory=list)
    integration_id: int | None = None

    class Config:
        extra = "ignore"


class Usage(BaseModel):
    """Token usage and cost for a single model."""

    completion_tokens: int = 0
    prompt_tokens: int = 0
    total_tokens: int = 0
    prompt_cache_read_tokens: int = 0
    prompt_cache_write_tokens: int = 0
    thinking_tokens: int = 0
    dollar_cost: float = 0.0
    model: str = ""

    class Config:
        extra = "ignore"


class UsageAccumulator(BaseModel):
    """Aggregated usage across multiple LLM calls."""

    usages: list[Usage] = Field(default_factory=list)

    class Config:
        extra = "ignore"

    @property
    def total_dollar_cost(self) -> float:
        return sum(u.dollar_cost for u in self.usages)

    @property
    def total_tokens(self) -> int:
        return sum(u.total_tokens for u in self.usages)


class RunModelSelection(BaseModel):
    """The model alias and reasoning effort a chat runs on."""

    model: str
    reasoning_effort: str


class CodeChanges(NamedTuple):
    has_changes: bool
    all_changes_pushed: bool


class SeerRunState(BaseModel):
    """State of a Seer Agent session."""

    run_id: int
    blocks: list[MemoryBlock]
    status: Literal["processing", "completed", "error", "awaiting_user_input"]
    # Set only for the failures Seer can classify (currently "timeout" and
    # "stalled"); every other failure leaves it None, so `status` is the signal
    # for whether a run failed and this is only ever extra detail. Kept as a
    # plain str so a new Seer reason does not fail validation mid-deploy.
    failure_reason: str | None = None
    updated_at: str
    owner_user_id: int | None = None
    pending_user_input: PendingUserInput | None = None
    input_revision: int | None = None
    repo_pr_states: dict[str, RepoPRState] = Field(default_factory=dict)
    credit_denial_reason: str | None = None
    # The model and effort the chat runs on, set by the latest message that carried one.
    model_selection: RunModelSelection | None = None
    # exclude=True omits these from .dict() so they're not exposed via the public
    # chat API. Internal callers (autofix, agentic triage) still access them directly.
    metadata: dict[str, Any] | None = Field(default=None, exclude=True)
    billing_feature: int | None = Field(default=None, exclude=True)
    coding_agents: dict[str, CodingAgentState] = Field(default_factory=dict, exclude=True)
    usage: UsageAccumulator = Field(default_factory=UsageAccumulator, exclude=True)
    pr_push_log: list[PushLogEntry] | None = Field(default=None, exclude=True)

    class Config:
        extra = "ignore"

    @validator("billing_feature", pre=True)
    def validate_billing_feature(cls, value: object) -> int | None:
        # Keep history readable, but never coerce invalid attribution into a paid feature.
        return value if type(value) is int and value in RUN_BILLING_FEATURES else None

    def get_turns(self) -> list[AgentTurn]:
        """The run's blocks, split into turns at each user message."""
        turns: list[AgentTurn] = []
        for block in self.blocks:
            if block.message.role == "user" or not turns:
                turns.append(AgentTurn(blocks=[]))
            turns[-1].blocks.append(block)
        return turns

    def get_push_log_index(self) -> dict[str, PushLogEntry]:
        """Pushes keyed by idempotency key, or an empty index when the log is unavailable."""
        return {
            push.request.idempotency_key: push
            for push in self.pr_push_log or []
            if push.request.idempotency_key
        }

    def get_created_pull_request_states(self) -> list[RepoPRState]:
        """
        The repos this run actually got a pull request onto.

        ``repo_pr_states`` also holds repos whose push failed, so a plain
        truthiness check treats a failed run as one that opened PRs — which
        would, for instance, refuse to re-run a step that stranded nothing.

        ``pr_number`` is what says the PR exists: seer only ever sets it from a
        created pull request, so an errored state that carries one is a PR that
        opened and then took a failed push, not a creation that never landed.
        """
        return [
            pr_state
            for pr_state in self.repo_pr_states.values()
            if pr_state.pr_creation_status != "error" or pr_state.pr_number is not None
        ]

    def get_artifacts(self) -> dict[str, Artifact]:
        """
        Scan blocks and return the latest artifact for each key.

        Returns:
            Dict mapping artifact keys to their latest Artifact
        """
        result: dict[str, Artifact] = {}
        for block in self.blocks:
            for artifact in block.artifacts:
                result[artifact.key] = artifact
        return result

    def get_artifact(self, key: str, schema: type[T]) -> T | None:
        """
        Get a typed artifact by key.

        Args:
            key: The artifact key
            schema: The Pydantic model class to parse the artifact data into

        Returns:
            The parsed artifact as a typed Pydantic model, or None if not found or not yet generated
        """
        artifacts = self.get_artifacts()
        artifact = artifacts.get(key)
        if artifact is None or artifact.data is None:
            return None
        return schema.parse_obj(artifact.data)

    def get_diffs_by_repo(self) -> dict[str, list[AgentFilePatch]]:
        """
        Get the latest merged diff for each file, grouped by repository.
        Each patch represents the sum of all edits made to a file throughout the run.
        """
        # Collect latest merged patch per (repo, path)
        merged_by_file: dict[tuple[str, str], AgentFilePatch] = {}
        for block in self.blocks:
            for fp in block.merged_file_patches or []:
                key = (fp.repo_name, fp.patch.path)
                merged_by_file[key] = fp

        # Group by repo
        by_repo: dict[str, list[AgentFilePatch]] = {}
        for fp in merged_by_file.values():
            if fp.repo_name not in by_repo:
                by_repo[fp.repo_name] = []
            by_repo[fp.repo_name].append(fp)
        return by_repo

    def get_repos_to_push(self) -> list[str]:
        """Repos with changes that Seer pushes: those with a net change, and those with a PR.

        Matches Seer's ``get_repos_to_push``. A repo whose edits all cancelled out, e.g. a scratch
        file created and deleted again, gets no PR, so Sentry must not wait for one. Once it has
        a PR, Seer still pushes it, e.g. to revert the PR's changes.
        """
        return [
            repo
            for repo, patches in self.get_diffs_by_repo().items()
            if any(not fp.patch.is_noop for fp in patches)
            or ((pr_state := self.repo_pr_states.get(repo)) is not None and pr_state.branch_name)
        ]

    def get_pr_state(self, repo_name: str) -> RepoPRState | None:
        """Get PR state for a specific repository."""
        return self.repo_pr_states.get(repo_name)

    def _is_repo_synced(self, repo_name: str) -> bool:
        """Check if PR for a repo is in sync with latest changes."""
        pr_state = self.repo_pr_states.get(repo_name)
        if not pr_state or not pr_state.commit_sha:
            return False  # No PR yet = not synced

        # Find last block with merged patches for this repo
        for block in reversed(self.blocks):
            if any(fp.repo_name == repo_name for fp in (block.merged_file_patches or [])):
                block_sha = (block.pr_commit_shas or {}).get(repo_name)
                return block_sha == pr_state.commit_sha or self.found_nothing_to_push(
                    repo_name, since=block.timestamp
                )
        return True  # No patches found = synced

    def found_nothing_to_push(self, repo_name: str, since: str) -> bool:
        """Whether Seer's latest push to the repo was queued at or after `since` and found
        nothing to push.

        Edits can cancel out, e.g. creating a scratch file and deleting it again. Seer's push
        then makes no commit, so the PR's commit SHA can't show that the edits were handled.
        """
        for entry in reversed(self.pr_push_log or []):
            if entry.request.repo_name != repo_name:
                continue
            if entry.outcome is None or entry.outcome.status != "no_changes":
                return False
            # The agent can push mid-step, before that step's edits are saved, so its empty push
            # doesn't cover them. Sentry only pushes once the agent has finished.
            if entry.request.source == "agent":
                return False
            if entry.request.queued_at is None:
                return False
            try:
                return entry.request.queued_at >= datetime.fromisoformat(since)
            except (TypeError, ValueError):
                return False
        return False

    def has_code_changes(self) -> CodeChanges:
        """
        Check if there are code changes and if all have been pushed to PRs.

        Returns:
            (has_changes, all_changes_pushed):
            - has_changes: True if any repo has changes for Seer to push
            - all_changes_pushed: True if the current state of changes across all repos have all been pushed to PRs.
        """
        repos = self.get_repos_to_push()
        has_changes = len(repos) > 0

        if not has_changes:
            return CodeChanges(has_changes=False, all_changes_pushed=True)

        # Check if all repos with changes are synced
        all_changes_pushed = all(self._is_repo_synced(repo) for repo in repos)
        return CodeChanges(has_changes, all_changes_pushed)


class AgentRun(BaseModel):
    """A single agent run record with metadata."""

    run_id: int
    title: str
    last_triggered_at: datetime
    created_at: datetime
    user_id: int | None = None
    category_key: str | None = None
    category_value: str | None = None

    class Config:
        extra = "allow"
