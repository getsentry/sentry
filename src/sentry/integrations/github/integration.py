from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Mapping, MutableMapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, NotRequired, TypedDict
from urllib.parse import parse_qsl

from django.conf import settings
from django.db.models import Count
from django.http.request import HttpRequest
from django.urls import reverse
from django.utils.text import slugify
from django.utils.translation import gettext_lazy as _
from rest_framework.serializers import CharField

from sentry import features
from sentry.api.serializers.rest_framework.base import CamelSnakeSerializer
from sentry.constants import ObjectStatus
from sentry.http import safe_urlopen, safe_urlread
from sentry.identity.github.provider import GitHubIdentityProvider
from sentry.integrations.base import (
    FeatureDescription,
    IntegrationData,
    IntegrationDomain,
    IntegrationFeatures,
    IntegrationInstallation,
    IntegrationMetadata,
    IntegrationProvider,
)
from sentry.integrations.github.constants import ISSUE_LOCKED_ERROR_MESSAGE, RATE_LIMITED_MESSAGE
from sentry.integrations.github.issue_sync import GitHubIssueSyncSpec
from sentry.integrations.github.tasks.link_all_repos import link_all_repos
from sentry.integrations.github.types import GitHubIssueStatus
from sentry.integrations.models.integration import Integration
from sentry.integrations.models.integration_external_project import IntegrationExternalProject
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.integrations.pipeline import IntegrationPipeline
from sentry.integrations.referrer_ids import GITHUB_PR_BOT_REFERRER
from sentry.integrations.services.integration import integration_service
from sentry.integrations.services.repository import RpcRepository, repository_service
from sentry.integrations.source_code_management.commit_context import (
    CommitContextIntegration,
    PRCommentWorkflow,
)
from sentry.integrations.source_code_management.repo_sync_status import (
    RepoSyncTrigger,
    record_sync_requested,
)
from sentry.integrations.source_code_management.repo_trees import RepoTreesIntegration
from sentry.integrations.source_code_management.repository import (
    RepositoryInfo,
    RepositoryIntegration,
)
from sentry.integrations.source_code_management.url import url_is_under
from sentry.integrations.tasks.migrate_repo import migrate_repo
from sentry.integrations.types import HaltReason, IntegrationProviderSlug
from sentry.integrations.utils.metrics import (
    IntegrationPipelineViewEvent,
    IntegrationPipelineViewType,
)
from sentry.models.group import Group
from sentry.models.organization import Organization
from sentry.models.pullrequest import PullRequest
from sentry.models.repository import Repository
from sentry.organizations.services.organization import organization_service
from sentry.organizations.services.organization.model import RpcOrganization
from sentry.pipeline.types import PipelineStepResult
from sentry.pipeline.views.base import ApiPipelineSteps
from sentry.shared_integrations.constants import ERR_INTERNAL, ERR_UNAUTHORIZED
from sentry.shared_integrations.exceptions import (
    ApiError,
    ApiForbiddenError,
    ApiInvalidRequestError,
    ApiPaginationTruncated,
    IntegrationError,
    ProxiedApiAuthorizationError,
)
from sentry.snuba.referrer import Referrer
from sentry.utils import metrics
from sentry.utils.http import absolute_uri

from .client import GitHubApiClient, GitHubBaseClient, GithubSetupApiClient
from .issues import GitHubIssuesSpec
from .repository import GitHubRepositoryProvider
from .utils import parse_github_blob_url

logger = logging.getLogger("sentry.integrations.github")

DESCRIPTION = """
Connect your Sentry organization into your GitHub organization or user account.
Take a step towards augmenting your sentry issues with commits from your
repositories ([using releases](https://docs.sentry.io/learn/releases/)) and
linking up your GitHub issues and pull requests directly to issues in Sentry.
"""

FEATURES = [
    FeatureDescription(
        """
        Authorize repositories to be added to your Sentry organization to augment
        sentry issues with commit data with [deployment
        tracking](https://docs.sentry.io/learn/releases/).
        """,
        IntegrationFeatures.COMMITS,
    ),
    FeatureDescription(
        """
        Create and link Sentry issue groups directly to a GitHub issue or pull
        request in any of your repositories, providing a quick way to jump from
        Sentry bug to tracked issue or PR.
        """,
        IntegrationFeatures.ISSUE_BASIC,
    ),
    FeatureDescription(
        """
        Automatically synchronize assignees to and from GitHub. Don't get confused
        who's fixing what, let us handle ensuring your issues and tickets match up
        to your Sentry and GitHub assignees.
        """,
        IntegrationFeatures.ISSUE_SYNC,
    ),
    FeatureDescription(
        """
        Synchronize Comments on Sentry Issues directly to the linked GitHub issue.
        """,
        IntegrationFeatures.ISSUE_SYNC,
    ),
    FeatureDescription(
        """
        Link your Sentry stack traces back to your GitHub source code with stack
        trace linking.
        """,
        IntegrationFeatures.STACKTRACE_LINK,
    ),
    FeatureDescription(
        """
        Import your GitHub [CODEOWNERS file](https://docs.sentry.io/product/integrations/source-code-mgmt/github/#code-owners) and use it alongside your ownership rules to assign Sentry issues.
        """,
        IntegrationFeatures.CODEOWNERS,
    ),
    FeatureDescription(
        """
        Automatically create GitHub issues based on Issue Alert conditions.
        """,
        IntegrationFeatures.TICKET_RULES,
    ),
    FeatureDescription(
        """
        Get automated code reviews from Seer on your GitHub pull requests,
        surfacing bugs and issues before they reach production.
        """,
        IntegrationFeatures.SEER_CONTEXT,
    ),
    FeatureDescription(
        """
        Let Seer's Autofix find the root cause of your Sentry issues and open a
        pull request with the fix, iterating on review comments and CI feedback
        until the PR is ready to merge.
        """,
        IntegrationFeatures.SEER_CONTEXT,
    ),
]

metadata = IntegrationMetadata(
    description=DESCRIPTION.strip(),
    features=FEATURES,
    author="The Sentry Team",
    noun=_("Installation"),
    issue_url="https://github.com/getsentry/sentry/issues/new?assignees=&labels=Component:%20Integrations&template=bug.yml&title=GitHub%20Integration%20Problem",
    source_url="https://github.com/getsentry/sentry/tree/master/src/sentry/integrations/github",
    aspects={},
)

# 50,000 repos. The pages are fetched in parallel, so this fits in the sync's deadline.
SYNC_REPOSITORY_PAGE_LIMIT = 500

API_ERRORS = {
    404: "If this repository exists, ensure"
    " that your installation has permission to access this repository"
    " (https://github.com/settings/installations).",
    401: ERR_UNAUTHORIZED,
}


class GithubInstallationInfo(TypedDict):
    installation_id: str
    github_account: str
    avatar_url: str
    count: NotRequired[int]


def token_mint_status(exc: Exception) -> int | None:
    """
    The status GitHub answered a failed installation token mint with. In a cell, the mint runs
    in the integration proxy, which passes the status along with the error.
    """
    if isinstance(exc, ProxiedApiAuthorizationError):
        return exc.provider_status
    if isinstance(exc, ApiError) and exc.url and exc.url.endswith("/access_tokens"):
        return exc.code
    return None


def build_repository_query(metadata: Mapping[str, Any], name: str, query: str) -> bytes:
    """
    Builds a query for the GitHub Search API. Always includes both forks and original repositories.
    Test out your query updates here: https://github.com/search/advanced
    """
    account_type = "user" if metadata["account_type"] == "User" else "org"
    return f"fork:true {account_type}:{name} {query}".encode()


def fetch_repository_info(
    installation: RepositoryIntegration[Any], client: GitHubBaseClient, full_name: str
) -> RepositoryInfo | None:
    """
    Fetch one repository by its full name ("owner/repo") instead of searching for it.
    https://docs.github.com/en/rest/repos/repos#get-a-repository

    Matches what searching did (build_repository_query scopes the search to the
    installed account) by returning None when the repo belongs to another account,
    when it is missing or the app can't see it (GitHub answers 404 for both), or
    when GitHub resolves the name to a different repo (a rename or a case mismatch).
    """
    owner = full_name.split("/", 1)[0]
    if owner.lower() != installation.model.name.lower():
        return None
    try:
        raw = client.get_repo(full_name)
    except ApiError as e:
        if e.code == 404:
            return None
        raise
    if not isinstance(raw, Mapping) or raw.get("full_name") != full_name:
        return None
    return {
        "name": raw["name"],
        "identifier": raw["full_name"],
        "external_id": installation.get_repo_external_id(raw),
        "default_branch": raw.get("default_branch"),
    }


# Github App docs and list of available endpoints
# https://docs.github.com/en/rest/apps/installations
# https://docs.github.com/en/rest/overview/endpoints-available-for-github-apps


class GitHubIntegration(
    RepositoryIntegration[GitHubBaseClient],
    GitHubIssuesSpec,
    GitHubIssueSyncSpec,
    CommitContextIntegration,
    RepoTreesIntegration,
):
    integration_name = IntegrationProviderSlug.GITHUB

    @property
    def integration_id(self) -> int:
        return self.model.id

    # IssueSyncIntegration configuration keys
    comment_key = "sync_comments"
    outbound_status_key = "sync_status_forward"
    inbound_status_key = "sync_status_reverse"
    outbound_assignee_key = "sync_forward_assignment"
    inbound_assignee_key = "sync_reverse_assignment"
    resolution_strategy_key = "resolution_strategy"

    codeowners_locations = ["CODEOWNERS", ".github/CODEOWNERS", "docs/CODEOWNERS"]

    def get_client(self) -> GitHubBaseClient:
        if not self.org_integration:
            raise IntegrationError("Organization Integration does not exist")
        return GitHubApiClient(integration=self.model, org_integration_id=self.org_integration.id)

    def _get_debug_metadata_keys(self) -> list[str]:
        return ["account_type", "domain_name", "permissions"]

    # IntegrationInstallation methods

    def is_rate_limited_error(self, exc: ApiError) -> bool:
        if exc.json and RATE_LIMITED_MESSAGE in exc.json.get("message", ""):
            metrics.incr("github.link_all_repos.rate_limited_error")
            return True

        return False

    def is_broken_integration_error(self, exc: Exception) -> HaltReason | None:
        # The app was uninstalled on GitHub's side, so the installation token
        # can't be minted anymore.
        if token_mint_status(exc) == 404:
            return "installation_not_found"
        if isinstance(exc, ApiForbiddenError):
            if self.is_rate_limited_error(exc):
                return "rate_limited"
            if "suspended" in str(exc):
                return "installation_suspended"
            return "unauthorized"
        return super().is_broken_integration_error(exc)

    def message_from_error(self, exc: Exception) -> str:
        if not isinstance(exc, ApiError):
            return ERR_INTERNAL

        if not exc.code:
            message = ""
        else:
            message = API_ERRORS.get(exc.code, "")

        if exc.code == 404 and exc.url and re.search(r"/repos/.*/(compare|commits)", exc.url):
            message += (
                " Please also confirm that the commits associated with "
                f"the following URL have been pushed to GitHub: {exc.url}"
            )

        if not message:
            message = exc.json.get("message", "unknown error") if exc.json else "unknown error"
        return f"Error Communicating with GitHub (HTTP {exc.code}): {message}"

    # RepositoryIntegration methods

    def source_url_matches(self, url: str) -> bool:
        return url_is_under(url, f"https://{self.model.metadata['domain_name']}")

    def format_source_url(self, repo: Repository, filepath: str, branch: str | None) -> str:
        # Must format the url ourselves since `check_file` is a head request
        # "https://github.com/octokit/octokit.rb/blob/master/README.md"
        return f"https://github.com/{repo.name}/blob/{branch}/{filepath}"

    def extract_branch_from_source_url(self, repo: Repository, url: str) -> str:
        if not repo.url:
            return ""
        branch, _ = parse_github_blob_url(repo.url, url)
        return branch

    def extract_source_path_from_source_url(self, repo: Repository, url: str) -> str:
        if not repo.url:
            return ""
        _, source_path = parse_github_blob_url(repo.url, url)
        return source_path

    def get_repositories(
        self,
        query: str | None = None,
        page_number_limit: int | None = None,
        accessible_only: bool = False,
        use_cache: bool = False,
        raise_on_page_limit: bool = False,
        parallel: bool = False,
    ) -> list[RepositoryInfo]:
        """
        args:
        * query - a query to filter the repositories by
        * accessible_only - when True with a query, fetch only installation-
          accessible repos and filter locally instead of using the Search API
          (which may return repos outside the installation's scope)
        * use_cache - when True, serve repos from a short-lived cache instead
          of re-fetching all pages from GitHub on every call
        * raise_on_page_limit - when True and GitHub pagination stops at the
          page_number_limit cap with more data still available, raise
          ApiPaginationTruncated (partial result attached). Ignored when
          ``use_cache`` is True.
        * parallel - when True, fetch pages after the first concurrently. The
          repo-listing endpoint and the repo sync opt in; not used on the Search
          API path.

        This fetches all repositories accessible to the Github App
        https://docs.github.com/en/rest/apps/installations#list-repositories-accessible-to-the-app-installation
        """
        client = self.get_client()
        # Only the repo sync asks to know about truncation, and it can wait for more pages.
        if page_number_limit is None and raise_on_page_limit:
            page_number_limit = SYNC_REPOSITORY_PAGE_LIMIT

        def to_repo_info(raw_repos: Iterable[Mapping[str, Any]]) -> list[RepositoryInfo]:
            return [
                {
                    "name": i["name"],
                    "identifier": i["full_name"],
                    "external_id": self.get_repo_external_id(i),
                    "default_branch": i.get("default_branch"),
                }
                for i in raw_repos
            ]

        query_lower = query.lower() if query else None

        def _process(raw_repos: Iterable[Mapping[str, Any]]) -> list[RepositoryInfo]:
            filtered = (r for r in raw_repos if not r.get("archived"))
            if query_lower is not None:
                filtered = (r for r in filtered if query_lower in r["full_name"].lower())
            return to_repo_info(filtered)

        def _fetch_and_process() -> list[RepositoryInfo]:
            try:
                raw = (
                    client.get_repos_cached(parallel=parallel)
                    if use_cache
                    else client.get_repos(
                        page_number_limit=page_number_limit,
                        raise_on_page_limit=raise_on_page_limit,
                        parallel=parallel,
                    )
                )
            except ApiPaginationTruncated as e:
                raise ApiPaginationTruncated(_process(e.partial_data)) from e
            return _process(raw)

        if not query or accessible_only:
            return _fetch_and_process()

        assert not use_cache, "use_cache is not supported with the Search API path"
        full_query = build_repository_query(self.model.metadata, self.model.name, query)
        response = client.search_repositories(full_query)
        return to_repo_info(response.get("items", []))

    def get_repository_info(self, repo_name: str) -> RepositoryInfo | None:
        # Only "owner/repo" maps onto GET /repos/{owner}/{repo}; anything else
        # (a bare name, extra path segments) still goes through search.
        if repo_name.count("/") != 1:
            return super().get_repository_info(repo_name)
        return fetch_repository_info(self, self.get_client(), repo_name)

    def has_repo_access(self, repo: RpcRepository) -> bool:
        client = self.get_client()
        try:
            # make sure installation has access to this specific repo
            # use hooks endpoint since we explicitly ask for those permissions
            # when installing the app (commits can be accessed for public repos)
            # https://docs.github.com/en/rest/webhooks/repo-config#list-hooks
            client.repo_hooks(repo.config["name"])
        except ApiError:
            return False
        return True

    def search_issues(self, query: str | None, **kwargs: Any) -> dict[str, Any]:
        if query is None:
            query = ""
        resp = self.get_client().search_issues(query)
        assert isinstance(resp, dict)
        return resp

    def get_account_id(self) -> str | int:
        installation_metadata = self.model.metadata
        github_account_id = installation_metadata.get("account_id")

        # Attempt to backfill the id if it does not exist
        if github_account_id is None:
            client: GitHubBaseClient = self.get_client()
            installation_id = self.model.external_id
            updated_installation_info: Mapping[str, Any] = client.get_installation_info(
                installation_id
            )

            github_account_id = updated_installation_info["account"]["id"]
            installation_metadata["account_id"] = github_account_id
            integration_service.update_integration(
                integration_id=self.model.id, metadata=installation_metadata
            )

        return github_account_id

    # CommitContextIntegration methods

    def on_create_or_update_comment_error(self, api_error: ApiError, metrics_base: str) -> bool:
        if api_error.json:
            if ISSUE_LOCKED_ERROR_MESSAGE in api_error.json.get("message", ""):
                metrics.incr(
                    metrics_base.format(integration=self.integration_name, key="error"),
                    tags={"type": "issue_locked_error"},
                )
                return True

            elif RATE_LIMITED_MESSAGE in api_error.json.get("message", ""):
                metrics.incr(
                    metrics_base.format(integration=self.integration_name, key="error"),
                    tags={"type": "rate_limited_error"},
                )
                return True

        return False

    def get_config_data(self) -> dict[str, Any]:
        config = self.org_integration.config
        project_mappings = IntegrationExternalProject.objects.filter(
            organization_integration_id=self.org_integration.id
        )
        sync_status_forward = {}

        for pm in project_mappings:
            sync_status_forward[pm.external_id] = {
                "on_unresolve": pm.unresolved_status,
                "on_resolve": pm.resolved_status,
            }
        config["sync_status_forward"] = sync_status_forward
        return config

    def _get_organization_config_default_values(self) -> list[dict[str, Any]]:
        """
        Return configuration options for the GitHub integration.
        """
        config: list[dict[str, Any]] = []

        config.extend(
            [
                {
                    "name": self.inbound_status_key,
                    "type": "boolean",
                    "label": _("Sync GitHub Status to Sentry"),
                    "help": _(
                        "When a GitHub issue is marked closed, resolve its linked issue in Sentry. "
                        "When a GitHub issue is reopened, unresolve its linked Sentry issue."
                    ),
                    "default": False,
                },
                {
                    "name": self.inbound_assignee_key,
                    "type": "boolean",
                    "label": _("Sync GitHub Assignment to Sentry"),
                    "help": _(
                        "When an issue is assigned in GitHub, assign its linked Sentry issue to the same user."
                    ),
                    "default": False,
                },
                {
                    "name": self.outbound_assignee_key,
                    "type": "boolean",
                    "label": _("Sync Sentry Assignment to GitHub"),
                    "help": _(
                        "When an issue is assigned in Sentry, assign its linked GitHub issue to the same user."
                    ),
                    "default": False,
                },
                {
                    "name": self.resolution_strategy_key,
                    "label": "Resolve",
                    "type": "select",
                    "placeholder": "Resolve",
                    "choices": [
                        ("resolve", "Resolve"),
                        ("resolve_current_release", "Resolve in Current Release"),
                        ("resolve_next_release", "Resolve in Next Release"),
                    ],
                    "help": _(
                        "Select what action to take on Sentry Issue when GitHub ticket is marked Closed."
                    ),
                },
                {
                    "name": self.comment_key,
                    "type": "boolean",
                    "label": _("Sync Sentry Comments to GitHub"),
                    "help": _("Post comments from Sentry issues to linked GitHub issues"),
                },
            ]
        )

        return config

    def get_organization_config(self) -> list[dict[str, Any]]:
        """
        Return configuration options for the GitHub integration.
        """
        config = self._get_organization_config_default_values()

        # Async lookup for integration external projects in the frontend
        # Get currently configured external projects to display their labels
        current_repo_items = []
        external_projects = IntegrationExternalProject.objects.filter(
            organization_integration_id=self.org_integration.id
        )

        if external_projects.exists():
            # Use the stored external_id from IntegrationExternalProject
            current_repo_items = [
                {"value": project.external_id, "label": project.external_id}
                for project in external_projects
            ]

        config.insert(
            0,
            {
                "name": self.outbound_status_key,
                "type": "choice_mapper",
                "label": _("Sync Sentry Status to GitHub"),
                "help": _(
                    "When a Sentry issue changes status, change the status of the linked ticket in GitHub."
                ),
                "addButtonText": _("Add GitHub Project"),
                "addDropdown": {
                    "emptyMessage": _("All projects configured"),
                    "noResultsMessage": _("Could not find GitHub project"),
                    "items": current_repo_items,
                    "url": reverse(
                        "sentry-integration-github-search",
                        args=[self.organization.slug, self.model.id],
                    ),
                    "searchField": "repo",
                },
                "mappedSelectors": {
                    "on_resolve": {"choices": GitHubIssueStatus.get_choices()},
                    "on_unresolve": {"choices": GitHubIssueStatus.get_choices()},
                },
                "columnLabels": {
                    "on_resolve": _("When resolved"),
                    "on_unresolve": _("When unresolved"),
                },
                "mappedColumnLabel": _("GitHub Project"),
                "formatMessageValue": False,
            },
        )

        context = organization_service.get_organization_by_id(
            id=self.organization_id, include_projects=False, include_teams=False
        )
        assert context, "organizationcontext must exist to get org"
        organization = context.organization

        has_issue_sync = features.has("organizations:integrations-issue-sync", organization)

        if not has_issue_sync:
            for field in config:
                field["disabled"] = True
                field["disabledReason"] = _(
                    "Your organization does not have access to this feature"
                )

        # PR-comment and missing-member toggles are self-serveable regardless of
        # issue-sync entitlement, so they are appended after the gating loop.
        config.extend(
            [
                {
                    "name": "pr_comments",
                    "type": "boolean",
                    "label": _("Enable Comments on Suspect Pull Requests"),
                    "help": _(
                        "Allow Sentry to comment on recent pull requests suspected of causing issues."
                    ),
                    "default": False,
                },
                {
                    "name": "nudge_invite",
                    "type": "boolean",
                    "label": _("Enable Missing Member Detection"),
                    "help": _(
                        "Allow Sentry to detect users committing to your GitHub repositories that are not part of your Sentry organization."
                    ),
                    "default": False,
                },
            ]
        )

        return config

    def update_organization_config(self, data: MutableMapping[str, Any]) -> None:
        """
        Update the configuration field for an organization integration.
        """
        if not self.org_integration:
            return

        config = self.org_integration.config

        # Handle status sync configuration
        if "sync_status_forward" in data:
            project_mappings = data.pop("sync_status_forward")

            if any(
                not mapping["on_unresolve"] or not mapping["on_resolve"]
                for mapping in project_mappings.values()
            ):
                raise IntegrationError("Resolve and unresolve status are required.")

            data["sync_status_forward"] = bool(project_mappings)

            IntegrationExternalProject.objects.filter(
                organization_integration_id=self.org_integration.id
            ).delete()

            for repo_id, statuses in project_mappings.items():
                # For GitHub, we only support open/closed states
                # Validate that the statuses are valid GitHub states
                if statuses["on_resolve"] not in [
                    GitHubIssueStatus.OPEN.value,
                    GitHubIssueStatus.CLOSED.value,
                ]:
                    raise IntegrationError(
                        f"Invalid resolve status: {statuses['on_resolve']}. Must be 'open' or 'closed'."
                    )
                if statuses["on_unresolve"] not in ["open", "closed"]:
                    raise IntegrationError(
                        f"Invalid unresolve status: {statuses['on_unresolve']}. Must be 'open' or 'closed'."
                    )

                IntegrationExternalProject.objects.create(
                    organization_integration_id=self.org_integration.id,
                    external_id=repo_id,
                    resolved_status=statuses["on_resolve"],
                    unresolved_status=statuses["on_unresolve"],
                )

        config.update(data)
        org_integration = integration_service.update_organization_integration(
            org_integration_id=self.org_integration.id,
            config=config,
        )
        if org_integration is not None:
            self.org_integration = org_integration

    def get_pr_comment_workflow(self) -> PRCommentWorkflow:
        return GitHubPRCommentWorkflow(integration=self)


MERGED_PR_COMMENT_BODY_TEMPLATE = """\
## Issues attributed to commits in this pull request
This pull request was merged and Sentry observed the following issues:

{issue_list}""".rstrip()


class GitHubPRCommentWorkflow(PRCommentWorkflow):
    referrer = Referrer.GITHUB_PR_COMMENT_BOT
    referrer_id = GITHUB_PR_BOT_REFERRER

    @staticmethod
    def format_comment_subtitle(subtitle: str) -> str:
        return subtitle[:47] + "..." if len(subtitle) > 50 else subtitle

    @staticmethod
    def format_comment_url(url: str, referrer: str) -> str:
        return url + "?referrer=" + referrer

    def get_comment_body(self, issue_ids: list[int]) -> str:
        issues = Group.objects.filter(id__in=issue_ids).order_by("id").all()

        issue_list = "\n".join(
            [
                self.get_merged_pr_single_issue_template(
                    title=issue.title,
                    url=self.format_comment_url(issue.get_absolute_url(), self.referrer_id),
                    environment=self.get_environment_info(issue),
                )
                for issue in issues
            ]
        )

        return MERGED_PR_COMMENT_BODY_TEMPLATE.format(issue_list=issue_list)

    def get_comment_data(
        self,
        organization: Organization,
        repo: Repository,
        pr: PullRequest,
        comment_body: str,
        issue_ids: list[int],
    ) -> dict[str, Any]:
        return {
            "body": comment_body,
        }


def process_api_error(e: ApiError) -> list[dict[str, Any]] | None:
    if e.json:
        message = e.json.get("message", "")
        if RATE_LIMITED_MESSAGE in message:
            return []
        elif "403 Forbidden" in message:
            return []
    elif e.code == 404 or e.code == 403:
        return []
    elif isinstance(e, ApiInvalidRequestError):
        return []
    return None


class GitHubIntegrationProvider(IntegrationProvider):
    key = IntegrationProviderSlug.GITHUB.value
    name = "GitHub"
    can_add_externally = True
    metadata = metadata
    integration_cls: type[IntegrationInstallation] = GitHubIntegration
    features = frozenset(
        [
            IntegrationFeatures.COMMITS,
            IntegrationFeatures.ISSUE_BASIC,
            IntegrationFeatures.ISSUE_SYNC,
            IntegrationFeatures.STACKTRACE_LINK,
            IntegrationFeatures.CODEOWNERS,
        ]
    )

    @property
    def client(self) -> GithubSetupApiClient:
        # The endpoints we need to hit at this step authenticate via JWT so no need for access token in client
        return GithubSetupApiClient()

    def post_install(
        self,
        integration: Integration,
        organization: RpcOrganization,
        *,
        extra: dict[str, Any],
    ) -> None:
        repos = repository_service.get_repositories(
            organization_id=organization.id,
            providers=[IntegrationProviderSlug.GITHUB.value, "integrations:github"],
            has_integration=False,
        )

        for repo in repos:
            migrate_repo.apply_async(
                kwargs={
                    "repo_id": repo.id,
                    "integration_id": integration.id,
                    "organization_id": organization.id,
                }
            )

        record_sync_requested(organization.id, integration.id, RepoSyncTrigger.INSTALL)
        link_all_repos.apply_async(
            kwargs={
                "integration_key": self.key,
                "integration_id": integration.id,
                "organization_id": organization.id,
            }
        )

    def get_pipeline_api_steps(self) -> ApiPipelineSteps[IntegrationPipeline]:
        return [
            OAuthLoginApiStep(),
            GithubOrganizationSelectionApiStep(),
        ]

    def get_initial_data_serializer_cls(self) -> type[InitialDataSerializer]:
        return InitialDataSerializer

    def get_installation_info(self, installation_id: str) -> Mapping[str, Any]:
        resp: Mapping[str, Any] = self.client.get_installation_info(installation_id=installation_id)
        return resp

    def build_integration(self, state: Mapping[str, str]) -> IntegrationData:
        try:
            installation = self.get_installation_info(
                state["installation_id"],
            )
        except ApiError as api_error:
            if api_error.code == 404:
                raise IntegrationError("The GitHub installation could not be found.")
            raise

        integration: IntegrationData = {
            "name": installation["account"]["login"],
            # TODO(adhiraj): This should be a constant representing the entire github cloud.
            "external_id": installation["id"],
            # GitHub identity is associated directly to the application, *not*
            # to the installation itself.
            "idp_external_id": installation["app_id"],
            "metadata": {
                # The access token will be populated upon API usage
                "access_token": None,
                "expires_at": None,
                "icon": installation["account"]["avatar_url"],
                "domain_name": installation["account"]["html_url"].replace("https://", ""),
                "account_type": installation["account"]["type"],
                "account_id": installation["account"]["id"],
                "repository_selection": installation.get("repository_selection"),
            },
            "post_install_data": {"app_id": installation["app_id"]},
        }

        if state.get("sender"):
            integration["metadata"]["sender"] = state["sender"]

        return integration

    def setup(self) -> None:
        from sentry.plugins.base import bindings

        bindings.add(
            "integration-repository.provider", GitHubRepositoryProvider, id="integrations:github"
        )


class GitHubInstallationError(StrEnum):
    INVALID_STATE = "Invalid state"
    MISSING_TOKEN = "Missing access token"
    MISSING_LOGIN = "Missing login info"
    PENDING_DELETION = "GitHub installation pending deletion."
    INSTALLATION_EXISTS = "Github installed on another Sentry organization."
    USER_MISMATCH = "Authenticated user is not the same as who installed the app."
    MISSING_INTEGRATION = "Integration does not exist."
    INVALID_INSTALLATION = "User does not have access to given installation."
    MISSING_OWNER_PRIVILEGES = (
        "Your GitHub account does not have owner privileges for the chosen organization."
    )
    FEATURE_NOT_AVAILABLE = "Your organization does not have access to this feature."
    MISSING_ORGANIZATION = "You must be logged into an organization to access this feature."


def get_install_app_url() -> str:
    name = settings.SENTRY_GITHUB_APP_NAME
    return f"https://github.com/apps/{slugify(name)}/installations/new"


def record_event(event: IntegrationPipelineViewType) -> IntegrationPipelineViewEvent:
    return IntegrationPipelineViewEvent(
        event, IntegrationDomain.SOURCE_CODE_MANAGEMENT, GitHubIntegrationProvider.key
    )


class GitHubPipelineError(Exception):
    """Raised when a GitHub pipeline step fails validation."""

    def __init__(self, message: GitHubInstallationError) -> None:
        self.message = message
        super().__init__(str(message))


@dataclass
class GitHubOAuthLoginResult:
    authenticated_user: str
    installation_info: list[GithubInstallationInfo]


def _get_owner_github_organizations(client: GithubSetupApiClient) -> list[str]:
    user_org_membership_details = client.get_organization_memberships_for_user()
    return [
        gh_org.get("organization", {}).get("login")
        for gh_org in user_org_membership_details
        if (
            gh_org.get("role", "").lower() == "admin"
            and gh_org.get("state", "").lower() == "active"
        )
    ]


def _get_eligible_multi_org_installations(
    client: GithubSetupApiClient, owner_orgs: list[str]
) -> list[GithubInstallationInfo]:
    installed_orgs = client.get_user_info_installations()
    return [
        {
            "installation_id": str(installation.get("id")),
            "github_account": installation.get("account").get("login"),
            "avatar_url": installation.get("account").get("avatar_url"),
        }
        for installation in installed_orgs["installations"]
        if (
            installation.get("account").get("login") in owner_orgs
            or installation.get("target_type") == "User"
        )
    ]


def _build_github_oauth_url(pipeline: IntegrationPipeline) -> str:
    ghip = GitHubIdentityProvider()
    redirect_uri = absolute_uri(
        reverse(
            "sentry-extension-setup",
            kwargs={"provider_id": IntegrationProviderSlug.GITHUB.value},
        )
    )
    return (
        f"{ghip.get_oauth_authorize_url()}"
        f"?client_id={ghip.get_oauth_client_id()}"
        f"&state={pipeline.signature}"
        f"&redirect_uri={redirect_uri}"
    )


def _exchange_code_for_client(code: str) -> GithubSetupApiClient:
    ghip = GitHubIdentityProvider()
    data = {
        "code": code,
        "client_id": ghip.get_oauth_client_id(),
        "client_secret": ghip.get_oauth_client_secret(),
    }

    req = safe_urlopen(url=ghip.get_oauth_access_token_url(), data=data)
    try:
        body = safe_urlread(req).decode("utf-8")
        payload = dict(parse_qsl(body))
    except Exception:
        payload = {}

    if "access_token" not in payload:
        raise GitHubPipelineError(GitHubInstallationError.MISSING_TOKEN)

    return GithubSetupApiClient(access_token=payload["access_token"])


def exchange_github_oauth(
    code: str,
    fetch_installations: bool = True,
) -> GitHubOAuthLoginResult:
    """
    Exchange an OAuth code for a GitHub access token, fetch the authenticated
    user's info, and optionally determine eligible installations.

    Raises GitHubPipelineError on failure.
    """
    client = _exchange_code_for_client(code)
    authenticated_user_info = client.get_user_info()

    installation_info: list[GithubInstallationInfo] = []
    if fetch_installations:
        owner_orgs = _get_owner_github_organizations(client)
        installation_info = _get_eligible_multi_org_installations(client, owner_orgs)

    if "login" not in authenticated_user_info:
        raise GitHubPipelineError(GitHubInstallationError.MISSING_LOGIN)

    return GitHubOAuthLoginResult(
        authenticated_user=authenticated_user_info["login"],
        installation_info=installation_info,
    )


@dataclass(frozen=True)
class GitHubAccountAccess:
    """What a GitHub user has to do with an account, as far as their own token can see."""

    authenticated_user: str
    is_controlled: bool
    """Whether it's the user's own account, or an organization where they're an active admin."""
    account_id: int | None
    installation_id: str | None
    is_suspended: bool


def _installation_login(installation: Mapping[str, Any]) -> str:
    # GitHub can omit the account, and accounts that aren't users or organizations
    # have no login.
    account: Mapping[str, Any] | None = installation.get("account")
    return ((account or {}).get("login") or "").lower()


def look_up_github_account(code: str, account: str) -> GitHubAccountAccess:
    """
    Exchange an OAuth code, and use the resulting token to look up the account with
    the login `account`.

    Raises GitHubPipelineError if the exchange fails.
    """
    client = _exchange_code_for_client(code)
    user = client.get_user_info()
    if "login" not in user:
        raise GitHubPipelineError(GitHubInstallationError.MISSING_LOGIN)

    wanted = account.lower()
    is_controlled = False
    account_id: int | None = None
    if user["login"].lower() == wanted:
        is_controlled = True
        account_id = user["id"]
    for membership in client.get_organization_memberships_for_user():
        if membership["organization"]["login"].lower() == wanted:
            is_controlled = membership["role"] == "admin" and membership["state"] == "active"
            account_id = membership["organization"]["id"]

    installation = next(
        (
            installation
            for installation in client.get_user_info_installations()["installations"]
            if _installation_login(installation) == wanted
        ),
        None,
    )
    return GitHubAccountAccess(
        authenticated_user=user["login"],
        is_controlled=is_controlled,
        account_id=account_id,
        installation_id=str(installation["id"]) if installation is not None else None,
        is_suspended=installation is not None and bool(installation.get("suspended_at")),
    )


def _build_installation_info_with_counts(
    installation_info: list[GithubInstallationInfo],
) -> list[GithubInstallationInfo]:
    """
    Enriches an installation info list with Sentry org install counts.
    """
    installation_ids = [i["installation_id"] for i in installation_info]
    counts_qs = (
        OrganizationIntegration.objects.filter(
            integration__provider=GitHubIntegrationProvider.key,
            integration__external_id__in=installation_ids,
        )
        .values("integration__external_id")
        .annotate(count=Count("id"))
    )
    counts_dict = {item["integration__external_id"]: item["count"] for item in counts_qs}

    return [
        {
            **installation,
            "count": counts_dict.get(installation["installation_id"], 0),
        }
        for installation in installation_info
    ]


def validate_org_installation_choice(
    chosen_installation_id: str,
    pipeline: IntegrationPipeline,
) -> None:
    """
    Validates a chosen GitHub installation can be linked to this Sentry org.
    Checks org consistency and that the installation belongs to the user. Binds
    chosen_installation to pipeline state.

    Raises GitHubPipelineError on validation failure.
    """
    installation_info: list[GithubInstallationInfo] = (
        pipeline.fetch_state("existing_installation_info") or []
    )

    installing_org_slug = pipeline.fetch_state("installing_organization_slug")
    if not (installing_org_slug is not None and installing_org_slug == pipeline.organization.slug):
        raise GitHubPipelineError(GitHubInstallationError.FEATURE_NOT_AVAILABLE)

    valid_ids = [i["installation_id"] for i in installation_info]
    if chosen_installation_id not in valid_ids:
        raise GitHubPipelineError(GitHubInstallationError.MISSING_OWNER_PRIVILEGES)

    pipeline.bind_state("chosen_installation", chosen_installation_id)


def user_controls_installation(github_login: str | None, installation_id: str) -> bool:
    """
    Asks GitHub whether the user controls the installation: it's on their own
    personal account, or on an organization where they're an active admin.
    `github_login` must come from a completed OAuth exchange.

    Only the app's own credentials are used, so no user token has to be kept after
    OAuth. Anything other than a clear yes from GitHub, including errors and
    suspended installations, counts as no.
    """
    # The installation_id comes from the browser; only real ids reach GitHub.
    if not github_login or not (installation_id.isascii() and installation_id.isdigit()):
        return False

    try:
        app_client = GithubSetupApiClient()
        installation = app_client.get_installation_info(installation_id)
        if installation.get("suspended_at"):
            return False

        account = installation["account"]
        if account["type"] == "User":
            return account["login"].lower() == github_login.lower()
        if account["type"] != "Organization":
            return False

        # The app is installed on the organization now, so a token for this
        # installation can read its members. Limit the token to that, and don't
        # keep it: it expires on its own within the hour.
        members_token = app_client.create_installation_token(
            installation_id, permissions={"members": "read"}
        )
        membership = GithubSetupApiClient(access_token=members_token).get_organization_membership(
            account["login"], github_login
        )
        return membership["role"] == "admin" and membership["state"] == "active"
    except ApiError:
        return False
    except Exception as e:
        # No traceback: its local variables would include the members token.
        logger.warning(
            "github.installation.control_check_failed",
            extra={"installation_id": installation_id, "error_type": type(e).__name__},
        )
        return False


def _user_controls_installation(pipeline: IntegrationPipeline, installation_id: str) -> bool:
    """
    Used when the installation.created webhook hasn't created the Integration yet,
    so there's no recorded installer to compare the user against.
    """
    return user_controls_installation(
        pipeline.fetch_state("github_authenticated_user"), installation_id
    )


def validate_github_installation(
    pipeline: IntegrationPipeline,
) -> str | None:
    """
    Resolves the installation_id from pipeline state (handling chosen_installation),
    checks for pending deletion and user mismatch against existing integrations.

    Returns the resolved installation_id, or None if the user needs to install the
    GitHub App first (caller should redirect).

    Raises GitHubPipelineError on validation failure.
    """
    chosen_installation_id = pipeline.fetch_state("chosen_installation")
    if chosen_installation_id is not None:
        pipeline.bind_state("installation_id", chosen_installation_id)

    installation_id = pipeline.fetch_state("installation_id")
    if installation_id is None:
        return None

    pending_deletion = OrganizationIntegration.objects.filter(
        integration__provider=GitHubIntegrationProvider.key,
        organization_id=pipeline.organization.id,
        status=ObjectStatus.PENDING_DELETION,
    ).exists()
    if pending_deletion:
        raise GitHubPipelineError(GitHubInstallationError.PENDING_DELETION)

    try:
        integration = Integration.objects.get(
            provider=GitHubIntegrationProvider.key,
            external_id=installation_id,
            status=ObjectStatus.ACTIVE,
        )
    except Integration.DoesNotExist:
        if chosen_installation_id is not None:
            # This installation was validated against the OAuth user's eligible
            # installations before reaching this point.
            return installation_id

        # The installation.created webhook usually hasn't arrived yet, so we
        # don't know who installed the app. Ask GitHub instead.
        if _user_controls_installation(pipeline, installation_id):
            metrics.incr("integrations.github.installation.verified_without_webhook")
            return installation_id

        metrics.incr("integrations.github.installation.missing_integration")
        raise GitHubPipelineError(GitHubInstallationError.MISSING_INTEGRATION)

    if chosen_installation_id is None:
        installer_login = integration.metadata.get("sender", {}).get("login")
        if installer_login is None:
            # Connecting an installation replaces its metadata, which drops the
            # installer the webhook recorded. A raw id for an installation that's
            # already connected isn't expected from the UI, so record when it happens.
            logger.warning(
                "github.installation.missing_installer",
                extra={
                    "integration_id": integration.id,
                    "organization_id": pipeline.organization.id,
                },
            )
            metrics.incr("integrations.github.installation.missing_installer")
            raise GitHubPipelineError(GitHubInstallationError.USER_MISMATCH)
        if pipeline.fetch_state("github_authenticated_user") != installer_login:
            raise GitHubPipelineError(GitHubInstallationError.USER_MISMATCH)

    return installation_id


class InitialDataValidatedData(TypedDict):
    installation_id: NotRequired[str]


class InitialDataSerializer(CamelSnakeSerializer[InitialDataValidatedData]):
    """Validates initial data for provider-initiated GitHub installs.

    When a user installs the GitHub App directly from GitHub, the redirect
    includes an installation_id. This serializer validates that value when
    it is forwarded as initial pipeline data.
    """

    installation_id = CharField(required=False)


class OAuthLoginStepData(TypedDict):
    oauthUrl: str


class OAuthLoginValidatedData(TypedDict):
    code: str
    state: str
    installation_id: NotRequired[str]


class OAuthLoginSerializer(CamelSnakeSerializer[OAuthLoginValidatedData]):
    code = CharField(required=True)
    state = CharField(required=True)
    # GitHub includes installation_id in the OAuth callback URL when the user
    # installs the app from GitHub's side rather than from Sentry.
    installation_id = CharField(required=False)


class OAuthLoginApiStep:
    """
    Initiates and completes the GitHub OAuth authorization flow.

    On GET (via get_step_data): returns the GitHub OAuth authorize URL. The
    frontend should open this in a popup/redirect so the user can authorize.

    On POST (via handle_post): receives the OAuth callback params (code, state,
    and optionally installation_id), exchanges the code for an access token,
    verifies the authenticated GitHub user, and discovers existing GitHub App
    installations the user has access to.

    If installation_id is present in the callback, it is bound to pipeline
    state early. This handles the case where the user started from GitHub's
    side (installing the app directly on GitHub), which redirects back with
    installation_id before OAuth has happened. The installation_id persists
    in pipeline state across the OAuth redirect, so the later installation
    validation step can find it without requiring user action.
    """

    step_name = "oauth_login"

    def get_step_data(
        self, pipeline: IntegrationPipeline, request: HttpRequest
    ) -> OAuthLoginStepData:
        return {"oauthUrl": _build_github_oauth_url(pipeline)}

    def get_serializer_cls(self) -> type:
        return OAuthLoginSerializer

    def handle_post(
        self,
        validated_data: OAuthLoginValidatedData,
        pipeline: IntegrationPipeline,
        request: HttpRequest,
    ) -> PipelineStepResult:
        with record_event(IntegrationPipelineViewType.OAUTH_LOGIN).capture() as lifecycle:
            lifecycle.add_extra("organization_id", pipeline.organization.id)

            if installation_id := validated_data.get("installation_id"):
                pipeline.bind_state("installation_id", installation_id)

            if validated_data["state"] != pipeline.signature:
                lifecycle.record_failure(GitHubInstallationError.INVALID_STATE)
                return PipelineStepResult.error(GitHubInstallationError.INVALID_STATE)

            try:
                result = exchange_github_oauth(code=validated_data["code"])
            except GitHubPipelineError as e:
                lifecycle.record_failure(e.message)
                return PipelineStepResult.error(e.message)

            if result.installation_info:
                pipeline.bind_state("existing_installation_info", result.installation_info)
            pipeline.bind_state("github_authenticated_user", result.authenticated_user)
            return PipelineStepResult.advance()


class GithubInstallationApiInfo(TypedDict):
    installationId: str
    githubAccount: str
    avatarUrl: str
    count: NotRequired[int | None]


class OrgSelectionStepData(TypedDict):
    installAppUrl: str
    installationInfo: list[GithubInstallationApiInfo]


class OrgSelectionValidatedData(TypedDict):
    chosen_installation_id: NotRequired[str]
    installation_id: NotRequired[str]


class OrgSelectionSerializer(CamelSnakeSerializer[OrgSelectionValidatedData]):
    chosen_installation_id = CharField(required=False, allow_blank=True)
    installation_id = CharField(required=False)


class GithubOrganizationSelectionApiStep:
    """
    Connects a GitHub App installation to the user's Sentry org.

    On GET: returns the list of GitHub orgs/accounts where the authenticated
    user has the app installed, enriched with how many Sentry orgs already use
    each installation.

    On POST: handles three cases:
      1. User selected an existing installation (chosen_installation_id) —
         validates multi-org eligibility, org consistency, and ownership.
      2. User completed the GitHub App install popup and the frontend posted
         back the new installation_id.
      3. The installation_id is already in pipeline state from the user
         clicking "Install" on github.com and being redirected into this flow.

    Cases 2 and 3 both go through validate_github_installation. If no
    installation_id is available yet, returns a stay result prompting the
    user to install the app.
    """

    step_name = "org_selection"

    def get_step_data(
        self, pipeline: IntegrationPipeline, request: HttpRequest
    ) -> OrgSelectionStepData:
        install_app_url = get_install_app_url()

        installation_info: list[GithubInstallationInfo] = list(
            pipeline.fetch_state("existing_installation_info") or []
        )
        if not installation_info:
            return {"installationInfo": [], "installAppUrl": install_app_url}

        # Bind the installing org slug so we can validate it hasn't changed when
        # the user submits their choice (same logic as the template flow).
        pipeline.bind_state("installing_organization_slug", pipeline.organization.slug)

        enriched = _build_installation_info_with_counts(installation_info)
        return {
            "installAppUrl": install_app_url,
            "installationInfo": [
                {
                    "installationId": info["installation_id"],
                    "githubAccount": info["github_account"],
                    "avatarUrl": info.get("avatar_url", ""),
                    "count": info.get("count"),
                }
                for info in enriched
            ],
        }

    def get_serializer_cls(self) -> type | None:
        return OrgSelectionSerializer

    def handle_post(
        self,
        validated_data: OrgSelectionValidatedData,
        pipeline: IntegrationPipeline,
        request: HttpRequest,
    ) -> PipelineStepResult:
        with record_event(
            IntegrationPipelineViewType.ORGANIZATION_SELECTION
        ).capture() as lifecycle:
            lifecycle.add_extra("organization_id", pipeline.organization.id)

            # If the user completed the GitHub App install popup, bind the
            # installation_id and validate it
            if post_installation_id := validated_data.get("installation_id"):
                pipeline.bind_state("installation_id", post_installation_id)

            # If the user selected a GitHub app installation from the list
            # validate their choice and bind the installation_id.
            chosen_installation_id = validated_data.get("chosen_installation_id")
            if chosen_installation_id:
                try:
                    validate_org_installation_choice(chosen_installation_id, pipeline)
                except GitHubPipelineError as e:
                    lifecycle.record_failure(e.message)
                    return PipelineStepResult.error(e.message)
                pipeline.bind_state("installation_id", chosen_installation_id)

            # Validate whatever installation_id is in pipeline state — handles
            # pending deletion check and user mismatch against existing integrations.
            try:
                installation_id = validate_github_installation(pipeline)
            except GitHubPipelineError as e:
                lifecycle.record_failure(e.message)
                return PipelineStepResult.error(e.message)

            if installation_id is None:
                return PipelineStepResult.stay(data={"installAppUrl": get_install_app_url()})

            return PipelineStepResult.advance()
