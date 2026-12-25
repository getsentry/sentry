from __future__ import annotations

import logging
import random
import time
import uuid
from collections.abc import Callable, Collection
from datetime import datetime
from typing import Any, Literal

from django.db.models import Q, QuerySet
from django.http import HttpRequest
from django.utils import timezone as django_timezone
from django.utils.timezone import now
from pydantic import BaseModel
from rest_framework.request import Request
from urllib3 import BaseHTTPResponse

from sentry import features, options
from sentry.auth.principal import RequestPrincipal, acting_user_id, has_user
from sentry.constants import ENABLE_SEER_CODING_DEFAULT, ObjectStatus
from sentry.identity import default_manager as identity_manager
from sentry.identity.mcp import McpIdentityProvider
from sentry.identity.oauth2 import OAuth2Provider
from sentry.integrations.types import MONITORING_PROVIDERS
from sentry.models.group import Group
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.notebooks.access import has_notebooks_access
from sentry.seer.agent.client_models import SeerRunState
from sentry.seer.agent.client_utils import (
    AgentChatRequest,
    AgentReposRequest,
    AgentRunOptions,
    AgentUpdateRequest,
    SeerFeatureRunRequest,
    SeerFeatureRunWireRequest,
    SlackThread,
    UserOrgContext,
    collect_user_org_context,
    enqueue_seer_run,
    fetch_run_status,
    make_agent_chat_request,
    make_agent_repos_request,
    make_agent_update_request,
    make_feature_run_request,
    poll_until_done,
)
from sentry.seer.agent.coding_agent_handoff import (
    CodingAgentHandoffResult,
    launch_coding_agents,
)
from sentry.seer.agent.embed_widgets import get_embed_widgets
from sentry.seer.agent.model_selection import ModelSelection
from sentry.seer.agent.monitoring_providers import get_monitoring_provider_connections
from sentry.seer.agent.on_completion_hook import (
    AgentOnCompletionHook,
    extract_hook_definition,
)
from sentry.seer.autofix.commit_author import SeerCommitAuthor
from sentry.seer.entrypoints.slack.types import SlackMessage
from sentry.seer.models import (
    UNKNOWN_RUN_ID_FOR_GROUP,
    SeerApiError,
    SeerPermissionError,
    SeerRepoDefinition,
)
from sentry.seer.models.run import SeerAgentRun, SeerRun, SeerRunType
from sentry.seer.runs_search import queryset_for_query
from sentry.seer.seer_setup import has_seer_access_with_detail
from sentry.seer.signed_seer_api import SeerViewerContext
from sentry.tasks.seer.context_engine_index import build_service_map, index_org_project_knowledge
from sentry.tasks.seer.explorer_index import dispatch_explorer_index_projects
from sentry.utils.prompts import (
    get_prompt_activities_for_user,
    seer_monitoring_provider_dont_ask_feature,
)

logger = logging.getLogger(__name__)


def _trigger_explorer_indexes_if_needed(
    organization_id: int,
    has_explorer_index: bool | None,
    has_org_project_context: bool | None,
) -> None:
    """Trigger explorer indexing for the org if Seer reports missing indexes."""
    if options.get("seer.explorer_index.killswitch.enable"):
        logger.info("seer.explorer_index.killswitch.enable flag enabled, skipping")
        return

    logger.info(
        "Maybe trigger explorer index tasks",
        extra={
            "organization_id": organization_id,
            "has_explorer_index": has_explorer_index,
            "has_org_project_context": has_org_project_context,
        },
    )
    if has_explorer_index is False:
        projects = list(
            Project.objects.filter(
                organization_id=organization_id,
                status=ObjectStatus.ACTIVE,
            )
        )

        projects_batch = [(p.id, organization_id) for p in projects if p.flags.has_transactions]

        if projects_batch:
            for _ in dispatch_explorer_index_projects(iter(projects_batch), django_timezone.now()):
                pass

    if has_org_project_context is False:
        logger.info(
            "Dispatching context engine index tasks",
            extra={"organization_id": organization_id},
        )
        index_org_project_knowledge.apply_async(args=[organization_id])
        build_service_map.apply_async(args=[organization_id])


def get_available_monitoring_providers(
    organization: Organization,
    user_id: int,
) -> list[dict[str, Any]]:
    """
    Catalog of available monitoring providers that may or may not be connected to Seer.

    Omits any provider that the user has permanently dismissed ("don't ask again").
    Does not mark which providers are already connected.
    """
    if not features.has("organizations:seer-infra-telemetry", organization) or not features.has(
        "organizations:seer-infra-telemetry-user-level-auth", organization
    ):
        return []

    feature_to_provider_map = {
        seer_monitoring_provider_dont_ask_feature(provider_type): provider_type
        for provider_type in MONITORING_PROVIDERS
    }
    dismissed_providers = {
        feature_to_provider_map[activity.feature]
        for activity in get_prompt_activities_for_user(
            [organization.id], user_id, list(feature_to_provider_map)
        )
        if activity.data.get("dismissed_ts")
    }

    available_providers: list[dict[str, Any]] = []
    for provider_type in MONITORING_PROVIDERS:
        if provider_type in dismissed_providers:
            continue

        provider = identity_manager.get(provider_type)
        is_oauth_provider = isinstance(provider, OAuth2Provider)
        if not isinstance(provider, McpIdentityProvider):
            continue

        available_providers.append(
            {
                "provider_key": provider_type,
                "auth_method": "oauth" if is_oauth_provider else "pat",
            }
        )

    return available_providers


class SeerAgentClient:
    """
    A simple client for the Seer Agent, our general debugging agent.

    This provides a class-based interface for Sentry developers to build agentic features
    with full Sentry context.

    Example usage:
    ```python
        from sentry.seer.agent.client import SeerAgentClient
        from pydantic import BaseModel

        # SIMPLE USAGE
        client = SeerAgentClient(organization, user)
        run_id = client.start_run("Analyze trace XYZ and find performance issues").seer_run_state_id
        state = client.get_run(run_id)

        # WITH ARTIFACTS
        class RootCause(BaseModel):
            cause: str
            confidence: float

        class Solution(BaseModel):
            description: str
            steps: list[str]

        client = SeerAgentClient(organization, user)

        # Step 1: Generate root cause artifact
        run_id = client.start_run(
            "Analyze why users see 500 errors",
            artifact_key="root_cause",
            artifact_schema=RootCause
        ).seer_run_state_id
        state = client.get_run(run_id, blocking=True)
        root_cause = state.get_artifact("root_cause", RootCause)

        # Step 2: Continue to generate solution (preserves root_cause)
        client.continue_run(
            run_id,
            "Propose a fix for this root cause",
            artifact_key="solution",
            artifact_schema=Solution
        )
        state = client.get_run(run_id, blocking=True)
        solution = state.get_artifact("solution", Solution)

        # WITH ON-COMPLETION HOOK
        from sentry.seer.agent.on_completion_hook import AgentOnCompletionHook

        class NotifyOnComplete(AgentOnCompletionHook):
            @classmethod
            def execute(cls, organization: Organization, run_id: int) -> None:
                # Called when the run succeeds. Pass hook_call_on_failure=True to also call it
                # when the run errors or times out.
                send_notification(organization, f"agent run {run_id} completed")

        client = SeerAgentClient(
            organization,
            user,
            on_completion_hook=NotifyOnComplete
        )
        run_id = client.start_run("Analyze this issue").seer_run_state_id

        # WITH CODE EDITING AND PR CREATION
        client = SeerAgentClient(
            organization,
            user,
            enable_coding=True,  # Enable code editing tools
        )

        run_id = client.start_run("Fix the null pointer exception in auth.py").seer_run_state_id
        state = client.get_run(run_id, blocking=True)

        # Check if agent made code changes and if they need to be pushed
        has_changes, is_synced = state.has_code_changes()
        if has_changes and not is_synced:
            # Push changes to PR (creates new PR or updates existing)
            state = client.push_changes(run_id)

            # Get PR info for each repo
            for repo_name in state.get_diffs_by_repo().keys():
                pr_state = state.get_pr_state(repo_name)
                if pr_state and pr_state.pr_url:
                    print(f"PR created: {pr_state.pr_url}")

        # WITH EXTERNAL CODING AGENTS (e.g., Cursor)
        client = SeerAgentClient(organization, user)
        run_id = client.start_run("Analyze the authentication bug").seer_run_state_id
        state = client.get_run(run_id, blocking=True)

        result = client.launch_coding_agents(
            run_id=run_id,
            integration_id=cursor_integration_id,
            prompt="Fix the null pointer exception in auth.py. Focus on error handling.",
            repos=["getsentry/sentry"],
            branch_name_base="fix-auth-bug",
        )

        for success in result["successes"]:
            agent_url = success["coding_agent_state"].get("agent_url")
            print(f"Coding agent launched: {agent_url}")
    ```

        Args:
            organization: Sentry organization
            user: User for permission checks and user-specific context (can be User, RpcUser, AnonymousUser, or None)
            project: Optional project for project-scoped runs (e.g. autofix for an issue)
            group: Optional group/issue for issue-scoped runs (e.g. autofix for an issue)
            category_key: Optional category key for filtering/grouping runs (e.g., "bug-fixer", "trace-analyzer"). Must be provided together with category_value. Makes it easy to retrieve runs for your feature later.
            category_value: Optional category value for filtering/grouping runs (e.g., issue ID, trace ID). Must be provided together with category_key. Makes it easy to retrieve a specific run for your feature later.
            on_completion_hook: Optional `AgentOnCompletionHook` class to call when the agent completes. The hook's execute() method receives the organization and run ID. By default this is called only when the run succeeds; see hook_call_on_failure. Hook classes must be module-level (not nested classes).
            hook_call_on_failure: Also call the hook when the run errors or times out, including when Seer's stale-run sweep ends a run whose worker died. The hook is told nothing about which outcome it was called for, so it must read the run status itself. Seer pins this when the run is created, so it cannot be varied per step of an existing run. Default is False.
            intelligence_level: Optionally set the intelligence level of the agent. Higher intelligence gives better result quality at the cost of significantly higher latency and cost.
            reasoning_effort: Optional reasoning effort for the agent's model, sent with start_run. A model_selection passed to start_run takes precedence. Default is None, which leaves the choice to Seer.
            is_interactive: Enable full interactive, human-like features of the agent. Only enable if you support *all* available interactions in Seer. An example use of this is the explorer chat in Sentry UI.
            enable_coding: Include code editing tools. When False, the agent cannot make code changes. Default is False. If enable_coding is True and the organization does not have the enable_seer_coding option, a SeerPermissionError will be raised.
            enable_write_pull_request: Expose Code Mode's scm.pr.write, so the agent can open pull requests itself. Seer ignores it unless enable_coding is True and enable_code_mode_tools is "only". Default is False.
            enable_code_mode_tools: "only" gives the agent Code Mode tools instead of the classic tools, and lets it emit embed widgets without the organizations:seer-explorer-embeds feature (enable_embeds still applies). Default is "off".
            code_review_enabled: Expose the review_code_changes tool, which spawns a reviewer agent to check accumulated code edits before finalizing. Only useful alongside enable_coding. Default is False.
            max_iterations: Optional maximum number of agent iterations. Useful for lightweight/fast runs that don't need full exploration depth.
            enable_embeds: Allow the agent to emit rich inline embed widgets (e.g. formatted timestamps) as Markdoc tags. Only enable for surfaces that render these embeds (the Explorer chat in the Sentry UI). Disable for plaintext/markdown surfaces like Slack, where the tags would leak as raw text. Default is True.
            enable_streaming: Stream the agent's output. True turns it on; None turns it on only with the organizations:seer-explorer-stream feature; False leaves it off. continue_run ignores this and checks only the feature. Default is None.
            enable_investigation_tools: Let Code Mode read and change investigations: notebooks, cells and their runs, the agent workflow, and comments. Only takes effect where the investigation endpoints themselves would answer, i.e. with the organizations:investigations feature and open membership. Default is False.
            enable_inbox_tools: Let Code Mode read and update the user's personal inbox. Only takes effect where the inbox endpoints themselves would answer, i.e. for a user with the organizations:universal-inbox feature. Default is False.
            enable_automation_tools: Let Code Mode list, create, update and run Seer automations. Only takes effect where the automation endpoints themselves would answer, i.e. with the organizations:seer-automations feature. Default is False.
            enable_scm_connect_prompt: Let an interactive agent pause and ask the user to fix access when a tool cannot open a repository: no source control is connected, the repository's account isn't connected, or the repository isn't in Sentry. Pass True only when the user can install integrations (the org:integrations scope). Default is False.
            code_mode_read_only: Withhold every Code Mode operation that changes state outside the run, such as Sentry writes that start Autofix or other billed features. Pass True for runs that only read. Default is False.
    """

    def __init__(
        self,
        organization: Organization,
        user: RequestPrincipal | None = None,
        project: Project | None = None,
        group: Group | None = None,
        category_key: str | None = None,
        category_value: str | None = None,
        on_completion_hook: type[AgentOnCompletionHook] | None = None,
        hook_call_on_failure: bool = False,
        intelligence_level: Literal["low", "medium", "high"] = "medium",
        reasoning_effort: Literal["low", "medium", "high"] | None = None,
        is_interactive: bool = False,
        enable_coding: bool = False,
        enable_write_pull_request: bool = False,
        enable_code_mode_tools: str = "off",
        code_review_enabled: bool = False,
        max_iterations: int | None = None,
        enable_embeds: bool = True,
        enable_streaming: bool | None = None,
        enable_investigation_tools: bool = False,
        enable_inbox_tools: bool = False,
        enable_automation_tools: bool = False,
        enable_scm_connect_prompt: bool = False,
        code_mode_read_only: bool = False,
    ):
        self.organization = organization
        self.user = user
        self._user_id = acting_user_id(user) if user is not None else None
        self.project = project
        self.group = group
        self.on_completion_hook = on_completion_hook
        self.hook_call_on_failure = hook_call_on_failure
        self.intelligence_level = intelligence_level
        self.reasoning_effort = reasoning_effort
        self.category_key = category_key
        self.category_value = category_value
        self.is_interactive = is_interactive
        self.enable_code_mode_tools = enable_code_mode_tools
        self.code_review_enabled = code_review_enabled
        self.max_iterations = max_iterations
        self.enable_embeds = enable_embeds
        self.enable_streaming = enable_streaming
        self.enable_assisted_query_code_mode = features.has(
            "organizations:seer-agent-enable-assisted-query-code-mode",
            organization,
            actor=user,
        )

        if enable_coding and not organization.get_option("sentry:enable_seer_coding", True):
            raise SeerPermissionError("Seer coding is not enabled for this organization")

        self.enable_coding = enable_coding

        self.enable_write_pull_request = enable_write_pull_request
        # The same gate the investigation endpoints apply, so Code Mode isn't handed
        # operations that would only 404.
        self.enable_investigation_tools = enable_investigation_tools and has_notebooks_access(
            organization, actor=user
        )
        # The inbox endpoints are personal, so they answer only with a user behind the run.
        self.enable_inbox_tools = (
            enable_inbox_tools
            and user is not None
            and has_user(user)
            and features.has("organizations:universal-inbox", organization, actor=user)
        )
        self.enable_automation_tools = enable_automation_tools and features.has(
            "organizations:seer-automations", organization, actor=user
        )

        self.enable_scm_connect_prompt = enable_scm_connect_prompt
        self.code_mode_read_only = code_mode_read_only

        self.viewer_context = self._build_viewer_context()

        # Validate that category_key and category_value are provided together
        if category_key == "" or category_value == "":
            raise ValueError("category_key and category_value cannot be empty strings")
        if bool(category_key) != bool(category_value):
            raise ValueError("category_key and category_value must be provided together")

        # Validate base Seer access on init (agent-specific flag checks are done at the endpoint level)
        has_access, error = has_seer_access_with_detail(organization)
        if not has_access:
            raise SeerPermissionError(error or "Access denied")

    def _build_viewer_context(self) -> SeerViewerContext:
        context = SeerViewerContext(organization_id=self.organization.id)
        if self._user_id is not None:
            context["user_id"] = self._user_id
        return context

    def start_run(
        self,
        prompt: str,
        prompt_metadata: dict[str, str] | None = None,
        on_page_context: str | None = None,
        page_name: str | None = None,
        page_location: dict[str, Any] | None = None,
        slack_thread: SlackThread | None = None,
        slack_context: str | None = None,
        slack_messages: list[SlackMessage] | None = None,
        sent_at: list[str] | None = None,
        artifact_key: str | None = None,
        artifact_schema: type[BaseModel] | None = None,
        metadata: dict[str, Any] | None = None,
        request: HttpRequest | Request | None = None,
        override_ce_enable: bool = True,
        force_ce: bool | None = None,
        ui_tools: str | None = None,
        record_in_history: bool = True,
        on_run_created: Callable[[SeerRun], None] | None = None,
        billing_feature: int | None = None,
        enable_turn_queue: bool = False,
        model_selection: ModelSelection | None = None,
    ) -> SeerRun:
        """
        Start a new Seer Agent session.

        Args:
            prompt: The initial task/query for the agent
            on_page_context: Optional context from the user's screen
            slack_context: Optional background from Slack, such as messages linked in the prompt
            slack_messages: Optional messages from the Slack thread the prompt was sent in
            artifact_key: Optional key to identify this artifact (required if artifact_schema is provided)
            artifact_schema: Optional Pydantic model to generate a structured artifact
            metadata: Optional metadata to store with the run (e.g., stopping_point). group_id is
                added automatically when the client was constructed with a group.
            request: Optional rest_framework Request object from endpoints.
            force_ce: If set, forces the context engine on/off for this run, ignoring
                the org flag and rollout.
            model_selection: Optional model alias and reasoning effort. Seer gives it precedence
                over intelligence_level and reasoning_effort, and keeps it for later messages
                that carry none.

        Returns:
            SeerRun: The mirror row for the run. Its seer_run_state_id is the id
            passed to get_run/continue_run and surfaced to clients.

        Raises:
            SeerApiError: If the Seer API request fails
            ValueError: If artifact_schema is provided without artifact_key
        """
        if bool(artifact_schema) != bool(artifact_key):
            raise ValueError("artifact_key and artifact_schema must be provided together")

        user_org_context = collect_user_org_context(
            self.user,
            self.organization,
            request=request,
            include_scm_providers=self.enable_scm_connect_prompt,
        )

        agent_run_options: dict[str, Any] = {
            "enable_coding": self.enable_coding,
            "enable_code_mode_tools": self.enable_code_mode_tools,
            "code_review_enabled": self.code_review_enabled,
            "enable_write_pull_request": self.enable_write_pull_request,
            "enable_investigation_tools": self.enable_investigation_tools,
            "enable_inbox_tools": self.enable_inbox_tools,
            "enable_automation_tools": self.enable_automation_tools,
            "enable_scm_connect_prompt": self.enable_scm_connect_prompt,
            "code_mode_read_only": self.code_mode_read_only,
        }

        chat_body: AgentChatRequest = AgentChatRequest(
            organization_id=self.organization.id,
            query=prompt,
            run_id=None,
            insert_index=None,
            on_page_context=on_page_context,
            page_name=page_name,
            page_location=page_location,
            slack_thread=slack_thread,
            slack_context=slack_context,
            slack_messages=slack_messages,
            sent_at=sent_at,
            user_org_context=user_org_context,
            intelligence_level=self.intelligence_level,
            is_interactive=self.is_interactive,
            agent_run_options=agent_run_options,
            enable_turn_queue=enable_turn_queue,
        )

        if billing_feature is not None:
            chat_body["billing_feature"] = billing_feature

        if self.reasoning_effort is not None:
            chat_body["reasoning_effort"] = self.reasoning_effort

        if model_selection is not None:
            chat_body["model_selection"] = model_selection

        if self.max_iterations is not None:
            chat_body["max_iterations"] = self.max_iterations

        if self.project:
            chat_body["project_id"] = self.project.id

        if prompt_metadata:
            chat_body["query_metadata"] = prompt_metadata

        # Add artifact key and schema if provided
        if artifact_key and artifact_schema:
            chat_body["artifact_key"] = artifact_key
            chat_body["artifact_schema"] = artifact_schema.schema()

        # Add on-completion hook if provided
        if self.on_completion_hook:
            chat_body["on_completion_hook"] = extract_hook_definition(
                self.on_completion_hook, call_on_failure=self.hook_call_on_failure
            ).dict()

        if self.category_key and self.category_value:
            chat_body["category_key"] = self.category_key
            chat_body["category_value"] = self.category_value

        if self.group:
            metadata = {**(metadata or {}), "group_id": self.group.id}

        if metadata:
            chat_body["metadata"] = metadata

        if ui_tools:
            chat_body["ui_tools"] = ui_tools

        agent_run_options.update(
            self._build_agent_run_options(
                override_ce_enable=override_ce_enable,
                force_ce=force_ce,
            )
        )

        user_id = self._user_id

        def _create_agent_run(run: SeerRun) -> None:
            if record_in_history:
                source = self.category_key or ""
                # Only Seer chat starts runs without a category, and CHAT_RUN_SOURCES treats an
                # empty source as a chat.
                if not source:
                    logger.warning(
                        "seer_agent_run.missing_source",
                        extra={
                            "organization_id": self.organization.id,
                            "seer_run_id": run.id,
                            "user_id": user_id,
                        },
                    )
                SeerAgentRun.objects.create(
                    run=run,
                    title=prompt[:255] + "…" if len(prompt) > 256 else prompt,
                    source=source,
                    project=self.project,
                    group=self.group,
                    extras=({"category_value": self.category_value} if self.category_value else {}),
                )
            if on_run_created is not None:
                on_run_created(run)

        return enqueue_seer_run(
            organization=self.organization,
            run_type=SeerRunType.EXPLORER,
            body=chat_body,
            on_run_created=_create_agent_run,
            viewer_context=self.viewer_context,
            user_id=user_id,
            referrer=metadata.get("referrer") if metadata else None,
            flush=True,
        )

    def start_feature_run(
        self,
        feature_id: str,
        payload: dict[str, Any],
        title: str,
        referrer: str,
        flush: bool = True,
        extras: dict[str, Any] | None = None,
        on_run_created: Callable[[SeerRun], None] | None = None,
        agent_run_options: AgentRunOptions | None = None,
        user_org_context: UserOrgContext | None = None,
        billing_feature: int | None = None,
        enable_turn_queue: bool = False,
    ) -> SeerRun:
        """Dispatch a run to a registered Seer feature by feature_id via the
        SEER_RUN_CREATE outbox. The feature builds its own agent run from
        `payload`; the result is pushed back via deliver_feature_result.
        Also creates a SeerAgentRun mirror (source=feature_id, title=title)
        so the run shows up in the Explorer session-history listing.

        on_run_created(run), if given, runs in the same transaction as the
        SeerRun + outbox — use it to link associated rows atomically (e.g. a
        caller's record that the result delivery correlates back to).

        flush=True (default): drain inline; dispatch failure surfaces
        synchronously (mirror -> FAILED, raises SeerApiError, no retry).

        flush=False: leave the row for the async outbox runner to drain and
        retry. Use for background callers (e.g. agentic triage).

        Explicit agent_run_options override any options derived from organization
        configuration.
        """
        user_id = self._user_id

        def _create_agent_run(run: SeerRun) -> None:
            SeerAgentRun.objects.create(
                run=run,
                title=title[:255] + "…" if len(title) > 256 else title,
                source=feature_id,
                project=self.project,
                group=self.group,
                extras=extras or {},
            )
            if on_run_created is not None:
                on_run_created(run)

        resolved_agent_run_options = self._build_agent_run_options()
        if agent_run_options is not None:
            resolved_agent_run_options.update(agent_run_options)

        body = SeerFeatureRunRequest(
            feature_id=feature_id,
            payload=payload,
            agent_run_options=resolved_agent_run_options,
            referrer=referrer,
        )
        if enable_turn_queue:
            body["enable_turn_queue"] = True
        if billing_feature is not None:
            body["billing_feature"] = billing_feature
        if user_org_context is not None:
            body["user_org_context"] = user_org_context

        return enqueue_seer_run(
            organization=self.organization,
            run_type=SeerRunType.FEATURE_RUN,
            on_run_created=_create_agent_run,
            body=body,
            viewer_context=self.viewer_context,
            user_id=user_id,
            referrer=referrer,
            flush=flush,
        )

    def continue_feature_run(
        self,
        existing_agent_run: SeerAgentRun,
        payload: dict[str, Any],
        referrer: str,
        user_org_context: UserOrgContext,
        agent_run_options: AgentRunOptions | None = None,
    ) -> SeerRun:
        resolved_agent_run_options = self._build_agent_run_options()
        if agent_run_options is not None:
            resolved_agent_run_options.update(agent_run_options)

        existing_run = existing_agent_run.run
        body = SeerFeatureRunWireRequest(
            ref=str(existing_run.uuid),
            external_idempotency_key=str(existing_run.uuid),
            feature_id=existing_agent_run.source,
            payload=payload,
            referrer=referrer,
            agent_run_options=resolved_agent_run_options,
            user_org_context=user_org_context,
            monitoring_providers=[
                connection.dict()
                for connection in get_monitoring_provider_connections(self.organization, None)
            ],
        )

        response = make_feature_run_request(body, viewer_context=self.viewer_context)
        if response.status >= 400:
            raise SeerApiError("Seer request failed", response.status)

        existing_run.update(last_triggered_at=now())
        return existing_run

    def _embed_widgets_enabled(self) -> bool:
        """Whether to tell the agent it may emit embed widgets.

        Code Mode ships the embed surface itself, so a run using it renders the same
        widgets whether or not the org holds the embeds flag. Gating on the flag alone
        would leave those runs emitting plain text where the rest of the product shows a
        widget — a difference the user sees but cannot explain.

        Widening this changes only what the agent is told it may emit: rendering is not
        flag-gated on the frontend, and per-widget flags still apply in
        ``get_embed_widgets``. ``enable_embeds`` remains the hard opt-out for surfaces
        that cannot render Markdoc, such as Slack.
        """
        if not self.enable_embeds:
            return False
        if self.enable_code_mode_tools != "off":
            return True
        return features.has(
            "organizations:seer-explorer-embeds", self.organization, actor=self.user
        )

    def _build_agent_run_options(
        self,
        *,
        override_ce_enable: bool = True,
        force_ce: bool | None = None,
        force_frontend_code_search: bool | None = None,
    ) -> AgentRunOptions:
        """Resolve org-flag-driven agent run options, shared by start_run and start_feature_run.

        force_ce if set forces context engine on/off, force_frontend_code_search
        likewise for frontend source code search.
        """

        opts = AgentRunOptions()

        opts["enable_assisted_query_code_mode"] = self.enable_assisted_query_code_mode

        if random.random() < options.get("seer.explorer.context-engine-rollout"):
            opts["is_context_engine_enabled"] = True

        if features.has(
            "organizations:seer-explorer-context-engine-allow-fe-override",
            self.organization,
            actor=self.user,
        ):
            opts["is_context_engine_enabled"] = override_ce_enable

        if force_ce is not None:
            opts["is_context_engine_enabled"] = force_ce

        if features.has(
            "organizations:seer-agent-source-code-search",
            self.organization,
            actor=self.user,
        ):
            opts["enable_frontend_code_search"] = True

        if force_frontend_code_search is not None:
            opts["enable_frontend_code_search"] = force_frontend_code_search

        if features.has(
            "organizations:seer-explorer-thinking-summary",
            self.organization,
            actor=self.user,
        ):
            opts["enable_tool_summary"] = True

        if self._embed_widgets_enabled():
            opts["embed_widgets"] = get_embed_widgets(self.organization, self.user)

        if self.enable_streaming is True or (
            self.enable_streaming is None
            and features.has(
                "organizations:seer-explorer-stream",
                self.organization,
                actor=self.user,
            )
        ):
            opts["enable_streaming"] = True

        return opts

    def continue_run(
        self,
        run_id: int,
        prompt: str,
        prompt_metadata: dict[str, str] | None = None,
        insert_index: int | None = None,
        retry_block_id: str | None = None,
        retry_input_revision: int | None = None,
        on_page_context: str | None = None,
        page_name: str | None = None,
        page_location: dict[str, Any] | None = None,
        slack_thread: SlackThread | None = None,
        slack_context: str | None = None,
        slack_messages: list[SlackMessage] | None = None,
        sent_at: list[str] | None = None,
        artifact_key: str | None = None,
        artifact_schema: type[BaseModel] | None = None,
        ui_tools: str | None = None,
        request: Request | None = None,
        model_selection: ModelSelection | None = None,
    ) -> SeerRun:
        """
        Continue an existing Seer Agent session. This allows you to add follow-up queries to an ongoing conversation.

        Args:
            run_id: The run ID from start_run()
            prompt: The follow-up task/query for the agent
            insert_index: Optional index to insert the message at (triggers rethink from that point)
            retry_block_id: Optional ID of the user message being retried
            retry_input_revision: Optional input_revision of the run state being retried
            on_page_context: Optional context from the user's screen
            slack_context: Optional background from Slack, such as messages linked in the prompt
            slack_messages: Optional messages from the Slack thread the prompt was sent in
            artifact_key: Optional key for a new artifact to generate in this step
            artifact_schema: Optional Pydantic model for the new artifact (required if artifact_key is provided)
            model_selection: Optional model alias and reasoning effort from this message on. Without
                one, Seer keeps the run's last selection.

        Returns:
            SeerRun: The run's mirror row.

        Raises:
            SeerApiError: If the Seer API request fails
            SeerPermissionError: If no SeerRun mirror exists for run_id
            ValueError: If artifact_schema is provided without artifact_key
        """
        if bool(artifact_schema) != bool(artifact_key):
            raise ValueError("artifact_key and artifact_schema must be provided together")

        # Resolve the mirror before calling Seer so a missing run never advances
        # the remote run (fail closed).
        run = SeerRun.objects.filter(
            organization_id=self.organization.id, seer_run_state_id=run_id
        ).first()  # noqa: S035
        if run is None:
            raise SeerPermissionError(UNKNOWN_RUN_ID_FOR_GROUP)

        user_org_context = collect_user_org_context(
            self.user, self.organization, request=request, include_projects_and_teams=False
        )

        agent_run_options: dict[str, Any] = {
            "enable_coding": self.enable_coding,
            "enable_code_mode_tools": self.enable_code_mode_tools,
            "code_review_enabled": self.code_review_enabled,
            "enable_write_pull_request": self.enable_write_pull_request,
            "enable_investigation_tools": self.enable_investigation_tools,
            "enable_inbox_tools": self.enable_inbox_tools,
            "enable_automation_tools": self.enable_automation_tools,
            "enable_scm_connect_prompt": self.enable_scm_connect_prompt,
            "code_mode_read_only": self.code_mode_read_only,
            "enable_assisted_query_code_mode": self.enable_assisted_query_code_mode,
        }

        chat_body: AgentChatRequest = AgentChatRequest(
            organization_id=self.organization.id,
            query=prompt,
            run_id=run_id,
            insert_index=insert_index,
            on_page_context=on_page_context,
            page_name=page_name,
            page_location=page_location,
            slack_thread=slack_thread,
            slack_context=slack_context,
            slack_messages=slack_messages,
            sent_at=sent_at,
            user_org_context=user_org_context,
            is_interactive=self.is_interactive,
            agent_run_options=agent_run_options,
        )

        if retry_block_id is not None:
            chat_body["retry_block_id"] = retry_block_id
        if retry_input_revision is not None:
            chat_body["retry_input_revision"] = retry_input_revision

        if model_selection is not None:
            chat_body["model_selection"] = model_selection

        if prompt_metadata:
            chat_body["query_metadata"] = prompt_metadata

        # Add artifact key and schema if provided
        if artifact_key and artifact_schema:
            chat_body["artifact_key"] = artifact_key
            chat_body["artifact_schema"] = artifact_schema.schema()

        if ui_tools:
            chat_body["ui_tools"] = ui_tools

        monitoring_user_id = self._user_id
        chat_body["monitoring_providers"] = [
            connection.dict()
            for connection in get_monitoring_provider_connections(
                self.organization, monitoring_user_id
            )
        ]

        if monitoring_user_id is not None:
            available_monitoring_providers = get_available_monitoring_providers(
                self.organization,
                monitoring_user_id,
            )
            if available_monitoring_providers:
                chat_body["available_monitoring_providers"] = available_monitoring_providers

        # No random rollout here — Seer ANDs this with the persisted value from start_run,
        # so the start_run coin flip is the single source of truth.
        agent_run_options["is_context_engine_enabled"] = True

        if features.has(
            "organizations:seer-agent-source-code-search",
            self.organization,
            actor=self.user,
        ):
            agent_run_options["enable_frontend_code_search"] = True

        if features.has(
            "organizations:seer-explorer-thinking-summary",
            self.organization,
            actor=self.user,
        ):
            agent_run_options["enable_tool_summary"] = True

        if self._embed_widgets_enabled():
            agent_run_options["embed_widgets"] = get_embed_widgets(self.organization, self.user)

        if features.has(
            "organizations:seer-explorer-stream",
            self.organization,
            actor=self.user,
        ):
            agent_run_options["enable_streaming"] = True

        response = make_agent_chat_request(chat_body, viewer_context=self.viewer_context)

        if response.status >= 400:
            raise SeerApiError("Seer request failed", response.status)

        run.update(last_triggered_at=now())

        return run

    def get_run(
        self,
        run_id: int,
        blocking: bool = False,
        poll_interval: float = 2.0,
        poll_timeout: float = 600.0,
    ) -> SeerRunState:
        """
        Get the status/result of a Seer Agent session.

        Args:
            run_id: The run ID returned from start_run()
            blocking: If True, blocks until the run completes (with polling)
            poll_interval: Seconds between polls when blocking=True
            poll_timeout: Maximum seconds to wait when blocking=True

        Returns:
            SeerRunState: State object with blocks, status, and reconstructed artifacts.

        Raises:
            SeerApiError: If the Seer API request fails
            TimeoutError: If polling exceeds poll_timeout when blocking=True
        """
        if blocking:
            state = poll_until_done(
                run_id,
                self.organization,
                poll_interval,
                poll_timeout,
                viewer_context=self.viewer_context,
            )
        else:
            state = fetch_run_status(run_id, self.organization, viewer_context=self.viewer_context)

        return state

    def get_runs(
        self,
        *,
        accessible_project_ids: Collection[int],
        query: str = "",
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> QuerySet[SeerRun]:
        user_id = self._user_id
        queryset = queryset_for_query(query, self.organization, user_id)
        queryset = queryset.filter(
            Q(agent__project_id__isnull=True) | Q(agent__project_id__in=accessible_project_ids)
        )
        if start is not None:
            queryset = queryset.filter(last_triggered_at__gte=start)
        if end is not None:
            queryset = queryset.filter(last_triggered_at__lte=end)
        return queryset

    def latest_run(
        self,
        *,
        group_id: int | None = None,
        only_current_user: bool = True,
        sources: tuple[str, ...] | None = None,
    ) -> SeerAgentRun | None:
        """Most recent run for this source; ordering by last_triggered_at keeps a continued run current."""
        qs = SeerAgentRun.objects.filter(
            run__organization_id=self.organization.id,
            source__in=sources or (self.category_key or "",),
        )
        if only_current_user and self._user_id is not None:
            qs = qs.filter(run__user_id=self._user_id)
        if group_id is not None:
            qs = qs.filter(group_id=group_id)
        elif self.category_value is not None:
            qs = qs.filter(extras__category_value=self.category_value)
        return (
            qs.select_related("run")
            .filter(run__seer_run_state_id__isnull=False)
            .order_by("-run__last_triggered_at")
            .first()
        )

    def fetch_latest_run_state(
        self,
        *,
        group_id: int | None = None,
        only_current_user: bool = True,
        sources: tuple[str, ...] | None = None,
    ) -> SeerRunState | None:
        """The remote state of the latest live run mirror for this client, or None."""
        run = self.latest_run(
            group_id=group_id, only_current_user=only_current_user, sources=sources
        )
        if run is None:
            return None
        run_state_id = run.run.seer_run_state_id
        if run_state_id is None:
            return None
        return self.get_run(run_state_id)

    def get_repos(self, run_id: int, timeout: int | float | None = None) -> BaseHTTPResponse:
        body = AgentReposRequest(
            run_id=run_id,
            organization_id=self.organization.id,
        )
        return make_agent_repos_request(body, viewer_context=self.viewer_context, timeout=timeout)

    def push_changes(
        self,
        run_id: int,
        repo_name: str | None = None,
        blocking: bool = True,
        pr_description_suffix: str | None = None,
        ready_for_review: bool = True,
        verify_content: bool = False,
        poll_interval: float = 2.0,
        poll_timeout: float = 120.0,
        author: SeerCommitAuthor | None = None,
        allow_force_push: bool = True,
        source: str | None = None,
    ) -> SeerRunState | None:
        """
        Push code changes to PR(s) and wait for completion.

        Creates new PRs or updates existing ones with current file patches.
        Polls until all PR operations complete.

        Args:
            run_id: The run ID
            repo_name: Specific repo to push, or None for all repos with changes
            poll_interval: Seconds between polls
            poll_timeout: Maximum seconds to wait
            author: Git commit author; None lets Seer pick one
            allow_force_push: Overwrite the branch if it has commits Seer didn't push
            source: Stable caller-flow label, or None when unspecified; not the commit author

        Returns:
            SeerRunState: Final state with PR info

        Raises:
            TimeoutError: If polling exceeds timeout
            SeerApiError: If the Seer API request fails
            SeerPermissionError: If code generation is disabled for the organization
        """
        if not self.organization.get_option(
            "sentry:enable_seer_coding", default=ENABLE_SEER_CODING_DEFAULT
        ):
            raise SeerPermissionError("Code generation is disabled for this organization")

        # Trigger PR creation
        payload: dict[str, Any] = {
            "type": "create_pr",
            "source": source,
            "ready_for_review": ready_for_review,
            "verify_content": verify_content,
            "allow_force_push": allow_force_push,
            # Include an idempotency key in the request so that if
            # the request is retried by anything, it will not create duplicate PRs
            # This is regenerated per attempt to permit retries.
            "idempotency_key": uuid.uuid4().hex,
        }
        if repo_name:
            payload["repo_name"] = repo_name
        if pr_description_suffix:
            payload["pr_description_suffix"] = pr_description_suffix
        if author:
            payload["author"] = author
        if self.on_completion_hook:
            payload["on_completion_hook"] = extract_hook_definition(
                self.on_completion_hook, call_on_failure=self.hook_call_on_failure
            ).dict()
        update_body = AgentUpdateRequest(
            run_id=run_id,
            organization_id=self.organization.id,
            payload=payload,
        )
        response = make_agent_update_request(update_body, viewer_context=self.viewer_context)
        if response.status >= 400:
            raise SeerApiError("Seer request failed", response.status)

        if not blocking:
            return None

        # Poll until PR creation completes
        start_time = time.time()

        while True:
            state = fetch_run_status(run_id, self.organization, viewer_context=self.viewer_context)

            # Check if any PRs are still being created
            any_creating = any(
                pr.pr_creation_status == "creating" for pr in state.repo_pr_states.values()
            )

            if not any_creating:
                return state

            if time.time() - start_time > poll_timeout:
                raise TimeoutError(f"PR creation timed out after {poll_timeout}s")

            time.sleep(poll_interval)

    def launch_coding_agents(
        self,
        run_id: int,
        integration_id: int | None,
        prompt: str,
        repos: list[SeerRepoDefinition],
        branch_name_base: str = "seer",
        auto_create_pr: bool = False,
        provider: str | None = None,
        user_id: int | None = None,
        issue_short_id: str | None = None,
        issue_url: str | None = None,
    ) -> CodingAgentHandoffResult:
        """
        Launch coding agents for an agent run.

        This triggers coding agents (e.g., Cursor) to work on code changes.
        The caller provides the prompt and target repos.

        Args:
            run_id: The agent run ID (used to store coding agent state)
            integration_id: The coding agent integration ID (for org-installed integrations)
            prompt: The instruction/prompt for the coding agent
            repos: List of SeerRepoDefinition objects with full repo metadata
            branch_name_base: Base name for the branch (random suffix will be added)
            auto_create_pr: Whether to automatically create a PR when agent finishes
            provider: The coding agent provider (e.g., 'github_copilot') - alternative to integration_id
            user_id: The user ID (required for user-authenticated providers like GitHub Copilot)
            issue_short_id: Optional Sentry issue short ID for coding agent session naming
            issue_url: Optional full URL to the Sentry issue for linking in PRs

        Returns:
            Dictionary with 'successes' and 'failures' lists
        """
        return launch_coding_agents(
            organization=self.organization,
            integration_id=integration_id,
            run_id=run_id,
            prompt=prompt,
            repos=repos,
            branch_name_base=branch_name_base,
            auto_create_pr=auto_create_pr,
            provider=provider,
            user_id=user_id,
            issue_short_id=issue_short_id,
            issue_url=issue_url,
        )
