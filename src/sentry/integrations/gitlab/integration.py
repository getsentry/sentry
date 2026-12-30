from __future__ import annotations

import logging
import secrets
from collections.abc import Mapping, MutableMapping
from typing import Any
from urllib.parse import urlparse

from django.db import router, transaction
from django.http.request import HttpRequest
from django.urls import reverse
from django.utils.translation import gettext_lazy as _
from rest_framework.fields import BooleanField, CharField, URLField

from sentry import features, options
from sentry.api.serializers.rest_framework.base import CamelSnakeSerializer
from sentry.identity.gitlab.provider import GitlabIdentityProvider, get_oauth_data, get_user_info
from sentry.identity.oauth2 import OAuth2ApiStep
from sentry.integrations.base import (
    FeatureDescription,
    IntegrationData,
    IntegrationFeatures,
    IntegrationMetadata,
    IntegrationProvider,
)
from sentry.integrations.gitlab.commit_authors import get_or_create_commit_author
from sentry.integrations.gitlab.constants import GITLAB_CLOUD_BASE_URL
from sentry.integrations.gitlab.types import GitLabIssueStatus
from sentry.integrations.models.integration import Integration
from sentry.integrations.models.integration_external_project import IntegrationExternalProject
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.integrations.pipeline import IntegrationPipeline
from sentry.integrations.referrer_ids import GITLAB_PR_BOT_REFERRER
from sentry.integrations.services.integration import integration_service
from sentry.integrations.services.repository import repository_service
from sentry.integrations.services.repository.model import RpcRepository
from sentry.integrations.source_code_management.commit_context import (
    CommitContextIntegration,
    PRCommentWorkflow,
)
from sentry.integrations.source_code_management.repo_sync_status import (
    RepoSyncTrigger,
    record_sync_requested,
)
from sentry.integrations.source_code_management.repository import (
    RepositoryInfo,
    RepositoryIntegration,
)
from sentry.integrations.source_code_management.sync_repos import sync_repos_for_org
from sentry.integrations.source_code_management.url import url_is_under
from sentry.integrations.types import HaltReason, IntegrationProviderSlug
from sentry.models.commitauthor import CommitAuthor
from sentry.models.group import Group
from sentry.models.organization import Organization
from sentry.models.pullrequest import PullRequest
from sentry.models.repository import Repository
from sentry.organizations.services.organization import organization_service
from sentry.organizations.services.organization.model import RpcOrganization
from sentry.pipeline.types import PipelineStepResult
from sentry.pipeline.views.base import ApiPipelineSteps
from sentry.shared_integrations.exceptions import (
    ApiError,
    ApiForbiddenError,
    ApiUnauthorized,
    IntegrationConfigurationError,
    IntegrationError,
    IntegrationProviderError,
)
from sentry.snuba.referrer import Referrer
from sentry.users.models.identity import Identity
from sentry.utils import metrics
from sentry.utils.http import absolute_uri

from .client import GitLabApiClient, GitLabSetupApiClient
from .issue_sync import GitlabIssueSyncSpec
from .issues import GitlabIssuesSpec
from .repository import GitlabRepositoryProvider
from .utils import build_integration_external_id, parse_gitlab_blob_url

logger = logging.getLogger("sentry.integrations.gitlab")

DESCRIPTION = """
Connect your Sentry organization to an organization in your GitLab instance or gitlab.com, enabling the following features:
"""

FEATURES = [
    FeatureDescription(
        """
        Get automated code reviews from Seer on your GitLab merge requests,
        surfacing bugs and issues before they reach production.
        """,
        IntegrationFeatures.SEER_CONTEXT,
    ),
    FeatureDescription(
        """
        Let Seer's Autofix find the root cause of your Sentry issues and open a
        merge request with the fix.
        """,
        IntegrationFeatures.SEER_CONTEXT,
    ),
    FeatureDescription(
        """
        Track commits and releases (learn more
        [here](https://docs.sentry.io/learn/releases/))
        """,
        IntegrationFeatures.COMMITS,
    ),
    FeatureDescription(
        """
        Resolve Sentry issues via GitLab commits and merge requests by
        including `Fixes PROJ-ID` in the message
        """,
        IntegrationFeatures.COMMITS,
    ),
    FeatureDescription(
        """
        Create GitLab issues from Sentry
        """,
        IntegrationFeatures.ISSUE_BASIC,
    ),
    FeatureDescription(
        """
        Link Sentry issues to existing GitLab issues
        """,
        IntegrationFeatures.ISSUE_BASIC,
    ),
    FeatureDescription(
        """
        Link your Sentry stack traces back to your GitLab source code with stack
        trace linking.
        """,
        IntegrationFeatures.STACKTRACE_LINK,
    ),
    FeatureDescription(
        """
        Import your GitLab [CODEOWNERS file](https://docs.sentry.io/product/integrations/source-code-mgmt/gitlab/#code-owners) and use it alongside your ownership rules to assign Sentry issues.
        """,
        IntegrationFeatures.CODEOWNERS,
    ),
]

metadata = IntegrationMetadata(
    description=DESCRIPTION.strip(),
    features=FEATURES,
    author="The Sentry Team",
    noun=_("Installation"),
    issue_url="https://github.com/getsentry/sentry/issues/new?assignees=&labels=Component:%20Integrations&template=bug.yml&title=GitLab%20Integration%20Problem",
    source_url="https://github.com/getsentry/sentry/tree/master/src/sentry/integrations/gitlab",
    aspects={},
)


class GitlabIntegration(
    RepositoryIntegration[GitLabApiClient],
    GitlabIssuesSpec,
    GitlabIssueSyncSpec,
    CommitContextIntegration,
):
    codeowners_locations = ["CODEOWNERS", ".gitlab/CODEOWNERS", "docs/CODEOWNERS"]

    @property
    def integration_name(self) -> str:
        return IntegrationProviderSlug.GITLAB

    @property
    def integration_id(self) -> int:
        return self.model.id

    def get_client(self) -> GitLabApiClient:
        try:
            # eagerly populate this just for the error message
            self.default_identity
        except Identity.DoesNotExist as e:
            raise IntegrationConfigurationError("Identity not found.") from e
        else:
            return GitLabApiClient(self)

    # IntegrationInstallation methods
    def error_message_from_json(self, data: Mapping[str, Any]) -> object:
        """
        Extract error messages from gitlab API errors.
        Generic errors come in the `error` key while validation errors
        are generally in `message`.

        See https://docs.gitlab.com/ee/api/#data-validation-and-error-reporting
        """
        if "message" in data:
            return data["message"]
        if "error" in data:
            return data["error"]
        return None

    def is_customer_hosted(self) -> bool:
        return self.model.metadata.get("base_url", "").rstrip("/") != GITLAB_CLOUD_BASE_URL

    def is_broken_integration_error(self, exc: Exception) -> HaltReason | None:
        # get_repositories wraps 401s and 403s in IntegrationConfigurationError. GitLab refused
        # the login, so it isn't a settings problem.
        if isinstance(exc, IntegrationConfigurationError) and isinstance(
            exc.__cause__, (ApiForbiddenError, ApiUnauthorized)
        ):
            return "unauthorized"
        # Other errors aren't wrapped in IntegrationError, so plain ApiError bubbles up directly.
        # 403/404 indicate a terminally broken integration (blocked account, revoked access,
        # deleted group).
        if isinstance(exc, ApiError):
            if exc.code == 404:
                return "configuration_error"
            # The instance URL redirects, e.g. http to https. Redirects aren't followed for a
            # token refresh, so it fails until the URL is fixed.
            if exc.code is not None and 300 <= exc.code < 400:
                return "configuration_error"
            if exc.code == 403:
                return "unauthorized"
        return super().is_broken_integration_error(exc)

    # RepositoryIntegration methods

    def has_repo_access(self, repo: RpcRepository) -> bool:
        # TODO: define this, used to migrate repositories
        return False

    def get_repo_external_id(self, repo: Mapping[str, Any]) -> str:
        instance = self.model.metadata["instance"]
        return f"{instance}:{repo['id']}"

    def get_repositories(
        self,
        query: str | None = None,
        page_number_limit: int | None = None,
        accessible_only: bool = False,
        use_cache: bool = False,
        raise_on_page_limit: bool = False,
        parallel: bool = False,
    ) -> list[RepositoryInfo]:
        try:
            # Note: gitlab projects are the same things as repos everywhere else
            group = self.get_group_id()
            resp = self.get_client().search_projects(group, query)
            # GitLab returns {"status": "error", ...} when the group is
            # inaccessible. The pagination layer turns that dict into a list
            # of its keys (e.g. ["status", "error"]), which would crash the
            # list comprehension below with TypeError on str["id"].
            if resp and not isinstance(resp[0], dict):
                raise IntegrationError(
                    "Expected list of projects from GitLab, got unexpected response"
                )
            instance = self.model.metadata["instance"]
            return [
                {
                    "identifier": str(repo["id"]),
                    "name": repo["name_with_namespace"],
                    "external_id": self.get_repo_external_id(repo),
                    "url": repo["web_url"],
                    "instance": instance,
                    "path": repo["path_with_namespace"],
                    "project_id": repo["id"],
                }
                for repo in resp
            ]
        except (ApiForbiddenError, ApiUnauthorized) as e:
            raise IntegrationConfigurationError(self.message_from_error(e)) from e

    def source_url_matches(self, url: str) -> bool:
        # base_url carries the instance's path prefix, and the group path is what tells
        # integrations on one instance apart. Installs from before October 2018 can
        # store base_url with a trailing slash.
        base_url = self.model.metadata["base_url"].rstrip("/")
        group_path = self.model.metadata["domain_name"].partition("/")[2]
        return url_is_under(url, f"{base_url}/{group_path}")

    def format_source_url(self, repo: Repository, filepath: str, branch: str | None) -> str:
        base_url = self.model.metadata["base_url"]
        repo_name = repo.config["path"]

        # Must format the url ourselves since `check_file` is a head request
        # "https://gitlab.com/gitlab-org/gitlab/blob/master/README.md"
        return f"{base_url}/{repo_name}/blob/{branch}/{filepath}"

    def extract_branch_from_source_url(self, repo: Repository, url: str) -> str:
        if not repo.url:
            return ""
        branch, _ = parse_gitlab_blob_url(repo.url, url)
        return branch

    def extract_source_path_from_source_url(self, repo: Repository, url: str) -> str:
        if not repo.url:
            return ""
        _, source_path = parse_gitlab_blob_url(repo.url, url)
        return source_path

    # IssueSyncIntegration methods

    def _get_organization_config_default_values(self) -> list[dict[str, Any]]:
        config: list[dict[str, Any]] = []

        if self.check_feature_flag():
            config.extend(
                [
                    {
                        "name": self.inbound_assignee_key,
                        "type": "boolean",
                        "label": _("Sync GitLab Assignment to Sentry"),
                        "help": _(
                            "When an issue is assigned in GitLab, assign its linked Sentry issue to the same user."
                        ),
                        "default": False,
                    },
                    {
                        "name": self.outbound_assignee_key,
                        "type": "boolean",
                        "label": _("Sync Sentry Assignment to GitLab"),
                        "help": _(
                            "When an issue is assigned in Sentry, assign its linked GitLab issue to the same user."
                        ),
                        "default": False,
                    },
                    {
                        "name": self.comment_key,
                        "type": "boolean",
                        "label": _("Sync Sentry Comments to GitLab"),
                        "help": _("Post comments from Sentry issues to linked GitLab issues"),
                    },
                    {
                        "name": self.inbound_status_key,
                        "type": "boolean",
                        "label": _("Sync GitLab Status to Sentry"),
                        "help": _(
                            "When a GitLab issue is marked closed, resolve its linked issue in Sentry. "
                            "When a GitLab issue is reopened, unresolve its linked Sentry issue."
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
                            "Select what action to take on Sentry Issue when GitLab ticket is marked Closed."
                        ),
                    },
                ]
            )

        return config

    def get_organization_config(self) -> list[dict[str, Any]]:
        config = self._get_organization_config_default_values()

        context = organization_service.get_organization_by_id(
            id=self.organization_id, include_projects=False, include_teams=False
        )
        assert context, "organizationcontext must exist to get org"
        organization = context.organization

        has_issue_sync = features.has("organizations:integrations-issue-sync", organization)

        # Add outbound status sync configuration if feature flag is enabled
        if self.check_feature_flag():
            # Get currently configured external projects to display their labels
            current_project_items = []
            if self.org_integration:
                external_projects = IntegrationExternalProject.objects.filter(
                    organization_integration_id=self.org_integration.id
                )

                if external_projects.exists():
                    current_project_items = [
                        {"value": project.external_id, "label": project.name}
                        for project in external_projects
                    ]

            config.insert(
                0,
                {
                    "name": self.outbound_status_key,
                    "type": "choice_mapper",
                    "label": _("Sync Sentry Status to GitLab"),
                    "help": _(
                        "When a Sentry issue changes status, change the status of the linked ticket in GitLab."
                    ),
                    "addButtonText": _("Add GitLab Project"),
                    "addDropdown": {
                        "emptyMessage": _("All projects configured"),
                        "noResultsMessage": _("Could not find GitLab project"),
                        "items": current_project_items,
                        "url": reverse(
                            "sentry-extensions-gitlab-search",
                            args=[organization.slug, self.model.id],
                        ),
                        "searchField": "project",
                    },
                    "mappedSelectors": {
                        "on_resolve": {"choices": GitLabIssueStatus.get_choices()},
                        "on_unresolve": {"choices": GitLabIssueStatus.get_choices()},
                    },
                    "columnLabels": {
                        "on_resolve": _("When resolved"),
                        "on_unresolve": _("When unresolved"),
                    },
                    "mappedColumnLabel": _("GitLab Project"),
                    "formatMessageValue": False,
                },
            )

        if not has_issue_sync:
            for field in config:
                field["disabled"] = True
                field["disabledReason"] = _(
                    "Your organization does not have access to this feature"
                )

        # PR-comment toggle is self-serveable regardless of issue-sync
        # entitlement, so it is appended after the gating loop.
        config.append(
            {
                "name": "pr_comments",
                "type": "boolean",
                "label": _("Enable Comments on Suspect Pull Requests"),
                "help": _(
                    "Allow Sentry to comment on recent pull requests suspected of causing issues."
                ),
                "default": False,
            }
        )

        return config

    def update_organization_config(self, data: MutableMapping[str, Any]) -> None:
        if not self.org_integration:
            return

        config = self.org_integration.config

        # Handle status sync configuration
        if "sync_status_forward" in data:
            project_mappings = data.pop("sync_status_forward")

            # Validate that all mappings have both statuses
            if any(
                not mapping.get("on_unresolve") or not mapping.get("on_resolve")
                for mapping in project_mappings.values()
            ):
                raise IntegrationError("Resolve and unresolve status are required.")

            data["sync_status_forward"] = bool(project_mappings)

            with transaction.atomic(router.db_for_write(IntegrationExternalProject)):
                IntegrationExternalProject.objects.filter(
                    organization_integration_id=self.org_integration.id
                ).delete()

                for project_path, statuses in project_mappings.items():
                    # Validate status values
                    valid_statuses = {
                        GitLabIssueStatus.OPENED.value,
                        GitLabIssueStatus.CLOSED.value,
                    }
                    if statuses["on_resolve"] not in valid_statuses:
                        raise IntegrationError(
                            f"Invalid resolve status: {statuses['on_resolve']}. Must be 'opened' or 'closed'."
                        )
                    if statuses["on_unresolve"] not in valid_statuses:
                        raise IntegrationError(
                            f"Invalid unresolve status: {statuses['on_unresolve']}. Must be 'opened' or 'closed'."
                        )

                    IntegrationExternalProject.objects.create(
                        organization_integration_id=self.org_integration.id,
                        external_id=project_path,
                        name=project_path,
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

        repository_service.schedule_update_gitlab_project_webhooks(
            integration_id=self.model.id,
            organization_id=self.organization_id,
        )

    # CommitContextIntegration methods

    def get_or_create_commit_author(
        self, organization_id: int, email: str, name: str | None
    ) -> CommitAuthor:
        return get_or_create_commit_author(self.model, organization_id, email=email, name=name)

    def on_create_or_update_comment_error(self, api_error: ApiError, metrics_base: str) -> bool:
        if api_error.code == 429:
            metrics.incr(
                metrics_base.format(integration=self.integration_name, key="error"),
                tags={"type": "rate_limited_error"},
            )
            return True

        return False

    def _get_debug_metadata_keys(self) -> list[str]:
        return ["domain_name", "group_id", "include_subgroups", "verify_ssl", "base_url"]

    # Gitlab only functions

    def get_group_id(self) -> int | None:
        return self.model.metadata.get("group_id")

    def search_projects(self, query: str | None) -> list[Mapping[str, object]]:
        client = self.get_client()
        group_id = self.get_group_id()
        return client.search_projects(group_id, query)

    # TODO(cathy): define in issue ABC
    def search_issues(self, query: str | None, **kwargs: Any) -> list[dict[str, Any]]:
        client = self.get_client()
        project_id = kwargs["project_id"]
        iids = kwargs["iids"]
        resp = client.search_project_issues(project_id, query, iids)
        assert isinstance(resp, list)
        return resp

    def get_pr_comment_workflow(self) -> PRCommentWorkflow:
        return GitlabPRCommentWorkflow(integration=self)


MERGED_PR_COMMENT_BODY_TEMPLATE = """\
## Issues attributed to commits in this merge request
The following issues were detected after merging:

{issue_list}""".rstrip()


class GitlabPRCommentWorkflow(PRCommentWorkflow):
    referrer = Referrer.GITLAB_PR_COMMENT_BOT
    referrer_id = GITLAB_PR_BOT_REFERRER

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


class InstallationConfigSerializer(CamelSnakeSerializer[dict[str, Any]]):
    url = URLField(required=False, default="https://gitlab.com")
    group = CharField(required=False, allow_blank=True, default="")
    include_subgroups = BooleanField(required=False, default=False)
    verify_ssl = BooleanField(required=False, default=True)
    client_id = CharField(required=True)
    client_secret = CharField(required=True)


class InstallationConfigApiStep:
    """
    Collects GitLab instance configuration: URL, group path, OAuth
    credentials, and SSL/subgroup preferences.

    On POST, validates the form data, binds ``installation_data`` and
    ``oauth_config_information`` to pipeline state, then advances.
    """

    step_name = "installation_config"

    def get_step_data(self, pipeline: IntegrationPipeline, request: HttpRequest) -> dict[str, Any]:
        return {
            "defaults": {
                "verifySsl": True,
                "includeSubgroups": False,
            },
            "setupValues": [
                {"label": "Name", "value": "Sentry"},
                {
                    "label": "Redirect URI",
                    "value": absolute_uri("/extensions/gitlab/setup/"),
                },
                {"label": "Scopes", "value": "api"},
            ],
        }

    def get_serializer_cls(self) -> type:
        return InstallationConfigSerializer

    def handle_post(
        self,
        validated_data: dict[str, Any],
        pipeline: IntegrationPipeline,
        request: HttpRequest,
    ) -> PipelineStepResult:
        # Strip trailing slash from URL to avoid invalid URLs downstream
        validated_data["url"] = validated_data["url"].rstrip("/")

        pipeline.bind_state("installation_data", validated_data)

        pipeline.bind_state(
            "oauth_config_information",
            {
                "access_token_url": f"{validated_data['url']}/oauth/token",
                "authorize_url": f"{validated_data['url']}/oauth/authorize",
                "client_id": validated_data["client_id"],
                "client_secret": validated_data["client_secret"],
                "verify_ssl": validated_data["verify_ssl"],
            },
        )

        pipeline.get_logger().info(
            "gitlab.setup.installation-config-api-step.success",
            extra={
                "base_url": validated_data["url"],
                "client_id": validated_data["client_id"],
                "verify_ssl": validated_data["verify_ssl"],
            },
        )
        return PipelineStepResult.advance()


class GitlabIntegrationProvider(IntegrationProvider):
    key = IntegrationProviderSlug.GITLAB.value
    name = "GitLab"
    metadata = metadata
    integration_cls = GitlabIntegration

    needs_default_identity = True
    reject_pending_deletion_reinstall = True

    features = frozenset(
        [
            IntegrationFeatures.ISSUE_BASIC,
            IntegrationFeatures.COMMITS,
            IntegrationFeatures.STACKTRACE_LINK,
            IntegrationFeatures.CODEOWNERS,
        ]
    )

    def post_install(
        self,
        integration: Integration,
        organization: RpcOrganization,
        *,
        extra: dict[str, Any],
    ) -> None:
        if not options.get("gitlab.webhook-update-on-install.enabled"):
            return

        org_integration = OrganizationIntegration.objects.get(
            organization_id=organization.id, integration_id=integration.id
        )
        # Discover and relink repositories without waiting for the daily sync cycle.
        record_sync_requested(organization.id, integration.id, RepoSyncTrigger.INSTALL)
        sync_repos_for_org.delay(organization_integration_id=org_integration.id, track_status=True)

        # A recent settings save must not suppress repair of retained hooks on reinstall.
        repository_service.schedule_update_gitlab_project_webhooks(
            organization_id=organization.id,
            integration_id=integration.id,
            force=True,
        )

    def get_group_info(
        self, access_token: str, installation_data: Mapping[str, Any]
    ) -> Mapping[str, Any]:
        client = GitLabSetupApiClient(
            base_url=installation_data["url"],
            access_token=access_token,
            verify_ssl=installation_data["verify_ssl"],
        )

        requested_group = installation_data["group"]
        try:
            resp = client.get_group(requested_group)
            return resp.json
        except ApiError as e:
            self.get_logger().info(
                "gitlab.installation.get-group-info-failure",
                extra={
                    "base_url": installation_data["url"],
                    "verify_ssl": installation_data["verify_ssl"],
                    "group": requested_group,
                    "include_subgroups": installation_data["include_subgroups"],
                    "error_message": str(e),
                    "error_status": e.code,
                },
            )
            # We raise IntegrationProviderError to prevent a Sentry Issue from being created as this is an expected
            # error, and we just want to invoke the error message to the user.
            raise IntegrationProviderError(
                f"The requested GitLab group {requested_group} could not be found."
            )

    def _make_oauth_api_step(self) -> OAuth2ApiStep:
        oauth_info = self.pipeline._fetch_state("oauth_config_information")
        if oauth_info is None:
            raise AssertionError("pipeline called out of order")
        return OAuth2ApiStep(
            authorize_url=oauth_info["authorize_url"],
            client_id=oauth_info["client_id"],
            client_secret=oauth_info["client_secret"],
            access_token_url=oauth_info["access_token_url"],
            scope=" ".join(sorted(GitlabIdentityProvider.oauth_scopes)),
            redirect_url=absolute_uri("/extensions/gitlab/setup/"),
            verify_ssl=oauth_info.get("verify_ssl", True),
            bind_key="oauth_data",
        )

    def get_pipeline_api_steps(self) -> ApiPipelineSteps[IntegrationPipeline]:
        return [
            InstallationConfigApiStep(),
            lambda: self._make_oauth_api_step(),
        ]

    def _get_external_id(self, hostname: str, group_id: int | None) -> str:
        """
        Each organization gets its own integration.
        The external_id is embedded in the webhook token, which is how inbound hooks find
        their integration.
        """
        assert self.pipeline.organization is not None
        return build_integration_external_id(hostname, group_id, self.pipeline.organization.id)

    def build_integration(self, state: Mapping[str, Any]) -> IntegrationData:
        data = state["oauth_data"]

        # Gitlab requires the client_id and client_secret for refreshing the access tokens
        oauth_config = state.get("oauth_config_information", {})
        oauth_data = {
            **get_oauth_data(data),
            "client_id": oauth_config.get("client_id"),
            "client_secret": oauth_config.get("client_secret"),
        }

        user = get_user_info(data["access_token"], state["installation_data"])
        scopes = sorted(GitlabIdentityProvider.oauth_scopes)
        base_url = state["installation_data"]["url"]

        requested_group = state["installation_data"].get("group")
        if requested_group:
            group = self.get_group_info(data["access_token"], state["installation_data"])
            group_id = group.get("id")
            if not group_id or not isinstance(group_id, int):
                raise IntegrationError("Malformed group provided")
            include_subgroups = state["installation_data"]["include_subgroups"]
        else:
            group = {}
            group_id = None
            include_subgroups = False

        hostname = urlparse(base_url).netloc
        verify_ssl = state["installation_data"]["verify_ssl"]

        assert self.pipeline.organization is not None
        legacy_scope = group_id if group_id is not None else "_instance_"
        legacy_external_id = f"{hostname}:{legacy_scope}"
        if OrganizationIntegration.objects.filter(
            organization_id=self.pipeline.organization.id,
            integration__provider=self.key,
            integration__external_id=legacy_external_id,
        ).exists():
            raise IntegrationError(
                _(
                    "This GitLab integration cannot be reinstalled in its current format. "
                    "Remove the existing integration before installing it again. "
                    "We apologize for the inconvenience. Please contact Sentry Support "
                    "if you need help."
                )
            )

        external_id = self._get_external_id(hostname, group_id)

        # Hooks on GitLab outlive the org integration that created them, so the
        # secret has to survive a reinstall. No status filter: a disabled row still
        # owns hooks carrying its secret.
        existing = Integration.objects.get_or_none(provider=self.key, external_id=external_id)
        webhook_secret = existing.metadata.get("webhook_secret") if existing else None
        if not webhook_secret:
            webhook_secret = secrets.token_hex(20)

        return {
            "name": group.get("full_name", hostname),
            "external_id": external_id,
            "metadata": {
                "icon": group.get("avatar_url"),
                "instance": hostname,
                "domain_name": "{}/{}".format(hostname, group.get("full_path", "")).rstrip("/"),
                "scopes": scopes,
                "verify_ssl": verify_ssl,
                "base_url": base_url,
                "webhook_secret": webhook_secret,
                "group_id": group_id,
                "include_subgroups": include_subgroups,
            },
            "user_identity": {
                "type": IntegrationProviderSlug.GITLAB.value,
                "external_id": "{}:{}".format(hostname, user["id"]),
                "scopes": scopes,
                "data": oauth_data,
            },
            "post_install_data": {
                "redirect_url_format": absolute_uri(
                    f"/settings/{{org_slug}}/integrations/{self.key}/"
                ),
            },
        }

    def setup(self) -> None:
        from sentry.plugins.base import bindings

        bindings.add(
            "integration-repository.provider", GitlabRepositoryProvider, id="integrations:gitlab"
        )
