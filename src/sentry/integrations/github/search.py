from typing import TYPE_CHECKING, TypeVar

from rest_framework.response import Response

from sentry.api.base import control_silo_endpoint
from sentry.exceptions import InvalidIdentity
from sentry.integrations.github.integration import GitHubIntegration
from sentry.integrations.github_enterprise.integration import GitHubEnterpriseIntegration
from sentry.integrations.source_code_management.issues import SourceCodeIssueIntegration
from sentry.integrations.source_code_management.metrics import (
    SCMIntegrationInteractionType,
    SourceCodeSearchEndpointHaltReason,
)
from sentry.integrations.source_code_management.search import (
    PROVIDER_ERRORS,
    SourceCodeSearchEndpoint,
)
from sentry.integrations.utils.metrics import EventLifecycle
from sentry.shared_integrations.exceptions import ApiError, IntegrationError

T = TypeVar("T", bound=SourceCodeIssueIntegration)

PAGE_LIMIT = 1

if TYPE_CHECKING:
    _SearchEndpointBase = SourceCodeSearchEndpoint[GitHubIntegration | GitHubEnterpriseIntegration]
else:
    _SearchEndpointBase = SourceCodeSearchEndpoint


@control_silo_endpoint
class GithubSharedSearchEndpoint(_SearchEndpointBase):
    """NOTE: This endpoint is a shared search endpoint for Github and Github Enterprise integrations."""

    @property
    def repository_field(self) -> str:
        return "repo"

    @property
    def integration_provider(self) -> str | None:
        return None

    @property
    def installation_class(
        self,
    ) -> (
        type[GitHubIntegration] | tuple[type[GitHubIntegration], type[GitHubEnterpriseIntegration]]
    ):
        return (GitHubIntegration, GitHubEnterpriseIntegration)

    def handle_search_issues(self, installation: T, query: str, repo: str | None) -> Response:
        with self.record_event(
            SCMIntegrationInteractionType.HANDLE_SEARCH_ISSUES,
            organization_id=installation.organization_id,
            integration_id=installation.org_integration.integration_id,
        ).capture() as lifecycle:
            assert repo

            try:
                response = installation.search_issues(query=f"repo:{repo} {query}")
            except PROVIDER_ERRORS as error:
                if isinstance(error, ApiError) and error.code == 403:
                    lifecycle.record_halt(str(SourceCodeSearchEndpointHaltReason.RATE_LIMITED))
                    return Response({"detail": "Rate limit exceeded"}, status=429)
                assert isinstance(installation, self.installation_class)
                return self.handle_provider_error(installation, error, lifecycle)

            assert isinstance(response, dict)
            return Response(
                [
                    {"label": "#{} {}".format(i["number"], i["title"]), "value": i["number"]}
                    for i in response.get("items", [])
                ]
            )

    def handle_search_repositories_error(
        self,
        installation: T,
        error: Exception,
        lifecycle: EventLifecycle,
    ) -> Response:
        if isinstance(error, ApiError):
            if error.code in {403, 429}:
                lifecycle.record_halt(str(SourceCodeSearchEndpointHaltReason.RATE_LIMITED))
                return Response({"detail": "Rate limit exceeded"}, status=429)
            if error.code == 422:
                lifecycle.record_halt(
                    str(SourceCodeSearchEndpointHaltReason.MISSING_REPOSITORY_OR_NO_ACCESS)
                )
                return Response(
                    {
                        "detail": "Repositories could not be searched because they do not exist, or you do not have access to them."
                    },
                    status=404,
                )
        assert isinstance(installation, self.installation_class)
        return super().handle_search_repositories_error(installation, error, lifecycle)

    def handle_search_field(
        self, installation: T, field: str, query: str, repo: str | None
    ) -> Response | None:
        if field not in {"assignee", "labels"}:
            return None
        if not repo:
            return Response([])
        if repo.count("/") != 1:
            return Response({"detail": "Invalid repository"}, status=400)

        assert isinstance(installation, self.installation_class)
        try:
            if field == "assignee":
                choices = installation.get_allowed_assignees(repo, query)
            elif not query:
                # TODO: Use GraphQL for label preloads after validating the query across supported
                # GHES versions.
                owner, repo_name = repo.split("/", 1)
                choices = installation.get_repo_labels(owner, repo_name, PAGE_LIMIT)
            else:
                choices = installation.search_repo_labels(repo, query)
        except (IntegrationError, InvalidIdentity) as error:
            if installation.is_broken_integration_error(error) == "rate_limited":
                return Response({"detail": "Rate limit exceeded"}, status=429)
            return Response({"detail": "Unable to fetch options from GitHub"}, status=400)

        return Response([{"label": label, "value": value} for value, label in choices])
