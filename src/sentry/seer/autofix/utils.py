import logging
from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal, NotRequired, TypedDict, assert_never

import meteorjson as orjson
import sentry_sdk
from django.conf import settings
from django.db import router, transaction
from django.db.models import Q, QuerySet
from pydantic import BaseModel
from urllib3 import BaseHTTPResponse, HTTPConnectionPool

from sentry import features, options, projectoptions, ratelimits
from sentry.constants import (
    AUTO_OPEN_PRS_DEFAULT,
    AUTOFIX_AUTOMATION_TUNING_DEFAULT,
    SEER_AUTOMATED_RUN_STOPPING_POINT_DEFAULT,
    DataCategory,
    ObjectStatus,
)
from sentry.integrations.models.repository_project_path_config import RepositoryProjectPathConfig
from sentry.issues.auto_source_code_config.code_mapping import (
    convert_stacktrace_frame_path_to_source_path,
    get_sorted_code_mapping_configs,
)
from sentry.issues.grouptype import (
    GroupCategory,
    ReplayRageClickType,
    get_group_types_by_category,
)
from sentry.models.group import Group
from sentry.models.options.organization_option import OrganizationOption
from sentry.models.options.project_option import ProjectOption
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.models.projectrepository import (
    SOURCE_PRIORITY,
    ProjectRepository,
    ProjectRepositorySource,
)
from sentry.models.repository import Repository
from sentry.net.http import connection_from_url
from sentry.projectoptions.defaults import SEER_PROJECT_PREFERENCE_OPTION_KEYS
from sentry.seer.autofix.constants import (
    AutofixAutomationTuningSettings,
    AutofixStatus,
    CodingAgentStatus,
)
from sentry.seer.models import (
    AutofixHandoffPoint,
    BranchOverride,
    SeerAutomationHandoffConfiguration,
    SeerCodeMapping,
    SeerProjectPreference,
    SeerRepoDefinition,
)
from sentry.seer.models.project_repository import (
    SeerProjectRepository,
    SeerProjectRepositoryBranchOverride,
)
from sentry.seer.seer_setup import get_supported_scm_providers
from sentry.seer.signed_seer_api import SeerViewerContext, make_signed_seer_api_request
from sentry.utils.cache import cache
from sentry.utils.event_frames import (
    EventFrame,
    find_stack_frames,
    get_sdk_name,
    try_munge_frame_path,
)
from sentry.utils.outcomes import Outcome, track_outcome

logger = logging.getLogger(__name__)


class AutofixIssue(TypedDict):
    id: int
    title: str
    short_id: NotRequired[str | None]


class AutofixStoppingPoint(StrEnum):
    ROOT_CAUSE = "root_cause"
    SOLUTION = "solution"
    CODE_CHANGES = "code_changes"
    OPEN_PR = "open_pr"


SEAT_BASED_STOPPING_POINTS: frozenset[AutofixStoppingPoint] = frozenset(
    {
        AutofixStoppingPoint.CODE_CHANGES,
        AutofixStoppingPoint.OPEN_PR,
        AutofixStoppingPoint.ROOT_CAUSE,
    }
)

USAGE_BASED_STOPPING_POINTS: frozenset[AutofixStoppingPoint] = SEAT_BASED_STOPPING_POINTS | {
    AutofixStoppingPoint.SOLUTION,
}


def extract_api_error_message(response: Any) -> str | None:
    # Anthropic returns {"error": {"type": "...", "message": "..."}}; others
    # (OpenAI, GitHub, Stripe) use one of "error.message" or top-level "message".
    if response is None:
        return None
    try:
        body = response.json()
    except (ValueError, AttributeError):
        return None
    if not isinstance(body, dict):
        return None
    error = body.get("error")
    if isinstance(error, dict):
        message = error.get("message")
        if isinstance(message, str) and message:
            return message
    message = body.get("message")
    if isinstance(message, str) and message:
        return message
    return None


def get_valid_automated_run_stopping_points(
    organization: Organization,
) -> frozenset[AutofixStoppingPoint]:
    """Return the set of stopping points valid for an org's billing tier."""
    if is_seer_seat_or_token_billed_enabled(organization):
        return SEAT_BASED_STOPPING_POINTS
    return USAGE_BASED_STOPPING_POINTS


class AutofixRequest(BaseModel):
    organization_id: int
    project_id: int
    issue: AutofixIssue
    repos: list[SeerRepoDefinition]

    class Config:
        extra = "allow"


class FileChange(BaseModel):
    path: str
    content: str | None = None
    is_deleted: bool = False


class CodingAgentResult(BaseModel):
    description: str
    repo_provider: str
    repo_full_name: str
    pr_number: int | None = None
    pr_url: str | None = None
    branch_name: str | None = None


class CodingAgentProviderType(StrEnum):
    CURSOR_BACKGROUND_AGENT = "cursor_background_agent"
    GITHUB_COPILOT_AGENT = "github_copilot_agent"
    CLAUDE_CODE_AGENT = "claude_code_agent"


class AutomationCodingAgent(StrEnum):
    SEER = "seer"
    CURSOR = CodingAgentProviderType.CURSOR_BACKGROUND_AGENT
    CLAUDE = CodingAgentProviderType.CLAUDE_CODE_AGENT


class CodingAgentState(BaseModel):
    id: str
    status: CodingAgentStatus = CodingAgentStatus.PENDING
    agent_url: str | None = None
    provider: CodingAgentProviderType
    name: str
    started_at: datetime
    results: list[CodingAgentResult] = []
    integration_id: int | None = None


class CodebaseState(BaseModel):
    repo_external_id: str | None = None
    file_changes: list[FileChange] = []
    is_readable: bool | None = None
    is_writeable: bool | None = None


class AutofixState(BaseModel):
    run_id: int
    request: AutofixRequest
    updated_at: datetime
    status: AutofixStatus
    actor_ids: list[str] | None = None
    codebases: dict[str, CodebaseState] = {}
    steps: list[dict[str, Any]] = []
    coding_agents: dict[str, CodingAgentState] = {}

    class Config:
        extra = "allow"


class CodingAgentStateUpdate(BaseModel):
    status: CodingAgentStatus | None = None
    agent_url: str | None = None
    results: list[CodingAgentResult] | None = None


class CodingAgentStateUpdateRequest(BaseModel):
    agent_id: str
    updates: CodingAgentStateUpdate


autofix_connection_pool = connection_from_url(
    settings.SEER_AUTOFIX_URL,
    timeout=settings.SEER_DEFAULT_TIMEOUT,
)


class StoreCodingAgentStatesRequest(TypedDict):
    run_id: int
    coding_agent_states: list[dict[str, Any]]


def make_update_coding_agent_state_request(
    body: CodingAgentStateUpdateRequest,
    connection_pool: HTTPConnectionPool | None = None,
    timeout: int | float | None = None,
    viewer_context: SeerViewerContext | None = None,
) -> BaseHTTPResponse:
    return make_signed_seer_api_request(
        connection_pool or autofix_connection_pool,
        "/v1/automation/coding-agent/state/update",
        body=orjson.dumps(body.dict(exclude_none=True)),
        timeout=timeout,
        viewer_context=viewer_context,
    )


class MatchDelegatedAgentPrRequest(BaseModel):
    organization_id: int
    pull_request_id: int
    pr_url: str
    repo: SeerRepoDefinition
    head_branch: str
    provider: str
    group_ids: list[int]


def make_match_coding_agent_pr_request(
    body: MatchDelegatedAgentPrRequest,
    connection_pool: HTTPConnectionPool | None = None,
    timeout: int | float | None = None,
    viewer_context: SeerViewerContext | None = None,
) -> BaseHTTPResponse:
    return make_signed_seer_api_request(
        connection_pool or autofix_connection_pool,
        "/v1/pr-metrics/delegated-agent-match",
        body=orjson.dumps(body.dict(exclude_none=True)),
        timeout=timeout,
        viewer_context=viewer_context,
    )


class DelegatedAgentMatch(BaseModel):
    """A match resolved synchronously by ``/v1/pr-metrics/delegated-agent-match``.

    Returned as a ``200`` body when a match is found. Seer returns ``202`` when
    a match is not found. ``match_path`` isn't consumed on the Sentry side today;
    it's kept here to mirror the full wire contract.
    """

    run_id: int
    agent_id: str
    signal_type: str
    match_path: str


def make_store_coding_agent_states_request(
    body: StoreCodingAgentStatesRequest,
    connection_pool: HTTPConnectionPool | None = None,
    timeout: int | float | None = None,
    viewer_context: SeerViewerContext | None = None,
) -> BaseHTTPResponse:
    return make_signed_seer_api_request(
        connection_pool or autofix_connection_pool,
        "/v1/automation/coding-agent/state/set",
        body=orjson.dumps(body),
        timeout=timeout,
        viewer_context=viewer_context,
    )


def get_org_default_seer_automation_handoff(
    organization: Organization,
) -> tuple[str, SeerAutomationHandoffConfiguration | None]:
    """Get the default stopping point and automation handoff for a seat-based organization."""
    stopping_point = organization.get_option(
        "sentry:default_automated_run_stopping_point", SEER_AUTOMATED_RUN_STOPPING_POINT_DEFAULT
    )
    # Guard against stored stopping points that are no longer valid.
    if stopping_point not in SEAT_BASED_STOPPING_POINTS:
        stopping_point = SEER_AUTOMATED_RUN_STOPPING_POINT_DEFAULT

    auto_open_prs = organization.get_option("sentry:auto_open_prs", AUTO_OPEN_PRS_DEFAULT)

    automation_handoff: SeerAutomationHandoffConfiguration | None = None
    coding_agent = organization.get_option("sentry:seer_default_coding_agent")
    coding_agent_integration_id = organization.get_option(
        "sentry:seer_default_coding_agent_integration_id"
    )
    if coding_agent and coding_agent != "seer" and coding_agent_integration_id is not None:
        automation_handoff = SeerAutomationHandoffConfiguration(
            handoff_point=AutofixHandoffPoint.ROOT_CAUSE,
            target=coding_agent,
            integration_id=coding_agent_integration_id,
            auto_create_pr=auto_open_prs,
        )
    # If Seer agent and auto open PRs, we can run up to open_pr.
    elif auto_open_prs:
        stopping_point = "open_pr"
    # If Seer agent and no auto open PRs, we shouldn't go past code_changes.
    elif stopping_point == "open_pr":
        stopping_point = "code_changes"

    return stopping_point, automation_handoff


def deduplicate_repositories(
    repositories: Iterable[dict[str, Any]], *, key_by_org_id: bool = False
) -> list[dict[str, Any]]:
    """Deduplicate repositories by provider/external_id, optionally scoped by org_id."""

    deduplicated = []
    seen_keys = set()
    for repo in repositories:
        unique_repo_key = (
            repo.get("organization_id") if key_by_org_id else None,
            str(repo.get("provider", "")).removeprefix("integrations:"),
            repo.get("external_id"),
        )
        if unique_repo_key in seen_keys:
            continue

        deduplicated.append(repo)
        seen_keys.add(unique_repo_key)

    return deduplicated


def write_preference_to_sentry_db(preference: SeerProjectPreference) -> None:
    """Write a single Seer project preference to ProjectOption and SeerProjectRepository.
    Replaces the project's existing SeerProjectRepository rows.
    TODO(AIML-2753): Add support for writing autofix_automation_tuning"""
    with transaction.atomic(using=router.db_for_write(SeerProjectRepository)):
        # Only delete SeerProjectRepository for active repos.
        SeerProjectRepository.objects.filter(
            project_repository__project_id=preference.project_id,
            project_repository__repository__status=ObjectStatus.ACTIVE,
        ).delete()

        all_repo_ids = {
            repo_def.repository_id
            for repo_def in preference.repositories
            if repo_def.repository_id is not None
        }
        active_repo_ids = (
            set(
                Repository.objects.filter(
                    id__in=all_repo_ids, status=ObjectStatus.ACTIVE
                ).values_list("id", flat=True)
            )
            if all_repo_ids
            else set()
        )

        # Collect project repos to create.
        project_repos_to_create: list[tuple[int, SeerProjectRepository]] = []
        overrides_by_repo_id: dict[int, list[BranchOverride]] = {}
        for repo_def in preference.repositories:
            if repo_def.repository_id is None:
                sentry_sdk.capture_message(
                    "SeerRepoDefinition missing repository_id at write time",
                    level="error",
                    extras={
                        "project_id": preference.project_id,
                        "organization_id": preference.organization_id,
                        "external_id": repo_def.external_id,
                    },
                )
                continue

            # Only create new project repos for active repos.
            if repo_def.repository_id not in active_repo_ids:
                continue

            project_repos_to_create.append(
                (
                    repo_def.repository_id,
                    SeerProjectRepository(
                        branch_name=repo_def.branch_name,
                        instructions=repo_def.instructions,
                    ),
                )
            )

            if repo_def.branch_overrides:
                overrides_by_repo_id[repo_def.repository_id] = repo_def.branch_overrides

        if project_repos_to_create:
            for repository_id, spr in project_repos_to_create:
                spr.project_repository, _ = ProjectRepository.objects.get_or_create_with_source(
                    project_id=preference.project_id,
                    repository_id=repository_id,
                    source=ProjectRepositorySource.SEER_PREFERENCE,
                )

            created_project_repos = SeerProjectRepository.objects.bulk_create(
                [spr for _, spr in project_repos_to_create]
            )

            # Create branch overrides using the created project repos.
            overrides_to_create: list[SeerProjectRepositoryBranchOverride] = []
            for seer_project_repo in created_project_repos:
                repository_id = seer_project_repo.project_repository.repository_id
                for override in overrides_by_repo_id.get(repository_id, []):
                    overrides_to_create.append(
                        SeerProjectRepositoryBranchOverride(
                            seer_project_repository=seer_project_repo,
                            tag_name=override.tag_name,
                            tag_value=override.tag_value,
                            branch_name=override.branch_name,
                        )
                    )
            SeerProjectRepositoryBranchOverride.objects.bulk_create(overrides_to_create)

        # Write ProjectOptions last so cache updates happen after repo DB writes succeed
        # (cache cannot be rolled back by the transaction).
        update = SeerProjectSettingsUpdate()

        if preference.automated_run_stopping_point is not None:
            update["stopping_point"] = preference.automated_run_stopping_point

        if preference.automation_handoff is not None:
            update["agent"] = AutomationCodingAgent(preference.automation_handoff.target)
            update["integration_id"] = preference.automation_handoff.integration_id
            update["auto_create_pr"] = preference.automation_handoff.auto_create_pr
        else:
            update["agent"] = AutomationCodingAgent.SEER

        update_seer_project_settings([preference.project_id], update)


def clear_preference_automation_handoff(project: Project) -> None:
    """Atomically clear a project's automation handoff settings."""
    ProjectOption.objects.filter(
        project=project,
        key__in=[
            "sentry:seer_automation_handoff_point",
            "sentry:seer_automation_handoff_target",
            "sentry:seer_automation_handoff_integration_id",
        ],
    ).delete()


def get_repo_url_path(repo: Repository) -> str:
    """Return the URL-safe owner/name path for a repository.

    For GitLab, ``repo.name`` is ``name_with_namespace`` (the human-readable
    display name, e.g. ``"My Group / My Project"`` — with spaces).  The
    URL-safe equivalent is stored in ``repo.config["path"]``
    (``path_with_namespace``, e.g. ``"my-group/my-project"``).

    For GitHub and all other providers, ``repo.name`` is already the
    URL-safe ``owner/repo`` string, so we return it unchanged.

    Raises ``ValueError`` for a GitLab repo missing ``config["path"]``. This
    should never happen in practice (every GitLab repo we store has the path
    populated), so we fail loudly rather than silently falling back to the
    space-containing display name, which would produce broken URLs / 404s.
    """
    if repo.provider == "integrations:gitlab":
        path = repo.config.get("path")
        if not path:
            raise ValueError(
                f"GitLab repository {repo.id} is missing config['path'] (path_with_namespace)"
            )
        return path
    return repo.name


def get_token_based_billing_repo_filter(
    organization: Organization,
    prefix: Literal["", "repository__", "projectrepository__repository__"] = "",
) -> Q:
    """Filter for repos Seer can use under token-based billing. prefix is the lookup path to Repository."""
    return Q(
        **{
            f"{prefix}organization_id": organization.id,
            f"{prefix}status": ObjectStatus.ACTIVE,
            f"{prefix}provider__in": get_supported_scm_providers(organization),
            f"{prefix}integration_id__isnull": False,
            f"{prefix}external_id__isnull": False,
        }
    ) & ~Q(**{f"{prefix}external_id": ""})


def get_token_based_billing_project_repos(
    organization: Organization, project_ids: Sequence[int]
) -> QuerySet[ProjectRepository]:
    """Linked repos Seer can use under token-based billing."""
    return (
        ProjectRepository.objects.filter(
            get_token_based_billing_repo_filter(organization, prefix="repository__"),
            project_id__in=project_ids,
        )
        .select_related("repository", "seerprojectrepository")
        .prefetch_related(
            "seerprojectrepository__branch_overrides", "repositoryprojectpathconfig_set"
        )
    )


def get_seer_project_repo(project_repo: ProjectRepository) -> SeerProjectRepository | None:
    """Avoid raising RelatedObjectDoesNotExist when ProjectRepository has no SeerProjectRepository."""
    return getattr(project_repo, "seerprojectrepository", None)


def build_seer_repo_definition(
    project_repo: ProjectRepository, seer_project_repo: SeerProjectRepository | None
) -> SeerRepoDefinition | None:
    """Build a SeerRepoDefinition from a project's repo link and its optional per-repo Seer config.

    Returns None if Repository name is invalid."""
    repo = project_repo.repository
    repo_name_sections = get_repo_url_path(repo).split("/")
    if len(repo_name_sections) < 2:
        sentry_sdk.capture_exception(ValueError(f"Invalid repository name format: {repo.name}"))
        return None

    return SeerRepoDefinition(
        repository_id=repo.id,
        organization_id=repo.organization_id,
        integration_id=str(repo.integration_id) if repo.integration_id is not None else None,
        provider=repo.provider or "",
        owner=repo_name_sections[0],
        name="/".join(repo_name_sections[1:]),
        external_id=repo.external_id or "",
        branch_name=seer_project_repo.branch_name if seer_project_repo else None,
        instructions=seer_project_repo.instructions if seer_project_repo else None,
        branch_overrides=[
            BranchOverride(
                tag_name=bo.tag_name,
                tag_value=bo.tag_value,
                branch_name=bo.branch_name,
            )
            for bo in (seer_project_repo.branch_overrides.all() if seer_project_repo else [])
        ],
        project_repository_source=ProjectRepositorySource(project_repo.source).label,
        code_mappings=[
            SeerCodeMapping(stack_root=cm.stack_root, source_root=cm.source_root)
            for cm in project_repo.repositoryprojectpathconfig_set.all()
        ],
    )


# Automatic links only fill a project up to this many repos. Links a user made are never cut.
MAX_SEER_REPOS_PER_PROJECT = 8
EVENT_MATCHED_REPOS_CACHE_TTL_SECONDS = 300
USER_CREATED_LINK_PRIORITY = SOURCE_PRIORITY[ProjectRepositorySource.MANUAL]


def _get_link_priority(project_repo: ProjectRepository) -> int:
    # Someone configured this repo in Seer, so treat it like a link they made.
    if get_seer_project_repo(project_repo) is not None:
        return USER_CREATED_LINK_PRIORITY
    return SOURCE_PRIORITY.get(ProjectRepositorySource(project_repo.source), 0)


def get_event_matched_project_repo_ids(group: Group) -> set[int]:
    """Linked repos of the group's project whose code mapping matches an in-app frame of its event."""
    organization = group.project.organization
    if not features.has("organizations:token-billed-seer-enabled", organization):
        return set()
    project_repos = get_token_based_billing_project_repos(organization, [group.project_id])
    # The order only matters when the limit can cut a repo, and loading the event hits Snuba.
    if project_repos.count() <= MAX_SEER_REPOS_PER_PROJECT:
        return set()

    cache_key = f"seer:event-matched-project-repo-ids:{group.id}"
    try:
        cached_ids = cache.get(cache_key)
        if cached_ids is not None:
            return set(cached_ids)
        matched_ids = _match_event_frames_to_project_repos(group, project_repos)
        cache.set(cache_key, list(matched_ids), timeout=EVENT_MATCHED_REPOS_CACHE_TTL_SECONDS)
        return matched_ids
    except Exception:
        sentry_sdk.capture_exception()
        return set()


def _match_event_frames_to_project_repos(
    group: Group, project_repos: QuerySet[ProjectRepository]
) -> set[int]:
    event = group.get_recommended_event_for_environments() or group.get_latest_event()
    if event is None:
        return set()
    sdk_name = get_sdk_name(event.data)

    # Recursion repeats frames, so match each distinct one once.
    distinct_frames = {
        EventFrame(
            abs_path=frame.get("abs_path"),
            filename=frame.get("filename"),
            package=frame.get("package"),
            module=frame.get("module"),
        )
        for frame in find_stack_frames(event.data)
        if frame and frame.get("in_app")
    }
    frames_by_paths: dict[tuple[str, ...], EventFrame] = {}
    for frame in distinct_frames:
        stacktrace_path = (
            try_munge_frame_path(frame=frame, platform=event.platform, sdk_name=sdk_name)
            or frame.filename
        )
        paths = tuple(path for path in (stacktrace_path, frame.abs_path) if path)
        if paths:
            frames_by_paths.setdefault(paths, frame)

    usable_project_repo_ids = set(project_repos.values_list("id", flat=True))
    code_mappings = [
        code_mapping
        for code_mapping in get_sorted_code_mapping_configs(group.project)
        if code_mapping.project_repository_id in usable_project_repo_ids
    ]

    matched_ids: set[int] = set()
    for paths, frame in frames_by_paths.items():
        matches = [
            code_mapping
            for code_mapping in code_mappings
            # A cheap prefix check keeps the full conversion off the mappings that can't match.
            if any(path.startswith(code_mapping.stack_root) for path in paths)
            and convert_stacktrace_frame_path_to_source_path(
                frame=frame,
                code_mapping=code_mapping,
                platform=event.platform,
                sdk_name=sdk_name,
            )
            is not None
        ]
        if matches:
            # A catch-all mapping matches every frame, so it only wins when nothing else does.
            best_match = next((match for match in matches if match.stack_root), matches[0])
            matched_ids.add(best_match.project_repository_id)
    return matched_ids


def _get_repo_definitions_by_project(
    organization: Organization,
    project_ids: Sequence[int],
    *,
    limit_repos: bool = False,
    priority_project_repo_ids: Collection[int] = (),
) -> dict[int, list[SeerRepoDefinition]]:
    repo_definitions_by_project: defaultdict[int, list[SeerRepoDefinition]] = defaultdict(list)
    if features.has("organizations:token-billed-seer-enabled", organization):
        project_repos = sorted(
            get_token_based_billing_project_repos(organization, project_ids),
            key=lambda project_repo: (
                project_repo.id not in priority_project_repo_ids,
                -_get_link_priority(project_repo),
                project_repo.id,
            ),
        )
        for project_repo in project_repos:
            repo_defs = repo_definitions_by_project[project_repo.project_id]
            if (
                limit_repos
                and len(repo_defs) >= MAX_SEER_REPOS_PER_PROJECT
                and project_repo.id not in priority_project_repo_ids
                and _get_link_priority(project_repo) < USER_CREATED_LINK_PRIORITY
            ):
                continue
            repo_def = build_seer_repo_definition(project_repo, get_seer_project_repo(project_repo))
            if repo_def is not None:
                repo_defs.append(repo_def)
    else:
        for seer_project_repo in (
            SeerProjectRepository.objects.filter(
                project_repository__project_id__in=project_ids,
                project_repository__repository__status=ObjectStatus.ACTIVE,
            )
            .select_related("project_repository", "project_repository__repository")
            .prefetch_related(
                "branch_overrides", "project_repository__repositoryprojectpathconfig_set"
            )
            # Keep the order the repos were configured in. Without it Postgres returns
            # the rows in whatever order the plan reads them, so "the first configured
            # repo" changes between reads.
            .order_by("id")
        ):
            repo_def = build_seer_repo_definition(
                seer_project_repo.project_repository, seer_project_repo
            )
            if repo_def is not None:
                repo_definitions_by_project[seer_project_repo.project_repository.project_id].append(
                    repo_def
                )
    return repo_definitions_by_project


def get_automation_handoff(
    get_option: Callable[[str], Any],
) -> SeerAutomationHandoffConfiguration | None:
    """Build a SeerAutomationHandoffConfiguration from option key/value pairs, or None if incomplete."""
    handoff_point = get_option("sentry:seer_automation_handoff_point")
    handoff_target = get_option("sentry:seer_automation_handoff_target")
    handoff_integration_id = get_option("sentry:seer_automation_handoff_integration_id")

    if handoff_point is None or handoff_target is None or handoff_integration_id is None:
        return None

    return SeerAutomationHandoffConfiguration(
        handoff_point=handoff_point,
        target=handoff_target,
        integration_id=handoff_integration_id,
        auto_create_pr=get_option("sentry:seer_automation_handoff_auto_create_pr"),
    )


def read_preference_from_sentry_db(
    project: Project,
    *,
    limit_repos: bool = False,
    priority_project_repo_ids: Collection[int] = (),
) -> SeerProjectPreference:
    """Read a single project's Seer preferences from Sentry DB."""
    repo_definitions = _get_repo_definitions_by_project(
        project.organization,
        [project.id],
        limit_repos=limit_repos,
        priority_project_repo_ids=priority_project_repo_ids,
    ).get(project.id, [])
    return SeerProjectPreference(
        organization_id=project.organization_id,
        project_id=project.id,
        repositories=repo_definitions,
        automated_run_stopping_point=project.get_option("sentry:seer_automated_run_stopping_point"),
        automation_handoff=get_automation_handoff(project.get_option),
        autofix_automation_tuning=project.get_option("sentry:autofix_automation_tuning"),
    )


def bulk_read_preferences_from_sentry_db(
    organization_id: int,
    project_ids: list[int],
    *,
    limit_repos: bool = False,
    priority_project_repo_ids: Collection[int] = (),
) -> dict[int, SeerProjectPreference]:
    """Bulk read Seer preferences from Sentry DB."""
    if not project_ids:
        return {}

    projects = list(Project.objects.filter(id__in=project_ids, organization_id=organization_id))
    if not projects:
        return {}

    organization = Organization.objects.get_from_cache(id=organization_id)

    repo_definitions_by_project = _get_repo_definitions_by_project(
        organization,
        [project.id for project in projects],
        limit_repos=limit_repos,
        priority_project_repo_ids=priority_project_repo_ids,
    )

    # get_value_bulk_id returns None for missing options, unlike project.get_option
    # which automatically falls back to the registered well-known key default.
    project_options: dict[str, Mapping[int, Any]] = {
        key: ProjectOption.objects.get_value_bulk_id(project_ids, key)
        for key in SEER_PROJECT_PREFERENCE_OPTION_KEYS
    }

    result: dict[int, SeerProjectPreference] = {}
    for project in projects:

        def _get_project_option(key: str) -> Any:
            value = project_options[key][project.id]
            if value is None:
                return projectoptions.get_well_known_default(key, project=project)
            return value

        result[project.id] = SeerProjectPreference(
            organization_id=project.organization_id,
            project_id=project.id,
            repositories=repo_definitions_by_project.get(project.id, []),
            automated_run_stopping_point=_get_project_option(
                "sentry:seer_automated_run_stopping_point"
            ),
            automation_handoff=get_automation_handoff(_get_project_option),
            autofix_automation_tuning=_get_project_option("sentry:autofix_automation_tuning"),
        )

    return result


class SeerProjectSettingsUpdate(TypedDict, total=False):
    agent: AutomationCodingAgent
    integration_id: int
    stopping_point: str
    automation_tuning: str
    scanner_automation: bool
    auto_create_pr: bool
    pr_iteration: bool
    open_prs: bool


def update_seer_project_settings(project_ids: list[int], data: SeerProjectSettingsUpdate) -> None:
    """Apply Seer project settings to one or more projects.
    For any ProjectOptions, delete the row if we're setting that field to its default."""
    if not project_ids or not data:
        return

    options_to_set: dict[str, Any] = {}
    options_to_clear: list[str] = []

    def _set_or_clear(key: str, value: Any, default: Any) -> None:
        if value == default:
            options_to_clear.append(key)
        else:
            options_to_set[key] = value

    if "agent" in data:
        agent = data["agent"]
        if agent == AutomationCodingAgent.SEER:
            options_to_clear += [
                "sentry:seer_automation_handoff_point",
                "sentry:seer_automation_handoff_target",
                "sentry:seer_automation_handoff_integration_id",
            ]
        else:
            integration_id = data.get("integration_id")
            if integration_id is None:
                raise ValueError("integrationId is required for external coding agents")
            options_to_set["sentry:seer_automation_handoff_point"] = AutofixHandoffPoint.ROOT_CAUSE
            options_to_set["sentry:seer_automation_handoff_target"] = agent
            options_to_set["sentry:seer_automation_handoff_integration_id"] = data["integration_id"]

    if "scanner_automation" in data:
        _set_or_clear("sentry:seer_scanner_automation", data["scanner_automation"], default=True)

    if "stopping_point" in data:
        _set_or_clear(
            "sentry:seer_automated_run_stopping_point",
            data["stopping_point"],
            default=SEER_AUTOMATED_RUN_STOPPING_POINT_DEFAULT,
        )

    if "auto_create_pr" in data:
        _set_or_clear(
            "sentry:seer_automation_handoff_auto_create_pr", data["auto_create_pr"], default=False
        )

    if "pr_iteration" in data:
        # Stored even when it matches the default. Token-billed orgs default to
        # off (see ``pr_iteration.project_setting``), so deleting the row on "on"
        # would turn it back off for them.
        options_to_set["sentry:seer_pr_iteration"] = data["pr_iteration"]

    if "open_prs" in data:
        options_to_set["sentry:seer_open_prs"] = data["open_prs"]

    if "automation_tuning" in data:
        _set_or_clear(
            "sentry:autofix_automation_tuning",
            data["automation_tuning"],
            default=AUTOFIX_AUTOMATION_TUNING_DEFAULT,
        )

    if not options_to_set and not options_to_clear:
        return

    with transaction.atomic(using=router.db_for_write(ProjectOption)):
        if options_to_clear:
            # Skip per-row post_delete signals so we only invalidate once per project.
            ProjectOption.objects.filter(
                project_id__in=project_ids, key__in=options_to_clear
            )._raw_delete(using=router.db_for_write(ProjectOption))

        if options_to_set:
            ProjectOption.objects.bulk_create(
                [
                    ProjectOption(project_id=pid, key=key, value=value)
                    for pid in project_ids
                    for key, value in options_to_set.items()
                ],
                update_conflicts=True,
                unique_fields=["project_id", "key"],
                update_fields=["value"],
            )

    # Both _raw_delete and bulk_create bypass the option signals.
    for project_id in project_ids:
        ProjectOption.objects.invalidate_cache(project_id, "projectoption.bulk_set_value")


class BranchOverrideData(TypedDict):
    tag_name: str
    tag_value: str
    branch_name: str


class ProjectRepoCreateData(TypedDict):
    repository_id: int
    branch_name: NotRequired[str | None]
    instructions: NotRequired[str | None]
    branch_overrides: NotRequired[list[BranchOverrideData]]


class ProjectRepoUpdateData(TypedDict):
    branch_name: NotRequired[str | None]
    instructions: NotRequired[str | None]
    branch_overrides: NotRequired[list[BranchOverrideData]]


def update_seer_project_repo(
    seer_project_repo: SeerProjectRepository, data: ProjectRepoUpdateData
) -> None:
    """Update a Seer project repo's config. Fields missing from data are left unchanged."""
    if "branch_name" in data:
        seer_project_repo.branch_name = data["branch_name"]
    if "instructions" in data:
        seer_project_repo.instructions = data["instructions"]
    if "branch_name" in data or "instructions" in data:
        seer_project_repo.save()

    if "branch_overrides" in data:
        SeerProjectRepositoryBranchOverride.objects.filter(
            seer_project_repository=seer_project_repo
        ).delete()
        if data["branch_overrides"]:
            SeerProjectRepositoryBranchOverride.objects.bulk_create(
                [
                    SeerProjectRepositoryBranchOverride(
                        seer_project_repository=seer_project_repo,
                        tag_name=override["tag_name"],
                        tag_value=override["tag_value"],
                        branch_name=override["branch_name"],
                    )
                    for override in data["branch_overrides"]
                ],
                update_conflicts=True,
                update_fields=["branch_name", "date_updated"],
                unique_fields=["seer_project_repository", "tag_name", "tag_value"],
            )


def add_seer_project_repos(project: Project, repos_data: list[ProjectRepoCreateData]) -> list[int]:
    """Upsert Seer project repos."""
    if not repos_data:
        return []

    with transaction.atomic(router.db_for_write(SeerProjectRepository)):
        seer_project_repos_to_add: list[SeerProjectRepository] = []
        branch_overrides_by_key: dict[tuple[int, int], list[BranchOverrideData]] = {}

        # Collect SeerProjectRepository objects to upsert, linking each to its ProjectRepository.
        for data in repos_data:
            project_repo, _ = ProjectRepository.objects.get_or_create_with_source(
                project_id=project.id,
                repository_id=data["repository_id"],
                source=ProjectRepositorySource.SEER_PREFERENCE,
            )
            seer_project_repos_to_add.append(
                SeerProjectRepository(
                    project_repository=project_repo,
                    branch_name=data.get("branch_name"),
                    instructions=data.get("instructions"),
                )
            )

            # Key branch overrides by project id and repo id so we can link them to
            # the right SeerProjectRepository later.
            if data.get("branch_overrides"):
                branch_overrides_by_key[(project.id, data["repository_id"])] = data[
                    "branch_overrides"
                ]

        seer_project_repos = SeerProjectRepository.objects.bulk_create(
            seer_project_repos_to_add,
            update_conflicts=True,
            update_fields=["branch_name", "instructions", "date_updated"],
            unique_fields=["project_repository"],
        )

        # Upsert branch overrides using the upserted SeerProjectRepository rows.
        branch_overrides_to_create: list[SeerProjectRepositoryBranchOverride] = []
        for seer_project_repo in seer_project_repos:
            project_repo = seer_project_repo.project_repository
            for override in branch_overrides_by_key.get(
                (project_repo.project_id, project_repo.repository_id), []
            ):
                branch_overrides_to_create.append(
                    SeerProjectRepositoryBranchOverride(
                        seer_project_repository=seer_project_repo,
                        tag_name=override["tag_name"],
                        tag_value=override["tag_value"],
                        branch_name=override["branch_name"],
                    )
                )

        SeerProjectRepositoryBranchOverride.objects.filter(
            seer_project_repository__in=seer_project_repos
        ).delete()

        if branch_overrides_to_create:
            SeerProjectRepositoryBranchOverride.objects.bulk_create(
                branch_overrides_to_create,
                update_conflicts=True,
                update_fields=["branch_name", "date_updated"],
                unique_fields=["seer_project_repository", "tag_name", "tag_value"],
            )

    return [sr.id for sr in seer_project_repos]


def replace_all_seer_project_repos(
    project: Project, repos_data: list[ProjectRepoCreateData]
) -> None:
    """Replace all active Seer repos for the given project."""
    with transaction.atomic(router.db_for_write(SeerProjectRepository)):
        SeerProjectRepository.objects.filter(
            project_repository__project=project,
            project_repository__repository__status=ObjectStatus.ACTIVE,
        ).delete()

        add_seer_project_repos(project, repos_data)


def has_project_connected_repos(organization: Organization, project: Project) -> bool:
    """Check if a project has connected repositories for Seer automation."""
    if features.has("organizations:token-billed-seer-enabled", organization):
        return (
            get_token_based_billing_project_repos(organization, [project.id])
            .filter(project__status=ObjectStatus.ACTIVE)
            .exists()
        )

    return SeerProjectRepository.objects.filter(
        project_repository__project=project,
        project_repository__project__organization_id=organization.id,
        project_repository__project__status=ObjectStatus.ACTIVE,
        project_repository__repository__status=ObjectStatus.ACTIVE,
    ).exists()


def get_autofix_repos_from_project_code_mappings(
    project: Project,
    code_mappings: list[RepositoryProjectPathConfig] | None = None,
) -> list[dict[str, Any]]:
    if settings.SEER_AUTOFIX_FORCE_USE_REPOS:
        # This is for testing purposes only, for example in s4s we want to force the use of specific repo(s)
        return settings.SEER_AUTOFIX_FORCE_USE_REPOS

    if code_mappings is None:
        code_mappings = get_sorted_code_mapping_configs(project)

    repos: dict[
        tuple[object, object, object],
        dict[str, Any],
    ] = {}
    for code_mapping in code_mappings:
        repo: Repository = code_mapping.project_repository.repository
        repo_name_sections = get_repo_url_path(repo).split("/")

        if (
            # We expect a repository name to be in the format of "owner/name" for now.
            len(repo_name_sections) > 1
            # Only include active repos with a supported provider, active integration, and external ID.
            and repo.status == ObjectStatus.ACTIVE
            and repo.integration_id is not None
            and repo.external_id
            and repo.provider
            and repo.provider in get_supported_scm_providers(project.organization)
        ):
            repo_dict = {
                "repository_id": repo.id,
                "organization_id": repo.organization_id,
                "integration_id": str(repo.integration_id),
                "provider": repo.provider,
                "owner": repo_name_sections[0],
                "name": "/".join(repo_name_sections[1:]),
                "external_id": repo.external_id,
                "languages": repo.languages or [],
            }
            repo_key = (repo_dict["provider"], repo_dict["owner"], repo_dict["name"])

            repos[repo_key] = repo_dict

    return list(repos.values())


def is_seer_scanner_rate_limited(project: Project, organization: Organization) -> bool:
    """
    Check if Seer Scanner automation is rate limited for a given project and organization.
    Calling this method increments the counter used to enforce the rate limit, and tracks rate limited outcomes.

    Args:
        project: The project to check.
        organization: The organization to check.

    Returns:
        bool: Whether the seer scanner is rate limited.
    """
    limit = options.get("seer.max_num_scanner_autotriggered_per_ten_seconds", 15)
    is_rate_limited, current, _ = ratelimits.backend.is_limited_with_value(
        project=project,
        key="seer.scanner.auto_triggered",
        limit=limit,
        window=10,  # 10 seconds
    )
    if is_rate_limited:
        logger.info(
            "Seer scanner auto-trigger rate limit hit",
            extra={
                "org_slug": organization.slug,
                "project_slug": project.slug,
                "scanner_run_count": current,
                "scanner_run_limit": limit,
            },
        )
        track_outcome(
            org_id=organization.id,
            project_id=project.id,
            key_id=None,
            outcome=Outcome.RATE_LIMITED,
            reason="rate_limited",
            timestamp=datetime.now(UTC),
            category=DataCategory.SEER_SCANNER,
        )
    return is_rate_limited


def get_seer_seat_based_tier_cache_key(organization_id: int) -> str:
    """Get the cache key for seat-based Seer tier check."""
    return f"seer:seat-based-tier:{organization_id}"


def is_seer_seat_based_tier_enabled(organization: Organization) -> bool:
    """
    Check if organization has Seer seat-based pricing via billing.
    """
    cache_key = get_seer_seat_based_tier_cache_key(organization.id)
    cached_value = cache.get(cache_key)
    if cached_value is not None:
        return cached_value

    try:
        has_seat_based_seer = features.has("organizations:seat-based-seer-enabled", organization)
    except Exception:
        # This flag will throw an error for self hosted Sentry since it lives in getsentry.
        has_seat_based_seer = False

    cache.set(cache_key, has_seat_based_seer, timeout=60 * 60 * 4)  # 4 hours TTL

    return has_seat_based_seer


def is_seer_seat_or_token_billed_enabled(organization: Organization) -> bool:
    """
    Check if the organization is on seat-based or token-billed Seer, as opposed to
    legacy usage-based Seer. Both use agentic triage for automation.
    """
    return is_seer_seat_based_tier_enabled(organization) or features.has(
        "organizations:token-billed-seer-enabled", organization
    )


def is_free_cohort_org(organization: Organization) -> bool:
    """Check if org is in the agentic triage free cohort — selected non-paying
    orgs that receive agentic triage and autofix without a Seer subscription.

    Returns True when the kill switch is NOT engaged (flag disabled = cohort
    active), the org is NOT on a paid seat-based or token-billed Seer plan, and
    the org option is set to True.
    """
    try:
        if features.has("organizations:agentic-triage-free-cohort-killswitch", organization):
            return False
    except Exception:
        return False
    return bool(
        OrganizationOption.objects.get_value(organization, "agentic-triage-free-cohort", False)
    ) and not is_seer_seat_or_token_billed_enabled(organization)


# See `get_agentic_triage_cohort`
class AgenticTriageCohort(StrEnum):
    LEGACY = "legacy"
    SEAT = "seat"
    FREE = "free"


AGENTIC_TRIAGE_COHORT_OPTION = "sentry:agentic-triage-cohort"


def get_agentic_triage_cohort(organization: Organization) -> AgenticTriageCohort | None:
    """The agentic triage cohort an org was in before moving to token billing, or None.

    Background
    ----------
    Seer has had three billing models:

    - Legacy (usage-based): Autofix runs draw from a reserved budget / pay-as-you-go
      quota (`check_seer_quota`, DataCategory.SEER_AUTOFIX).
    - Seat-based: per-user seats (`organizations:seat-based-seer-enabled`).
    - Token-based: a prepaid credit wallet charged per LLM usage, labelled by billing
      feature (`organizations:token-billed-seer-enabled`).

    As of 2026-11-23, all three models are in use by at least one org.

    For our purposes orgs fall into these groups:

    - Enterprise (sales-led): legacy or seat-based. Not migrated to token billing.
    - Self-serve paid (monthly and annual): legacy, seat-based, or no Seer. All move
      to token billing on 2026-12-08.
    - Partner (Heroku/Vercel): treated like self-serve.
    - Developer (unpaid): no token billing.
    - Free cohort: selected orgs given agentic triage without a Seer subscription
      (the `agentic-triage-free-cohort` org option).

    Autofix automations come from two places:

    - Post-process: Autofix on new, fixable issues. Legacy orgs only. Seat-based and
      token-billed orgs skip it (see `kick_off_seer_automation`).
    - Agentic triage (AT, "night shift"): a scheduled job that picks issues and runs
      Autofix up to a PR (`sentry.tasks.seer.agentic_triage.cron`).

    The cohort
    ----------
    At least initially, for token-based billing we want to:
    - limit AT to orgs that already had it
    - make it free for them
    - leave post-process orgs (e.g. sales-led orgs on the original
      legacy usage-based billing) untouched

    The 'cohort' records a) whether an org had AT before token-based billing
    and b) which of those groups it came from, so each can be:
    - gated
    - given its own PR copy
    - dropped on its own

    The 'cohorts' are:
    - LEGACY: a self-serve legacy org with scheduled AT runs before the cutoff.
    - SEAT: a self-serve seat-based org with scheduled AT runs before the cutoff.
    - FREE: a free-cohort org.

    The cohort option will be filled by a job in getsentry/getsentry.

    `organizations:token-billed-seer-enabled` stands in for "not Enterprise", since
    there is no explicit Enterprise check:
    - LEGACY and SEAT only count once the org is token-billed
    - FREE counts either way

    After 12/8 (AT = scheduled agentic triage; Steps = the per-project Automation
    Steps setting, proposed to show only for Enterprise and cohort orgs):

    | Org                            | Post-process | AT                 | Steps |
    |--------------------------------|--------------|--------------------|-------|
    | Enterprise, legacy             | yes, paid    | yes, paid          | shown |
    | Enterprise, seat-based         | no           | yes                | shown |
    | Self-serve, was legacy         | no           | free if LEGACY     | if AT |
    | Self-serve, was seat-based     | no           | free if SEAT       | if AT |
    | Self-serve, no Seer            | no           | no                 | no    |
    | Free cohort                    | no           | free (FREE)        | shown |
    | Token-billed before the cutoff | no           | no (no cohort)     | no    |

    Trials
    ------
    We have two types of trials:
    - Plan trials: a trial of a paid plan, e.g. Business or Enterprise.
    - Seer product trials: a time-limited Seer trial on the org's existing plan.

    Trial orgs will get cohort = None, except free-cohort orgs, which keep FREE.

    Callers switch to the cohort behind `organizations:seer-agentic-triage-cohort-gating`.
    """
    try:
        cohort = AgenticTriageCohort(organization.get_option(AGENTIC_TRIAGE_COHORT_OPTION))
    except ValueError:
        return None
    if cohort is AgenticTriageCohort.FREE and features.has(
        "organizations:agentic-triage-free-cohort-killswitch", organization
    ):
        return None
    is_token_billed = features.has("organizations:token-billed-seer-enabled", organization)
    if is_token_billed:
        return cohort
    else:
        if cohort is AgenticTriageCohort.LEGACY:
            # Still on legacy billing (e.g. Enterprise): keep today's path.
            return None
        elif cohort is AgenticTriageCohort.SEAT:
            # Still on seat-based billing (e.g. Enterprise): keep today's path.
            return None
        elif cohort is AgenticTriageCohort.FREE:
            return AgenticTriageCohort.FREE
        else:
            assert_never(cohort)


def is_missing_agentic_triage_cohort(organization: Organization, *, is_token_billed: bool) -> bool:
    """Token-billed orgs only get scheduled Agentic Triage if they have a cohort."""
    return is_token_billed and get_agentic_triage_cohort(organization) is None


SEER_ELIGIBLE_ISSUE_CATEGORIES = frozenset(
    {
        GroupCategory.ERROR,
        GroupCategory.MOBILE,
        GroupCategory.FRONTEND,
        GroupCategory.DB_QUERY,
        GroupCategory.HTTP_CLIENT,
        GroupCategory.CONFIGURATION,
    }
)


def is_issue_category_eligible(group: Group) -> bool:
    """Check if the issue category is eligible for Seer."""
    return group.issue_category in SEER_ELIGIBLE_ISSUE_CATEGORIES


def get_eligible_group_types() -> set[int]:
    """The IDs of the issue types eligible for Seer."""
    # Built on each call, since issue types are still being registered while modules import.
    type_ids = {
        type_id
        for category in SEER_ELIGIBLE_ISSUE_CATEGORIES
        for type_id in get_group_types_by_category(category)
    }
    # Rage clicks are a frontend type that can't be fixed in code.
    type_ids.discard(ReplayRageClickType.type_id)
    return type_ids


AUTOFIX_AUTOTRIGGED_RATE_LIMIT_OPTION_MULTIPLIERS = {
    AutofixAutomationTuningSettings.OFF: 5,
    AutofixAutomationTuningSettings.SUPER_LOW: 5,
    AutofixAutomationTuningSettings.LOW: 4,
    AutofixAutomationTuningSettings.MEDIUM: 3,
    AutofixAutomationTuningSettings.HIGH: 2,
    AutofixAutomationTuningSettings.ALWAYS: 1,
    None: 1,  # default if option is not set
}


class AutoTriggerRateLimitConfig(TypedDict):
    limit: int
    key: str
    window: int


def _get_autofix_rate_limit_config(project: Project) -> AutoTriggerRateLimitConfig:
    """Returns the computed rate limit for autotriggered autofix runs for a project."""
    limit = options.get("seer.max_num_autofix_autotriggered_per_hour", 20)

    # The more selective automation is, the higher the limit we allow.
    # This is to protect projects with extreme settings from starting too many runs
    # while allowing big projects with reasonable settings to run more often.
    option = project.get_option("sentry:autofix_automation_tuning")
    multiplier = AUTOFIX_AUTOTRIGGED_RATE_LIMIT_OPTION_MULTIPLIERS.get(option, 1)
    limit *= multiplier
    return AutoTriggerRateLimitConfig(limit=limit, key="autofix.auto_triggered", window=60 * 60)


def is_seer_autotriggered_autofix_rate_limited(project: Project) -> bool:
    """
    Read-only check of whether the autofix rate limit has been reached.
    Does NOT increment the counter. Safe to call from non-triggering code paths.
    """
    config = _get_autofix_rate_limit_config(project)
    current = ratelimits.backend.current_value(
        key=config["key"],
        project=project,
        window=config["window"],
    )
    return current >= config["limit"]


def is_seer_autotriggered_autofix_rate_limited_and_increment(
    project: Project, organization: Organization
) -> bool:
    """
    Check if Seer Autofix automation is rate limited for a given project and organization.
    Calling this method increments the counter used to enforce the rate limit, and tracks rate limited outcomes.
    Only call this when you are actually about to trigger an automation run.

    Args:
        project: The project to check.
        organization: The organization to check.

    Returns:
        bool: Whether Autofix is rate limited.
    """
    config = _get_autofix_rate_limit_config(project)

    is_rate_limited, current, _ = ratelimits.backend.is_limited_with_value(
        project=project,
        key=config["key"],
        limit=config["limit"],
        window=config["window"],
    )
    if is_rate_limited:
        logger.info(
            "Autofix auto-trigger rate limit hit",
            extra={
                "auto_run_count": current,
                "auto_run_limit": config["limit"],
                "org_slug": organization.slug,
                "project_slug": project.slug,
            },
        )
        track_outcome(
            org_id=organization.id,
            project_id=project.id,
            key_id=None,
            outcome=Outcome.RATE_LIMITED,
            reason="rate_limited",
            timestamp=datetime.now(UTC),
            category=DataCategory.SEER_AUTOFIX,
        )
    return is_rate_limited


def update_coding_agent_state(
    *,
    agent_id: str,
    status: CodingAgentStatus,
    agent_url: str | None = None,
    result: CodingAgentResult | None = None,
) -> bool:
    """Send coding agent state update to Seer.

    Returns True if Seer accepted the update (2xx), False otherwise.
    Errors are logged and swallowed so that callers iterating over
    multiple agents are never interrupted by a single failed update.
    """
    updates = CodingAgentStateUpdate(
        status=status,
        agent_url=agent_url,
        results=[result.dict()] if result is not None else None,
    )

    update_data = CodingAgentStateUpdateRequest(
        agent_id=agent_id,
        updates=updates,
    )

    try:
        response = make_update_coding_agent_state_request(update_data, timeout=30)
    except Exception:
        logger.exception(
            "coding_agent.state_update_error",
            extra={"agent_id": agent_id},
        )
        return False

    if response.status >= 400:
        logger.error(
            "coding_agent.seer_update_error",
            extra={
                "agent_id": agent_id,
                "status_code": response.status,
                "response": response.data.decode("utf-8"),
            },
        )
        return False

    return True
