"""
Internal helpers for Seer Agent client.

This module contains implementation details that should not be imported directly.
Use the public client functions from client.py instead.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable, Collection, Mapping, Sequence
from typing import Any, Literal, NotRequired, TypedDict

import meteorjson as orjson
from django.conf import settings
from django.db import router, transaction
from django.db.models import Count
from django.http import HttpRequest
from django.utils.timezone import now
from rest_framework.request import Request
from urllib3 import BaseHTTPResponse, HTTPConnectionPool, Timeout
from urllib3.exceptions import MaxRetryError, ProtocolError
from urllib3.exceptions import TimeoutError as Urllib3TimeoutError

from sentry import features
from sentry.auth.principal import RequestPrincipal, acting_user
from sentry.constants import ObjectStatus
from sentry.hybridcloud.models.outbox import (
    CellOutbox,
    OutboxDatabaseError,
    OutboxFlushError,
    outbox_context,
)
from sentry.hybridcloud.outbox.category import OutboxCategory, OutboxScope
from sentry.hybridcloud.rpc.service import RpcException
from sentry.models.organization import Organization
from sentry.models.organizationmember import OrganizationMember
from sentry.models.project import Project
from sentry.net.http import connection_from_url
from sentry.organizations.services.organization.model import RpcOrganization
from sentry.seer.agent.client_models import SeerRunState
from sentry.seer.agent.model_selection import ModelSelection
from sentry.seer.autofix.utils import bulk_read_preferences_from_sentry_db
from sentry.seer.models import SeerApiError, SeerUnavailableError
from sentry.seer.models.run import SeerRun, SeerRunMirrorStatus, SeerRunType
from sentry.seer.scm_connect import get_seer_scm_integrations, openable_repositories
from sentry.seer.seer_setup import get_supported_scm_providers, has_seer_access_with_detail
from sentry.seer.signed_seer_api import SeerViewerContext, make_signed_seer_api_request
from sentry.users.services.user_option import user_option_service
from sentry.users.services.user_option.service import get_option_from_list
from sentry.utils import metrics
from sentry.utils.strings import strip_lone_surrogates

logger = logging.getLogger(__name__)

# urllib3 retries a failed connect up to 3 times, even for POSTs, and each try
# waits the full connect timeout. A short one keeps those tries well inside the
# 65s deadline of the tasks that call Seer, so a timeout reaches the task's own
# retry instead of the task being killed first.
agent_connection_pool = connection_from_url(
    settings.SEER_AUTOFIX_URL,
    timeout=Timeout(connect=5, read=settings.SEER_DEFAULT_TIMEOUT),
)


class AgentStateRequest(TypedDict):
    run_id: int
    organization_id: int


class RunsByIdsRequest(TypedDict):
    run_ids: list[int]


class UserOrgContextTeam(TypedDict):
    id: int
    slug: str


class UserOrgContextProject(TypedDict):
    id: int
    slug: str
    repos: list[dict[str, Any]]


class UserOrgContextScmProvider(TypedDict):
    """A source control account connected to the organization."""

    provider: str
    name: str
    repo_count: int


class UserOrgContext(TypedDict):
    org_slug: str
    user_id: NotRequired[int]
    user_ip: NotRequired[str | None]
    user_name: NotRequired[str | None]
    user_email: NotRequired[str | None]
    user_timezone: NotRequired[str | None]
    user_teams: NotRequired[list[UserOrgContextTeam]]
    user_projects: NotRequired[list[UserOrgContextProject]]
    all_org_projects: NotRequired[list[UserOrgContextProject]]
    scm_providers: NotRequired[list[UserOrgContextScmProvider]]


class SlackThread(TypedDict):
    integration_id: int
    channel_id: str
    thread_ts: str


class AgentChatRequest(TypedDict):
    organization_id: int
    billing_feature: NotRequired[int]
    query: str
    run_id: int | None
    insert_index: int | None
    retry_block_id: NotRequired[str]
    retry_input_revision: NotRequired[int]
    on_page_context: str | None
    external_idempotency_key: NotRequired[str]
    page_name: NotRequired[str | None]
    page_location: NotRequired[dict[str, Any] | None]
    slack_thread: NotRequired[SlackThread | None]
    slack_context: NotRequired[str | None]
    sent_at: NotRequired[list[str] | None]
    user_org_context: NotRequired[UserOrgContext | None]
    intelligence_level: NotRequired[str]
    reasoning_effort: NotRequired[str]
    model_selection: NotRequired[ModelSelection]
    is_interactive: NotRequired[bool]
    project_id: NotRequired[int]
    query_metadata: NotRequired[dict[str, str]]
    artifact_key: NotRequired[str]
    artifact_schema: NotRequired[dict[str, Any]]
    on_completion_hook: NotRequired[dict[str, Any]]
    category_key: NotRequired[str]
    category_value: NotRequired[str]
    metadata: NotRequired[dict[str, Any]]
    agent_run_options: NotRequired[dict[str, Any]]
    max_iterations: NotRequired[int]
    ui_tools: NotRequired[str | None]
    monitoring_providers: NotRequired[list[dict[str, Any]]]
    available_monitoring_providers: NotRequired[list[dict[str, Any]]]
    enable_turn_queue: NotRequired[bool]


class AgentUpdateRequest(TypedDict):
    run_id: int
    organization_id: int
    payload: NotRequired[dict[str, Any]]


class AgentPrStateRequest(TypedDict):
    organization_id: int
    provider: str
    pr_id: str


class AgentRunOptions(TypedDict):
    enable_code_mode_tools: NotRequired[Literal["off", "only"]]
    enable_assisted_query_code_mode: NotRequired[bool]
    enable_frontend_code_search: NotRequired[bool | None]
    is_context_engine_enabled: NotRequired[bool]
    enable_coding: NotRequired[bool]
    enable_write_pull_request: NotRequired[bool]
    enable_investigation_tools: NotRequired[bool]
    enable_inbox_tools: NotRequired[bool]
    enable_automation_tools: NotRequired[bool]
    enable_scm_connect_prompt: NotRequired[bool]
    code_mode_read_only: NotRequired[bool]
    enable_tool_summary: NotRequired[bool]
    embed_widgets: NotRequired[list[dict[str, Any]] | None]
    enable_streaming: NotRequired[bool]
    pin_to_pr_head: NotRequired[bool]


class SeerFeatureRunRequest(TypedDict):
    feature_id: str
    billing_feature: NotRequired[int]
    payload: dict[str, Any]
    agent_run_options: NotRequired[AgentRunOptions]
    user_org_context: NotRequired[UserOrgContext]
    monitoring_providers: NotRequired[list[dict[str, Any]]]
    referrer: str
    enable_turn_queue: NotRequired[bool]


class SeerFeatureRunWireRequest(SeerFeatureRunRequest):
    """As sent to Seer: the outbox handler stamps the SeerRun uuid fields."""

    ref: str
    external_idempotency_key: str


class AgentReposRequest(TypedDict):
    run_id: int
    organization_id: int


def make_agent_state_request(
    body: AgentStateRequest,
    connection_pool: HTTPConnectionPool | None = None,
    viewer_context: SeerViewerContext | None = None,
) -> BaseHTTPResponse:
    return make_signed_seer_api_request(
        connection_pool or agent_connection_pool,
        "/v1/automation/explorer/state",
        body=orjson.dumps(body, option=orjson.OPT_NON_STR_KEYS),
        viewer_context=viewer_context,
    )


def make_runs_by_ids_request(
    body: RunsByIdsRequest,
    connection_pool: HTTPConnectionPool | None = None,
    viewer_context: SeerViewerContext | None = None,
) -> BaseHTTPResponse:
    return make_signed_seer_api_request(
        connection_pool or agent_connection_pool,
        "/v1/automation/explorer/runs/by-ids",
        body=orjson.dumps(body),
        viewer_context=viewer_context,
    )


def make_agent_repos_request(
    body: AgentReposRequest,
    connection_pool: HTTPConnectionPool | None = None,
    viewer_context: SeerViewerContext | None = None,
    timeout: int | float | None = None,
) -> BaseHTTPResponse:
    return make_signed_seer_api_request(
        connection_pool or agent_connection_pool,
        "/v1/automation/explorer/repos",
        body=orjson.dumps(body, option=orjson.OPT_NON_STR_KEYS),
        timeout=timeout,
        viewer_context=viewer_context,
    )


def make_agent_chat_request(
    body: AgentChatRequest,
    connection_pool: HTTPConnectionPool | None = None,
    viewer_context: SeerViewerContext | None = None,
) -> BaseHTTPResponse:
    return make_signed_seer_api_request(
        connection_pool or agent_connection_pool,
        "/v1/automation/explorer/chat",
        body=orjson.dumps(body, option=orjson.OPT_NON_STR_KEYS),
        viewer_context=viewer_context,
    )


def make_agent_update_request(
    body: AgentUpdateRequest,
    connection_pool: HTTPConnectionPool | None = None,
    viewer_context: SeerViewerContext | None = None,
) -> BaseHTTPResponse:
    return make_signed_seer_api_request(
        connection_pool or agent_connection_pool,
        "/v1/automation/explorer/update",
        body=orjson.dumps(body, option=orjson.OPT_NON_STR_KEYS),
        viewer_context=viewer_context,
    )


def make_agent_state_pr_request(
    body: AgentPrStateRequest,
    connection_pool: HTTPConnectionPool | None = None,
    viewer_context: SeerViewerContext | None = None,
) -> BaseHTTPResponse:
    return make_signed_seer_api_request(
        connection_pool or agent_connection_pool,
        "/v1/automation/explorer/state/pr",
        body=orjson.dumps(body, option=orjson.OPT_NON_STR_KEYS),
        viewer_context=viewer_context,
    )


def make_feature_run_request(
    body: SeerFeatureRunWireRequest,
    connection_pool: HTTPConnectionPool | None = None,
    viewer_context: SeerViewerContext | None = None,
) -> BaseHTTPResponse:
    return make_signed_seer_api_request(
        connection_pool or agent_connection_pool,
        "/v1/automation/agent/feature/run",
        body=orjson.dumps(body, option=orjson.OPT_NON_STR_KEYS),
        viewer_context=viewer_context,
    )


def _sanitize_json_strings(payload: dict[str, Any]) -> dict[str, Any]:
    """Postgres jsonb rejects \\u0000 and lone surrogates, which show up in run
    bodies built from customer event data (e.g. exception titles). The outbox
    payload is a JSONField, so scrub strings recursively before saving."""

    def scrub(value: object) -> object:
        if isinstance(value, str):
            return strip_lone_surrogates(value).replace("\x00", "")
        if isinstance(value, dict):
            return {scrub(k): scrub(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [scrub(v) for v in value]
        return value

    return {k: scrub(v) for k, v in payload.items()}


def enqueue_seer_run(
    *,
    organization: Organization,
    run_type: SeerRunType,
    body: Mapping[str, Any],
    viewer_context: SeerViewerContext | None,
    user_id: int | None = None,
    referrer: str | None = None,
    flush: bool = True,
    on_run_created: Callable[[SeerRun], None] | None = None,
) -> SeerRun:
    """Create the SeerRun mirror and enqueue the SEER_RUN_CREATE outbox that
    dispatches it to Seer. The outbox handler stamps run-derived fields on the
    body at dispatch, so callers pass a static body here.

    on_run_created(run), if given, runs in the same transaction right after the
    SeerRun is created — use it to create associated rows atomically with the run
    (e.g. SeerAgentRun).

    flush=True: drain inline; a dispatch failure surfaces synchronously
    (mirror -> FAILED, raises SeerApiError, no retry). flush=False: leave the row
    for the async outbox runner to drain and retry.
    """
    try:
        with outbox_context(transaction.atomic(using=router.db_for_write(SeerRun)), flush=flush):
            run = SeerRun.objects.create(
                organization=organization,
                user_id=user_id,
                type=run_type,
                referrer=referrer,
                last_triggered_at=now(),
            )
            if on_run_created is not None:
                on_run_created(run)
            CellOutbox(
                shard_scope=OutboxScope.SEER_SCOPE,
                shard_identifier=run.id,
                category=OutboxCategory.SEER_RUN_CREATE,
                object_identifier=run.id,
                payload=_sanitize_json_strings(
                    {
                        "body": dict(body),
                        "viewer_context": dict(viewer_context) if viewer_context else None,
                    }
                ),
            ).save()
    except (OutboxFlushError, OutboxDatabaseError):
        metrics.incr("seer.outbox_flush_error", tags={"type": run_type.value})
        logger.exception(
            "seer.run_create.outbox_flush_error",
            extra={
                "organization_id": organization.id,
                "seer_run_id": run.id,
                "seer_run_uuid": str(run.uuid),
                "type": run_type.value,
            },
        )
        run.mirror_status = SeerRunMirrorStatus.FAILED
        run.save(update_fields=["mirror_status"])
        raise SeerApiError("Outbox flush failed for SeerRun", 500)

    if not flush:
        return run

    run.refresh_from_db()
    if run.mirror_status != SeerRunMirrorStatus.LIVE or run.seer_run_state_id is None:
        if run.mirror_status == SeerRunMirrorStatus.FAILED:
            detail = "Seer run failed during outbox drain"
        elif run.seer_run_state_id is None:
            detail = "Seer run did not mirror during outbox drain"
        else:
            detail = f"Seer run in unexpected state after outbox drain: {run.mirror_status}"
        raise SeerApiError(detail, 500)
    return run


def get_agent_state_from_pr_id(
    organization_id: int, provider: str, pr_id: int | str
) -> SeerRunState | None:
    """
    Look up the Seer run that owns a pull request, or None if there isn't one.

    A server error or a timeout raises ``SeerUnavailableError`` so the calling
    task can try again later.
    """
    body = AgentPrStateRequest(organization_id=organization_id, provider=provider, pr_id=str(pr_id))
    try:
        response = make_agent_state_pr_request(body)
    except (Urllib3TimeoutError, MaxRetryError, ProtocolError) as e:
        metrics.incr("seer.agent.state_from_pr", tags={"outcome": "unreachable"})
        raise SeerUnavailableError("Seer request did not complete", 504) from e

    if response.status >= 500:
        metrics.incr("seer.agent.state_from_pr", tags={"outcome": "unavailable"})
        raise SeerUnavailableError("Seer request failed", response.status)

    if response.status == 404:
        metrics.incr("seer.agent.state_from_pr", tags={"outcome": "no_run_for_org"})
        return None

    if response.status >= 400:
        metrics.incr("seer.agent.state_from_pr", tags={"outcome": "error"})
        raise SeerApiError("Seer request failed", response.status)

    result = response.json()
    if not result:
        metrics.incr("seer.agent.state_from_pr", tags={"outcome": "empty_response"})
        return None

    session = result.get("session")
    if session is None:
        metrics.incr("seer.agent.state_from_pr", tags={"outcome": "no_run_for_pr"})
        return None

    metrics.incr("seer.agent.state_from_pr", tags={"outcome": "found"})
    return SeerRunState(**session)


def has_seer_agent_access_with_detail(
    organization: Organization | RpcOrganization,
    actor: RequestPrincipal | None = None,
) -> tuple[bool, str | None]:
    """
    Check if the actor has access to Seer Agent.

    This wraps has_seer_access_with_detail with an additional check for the
    seer-explorer feature flag and open team membership.

    Returns:
        tuple[bool, str | None]: (has_access, error_message)
    """
    has_access, error = has_seer_access_with_detail(organization)
    if not has_access:
        return False, error

    if not features.has("organizations:seer-explorer", organization, actor=actor):
        return False, "Feature flag not enabled"

    # Check open team membership (the agent requires this for context)
    if not organization.flags.allow_joinleave:
        return (
            False,
            "Organization does not have open team membership enabled. Seer requires this to aggregate context across all projects and allow members to ask questions freely.",
        )

    return True, None


def _collect_scm_providers(organization: Organization) -> list[UserOrgContextScmProvider]:
    """The source control accounts Seer can open repositories from, most repositories first."""
    providers = get_supported_scm_providers(organization)
    integrations = get_seer_scm_integrations(organization.id, providers)
    if not integrations:
        return []
    repo_counts = {
        row["integration_id"]: row["repo_count"]
        for row in openable_repositories(organization.id, providers)
        .filter(integration_id__in=[integration.id for integration in integrations])
        .values("integration_id")
        .annotate(repo_count=Count("id"))
    }
    scm_providers = [
        UserOrgContextScmProvider(
            provider=integration.provider,
            name=integration.get_provider().get_account_path(integration),
            repo_count=repo_counts.get(integration.id, 0),
        )
        for integration in integrations
    ]
    return sorted(
        # A GitLab integration that never recorded its group's URL has no path to name it by.
        (scm for scm in scm_providers if scm["name"]),
        key=lambda scm: (-scm["repo_count"], scm["name"]),
    )


def collect_user_org_context(
    user: RequestPrincipal | None,
    organization: Organization,
    request: HttpRequest | Request | None = None,
    *,
    include_projects_and_teams: bool = True,
    include_scm_providers: bool = False,
    priority_project_repo_ids: Collection[int] = (),
) -> UserOrgContext:
    """Collect sender context and optionally the organization's projects, teams and SCM accounts."""
    context = UserOrgContext(org_slug=organization.slug)
    sender = acting_user(user) if user is not None else None

    if include_scm_providers:
        try:
            context["scm_providers"] = _collect_scm_providers(organization)
        except RpcException:
            logger.exception(
                "seer.agent.collect_scm_providers_failed",
                extra={"organization_id": organization.id},
            )

    if include_projects_and_teams:
        all_projects = Project.objects.filter(
            organization=organization, status=ObjectStatus.ACTIVE
        ).values("id", "slug")
        prefs_by_pid = bulk_read_preferences_from_sentry_db(
            organization.id,
            [p["id"] for p in all_projects],
            limit_repos=True,
            priority_project_repo_ids=priority_project_repo_ids,
        )
        repos_by_pid = {
            str(pid): [repo.dict() for repo in pref.repositories]
            for pid, pref in prefs_by_pid.items()
        }
        context["all_org_projects"] = [
            {"id": p["id"], "slug": p["slug"], "repos": repos_by_pid.get(str(p["id"])) or []}
            for p in all_projects
        ]
        if sender is None:
            return context

        try:
            member = OrganizationMember.objects.get(organization=organization, user_id=sender.id)
        except OrganizationMember.DoesNotExist:
            # A superuser accessing another organization may not be a member.
            logger.warning(
                "User attempted to access Seer Agent for organization they are not a member of",
                extra={
                    "user_id": sender.id,
                    "organization_id": organization.id,
                    "organization_slug": organization.slug,
                },
            )
            return context
        context["user_teams"] = [{"id": t.id, "slug": t.slug} for t in member.get_teams()]
        my_projects = (
            Project.objects.filter(
                organization=organization,
                teams__organizationmember__user_id=sender.id,
                status=ObjectStatus.ACTIVE,
            )
            .distinct()
            .values("id", "slug")
        )
        context["user_projects"] = [
            {"id": p["id"], "slug": p["slug"], "repos": repos_by_pid.get(str(p["id"])) or []}
            for p in my_projects
        ]

    if sender is not None:
        user_options = user_option_service.get_many(
            filter={"user_ids": [sender.id], "key": "timezone"}
        )
        context["user_id"] = sender.id
        context["user_email"] = sender.email
        context["user_timezone"] = get_option_from_list(user_options, key="timezone")
        context["user_ip"] = request.META.get("REMOTE_ADDR") if request is not None else None
        if sender.name.strip():
            context["user_name"] = sender.name
    return context


def fetch_run_status(
    run_id: int,
    organization: Organization,
    viewer_context: SeerViewerContext | None = None,
) -> SeerRunState:
    """Fetch current run status from Seer."""
    body = AgentStateRequest(run_id=run_id, organization_id=organization.id)
    response = make_agent_state_request(body, viewer_context=viewer_context)

    if response.status >= 400:
        raise SeerApiError("Seer request failed", response.status)
    data = response.json()

    session = data.get("session")
    if not session:
        raise ValueError(f"No session found for run_id {run_id}")

    return SeerRunState(**session)


def fetch_run_statuses(
    run_state_ids: Sequence[int],
    organization: Organization,
    viewer_context: SeerViewerContext | None = None,
) -> dict[int, str]:
    """Batch-fetch live Explorer run statuses. Best-effort: returns {} on failure."""
    if not run_state_ids:
        return {}
    try:
        response = make_runs_by_ids_request(
            {"run_ids": list(run_state_ids)},
            viewer_context=viewer_context or SeerViewerContext(organization_id=organization.id),
        )
        if response.status >= 400:
            logger.warning("seer.run_statuses.error", extra={"status": response.status})
            return {}
        data = response.json()
        return {
            int(run_id): run["status"]
            for run_id, run in data.get("data", {}).items()
            if run.get("status") is not None
        }
    except Exception:
        logger.warning("seer.run_statuses.request_failed", exc_info=True)
        return {}


def poll_until_done(
    run_id: int,
    organization: Organization,
    poll_interval: float,
    poll_timeout: float,
    viewer_context: SeerViewerContext | None = None,
) -> SeerRunState:
    """Poll the run status until completion, error, awaiting_user_input, or timeout."""
    start_time = time.time()

    while True:
        result = fetch_run_status(run_id, organization, viewer_context=viewer_context)

        # Check if run is complete
        if result.status in ("completed", "error", "awaiting_user_input"):
            return result

        # Check timeout
        elapsed = time.time() - start_time
        if elapsed >= poll_timeout:
            logger.warning(
                "Seer Agent run polling timed out",
                extra={"run_id": run_id, "elapsed": elapsed},
            )
            raise TimeoutError(f"Seer run {run_id} polling exceeded {poll_timeout}s")

        # Wait before next poll
        time.sleep(poll_interval)


_WILDCARD_LABEL_MAP = {
    "\uf00dDoesNotContain\uf00d": " does not contain ",
    "\uf00dDoesNotStartWith\uf00d": " does not start with ",
    "\uf00dDoesNotEndWith\uf00d": " does not end with ",
    "\uf00dContains\uf00d": " contains ",
    "\uf00dStartsWith\uf00d": " starts with ",
    "\uf00dEndsWith\uf00d": " ends with ",
}

_ESCAPED_WILDCARD_RE = re.compile(r"\\uf00d", re.IGNORECASE)


def _normalize_wildcard_operators(text: str) -> str:
    """Replace U+F00D-delimited wildcard operators with readable labels."""
    text = _ESCAPED_WILDCARD_RE.sub("\uf00d", text)
    for pattern, label in _WILDCARD_LABEL_MAP.items():
        text = text.replace(pattern, label)
    return text


def _render_node(node: dict[str, Any], depth: int) -> str:
    """Recursively render an LLMContextSnapshot node and its children as markdown."""
    heading = "#" * min(depth + 1, 6)
    lines = [f"{heading} {(node.get('nodeType') or 'unknown').capitalize()}"]

    data = node.get("data")
    if isinstance(data, dict):
        for key, value in data.items():
            lines.append(f"- **{key}**: {orjson.dumps(value).decode()}")
    elif data is not None:
        lines.append(f"- {orjson.dumps(data).decode()}")

    for child in node.get("children", []):
        lines.append(_render_node(child, depth + 1))

    return "\n".join(lines)


_MAX_ROOT_NODES = 10


def _get_priority(node: dict[str, Any]) -> int:
    priority = node.get("priority")
    return priority if isinstance(priority, int) else 0


def _render_location(location: Any) -> str:
    """Render the snapshot's location block, or "" when it carries nothing.

    Seer also receives `page_location` as a structured field and renders it there;
    this keeps it in the markdown too so a client that only sends the snapshot is
    not silently missing it. Every field is optional.
    """
    if not isinstance(location, dict):
        return ""

    lines = []
    for label, key in (("URL", "url"), ("Route", "name")):
        value = location.get(key)
        if isinstance(value, str) and value:
            lines.append(f"- **{label}**: {value}")
    for label, key in (("Route params", "params"), ("Query params", "query")):
        value = location.get(key)
        if isinstance(value, dict) and value:
            lines.append(f"- **{label}**: {orjson.dumps(value).decode()}")

    if not lines:
        return ""

    return "## Current Page\n" + "\n".join(lines) + "\n\n"


def snapshot_to_markdown(snapshot: dict[str, Any]) -> str:
    """Convert an LLMContextSnapshot dict to a markdown string.

    Expected shape: ``{"version": int, "nodes": [{"nodeType": str, "priority": int, "data": ..., "children": [...]}]}``
    The top-level nodes list may contain multiple root nodes (e.g. a dashboard
    and a widget-builder sidebar rendered as siblings).  Nodes are sorted by
    ``priority`` (descending, default 0) and only nodes at the highest
    priority level are rendered.  At most ``_MAX_ROOT_NODES`` are emitted to
    guard against runaway token usage.
    """
    nodes = snapshot.get("nodes", [])
    location = _render_location(snapshot.get("location"))
    if not nodes:
        # Most routes register no nodes, but they still know where the user is —
        # returning "" here would throw that away.
        return location
    sorted_nodes = sorted(nodes, key=_get_priority, reverse=True)
    top_priority = _get_priority(sorted_nodes[0])
    selected = [n for n in sorted_nodes if _get_priority(n) == top_priority][:_MAX_ROOT_NODES]
    preamble = (
        "> This is a structured summary of the page the user is viewing, not an exact screenshot.\n"
    )
    result = location + preamble + "\n".join(_render_node(node, 0) for node in selected)
    return _normalize_wildcard_operators(result)


def chat_prompt_to_markdown(chat_prompt: str, context: Any) -> str:
    """Render an "Ask Seer" prompt and its context as a page-context section.

    It is appended to `on_page_context`, so it reaches the agent as untrusted page data.
    """
    lines = [
        "## Chat Prompt",
        "The user was shown this question in the UI and is replying to it:",
        *(f"> {line}" for line in chat_prompt.splitlines()),
    ]
    if context is not None:
        lines.append(_render_node({"nodeType": "chat prompt context", "data": context}, 2))
    return "\n".join(lines)
