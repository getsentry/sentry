from typing import TYPE_CHECKING, TypeVar

from rest_framework.response import Response

from sentry.api.base import control_silo_endpoint
from sentry.integrations.gitlab.integration import GitlabIntegration
from sentry.integrations.source_code_management.issues import SourceCodeIssueIntegration
from sentry.integrations.source_code_management.metrics import SCMIntegrationInteractionType
from sentry.integrations.source_code_management.search import (
    PROVIDER_ERRORS,
    SourceCodeSearchEndpoint,
)
from sentry.integrations.types import IntegrationProviderSlug

T = TypeVar("T", bound=SourceCodeIssueIntegration)

if TYPE_CHECKING:
    _SearchEndpointBase = SourceCodeSearchEndpoint[GitlabIntegration]
else:
    _SearchEndpointBase = SourceCodeSearchEndpoint


@control_silo_endpoint
class GitlabIssueSearchEndpoint(_SearchEndpointBase):
    @property
    def repository_field(self) -> str:
        return "project"

    @property
    def integration_provider(self) -> str:
        return IntegrationProviderSlug.GITLAB.value

    @property
    def installation_class(self) -> type[GitlabIntegration]:
        return GitlabIntegration

    def handle_search_issues(self, installation: T, query: str, repo: str | None) -> Response:
        with self.record_event(
            SCMIntegrationInteractionType.HANDLE_SEARCH_ISSUES,
            organization_id=installation.organization_id,
            integration_id=installation.org_integration.integration_id,
        ).capture() as lifecycle:
            assert repo

            full_query: str | None = query

            try:
                iids = [int(query)]
                full_query = None
            except ValueError:
                iids = None

            try:
                response = installation.search_issues(query=full_query, project_id=repo, iids=iids)
            except PROVIDER_ERRORS as error:
                assert isinstance(installation, self.installation_class)
                return self.handle_provider_error(installation, error, lifecycle)

            assert isinstance(response, list)
            return Response(
                [
                    {
                        "label": "(#{}) {}".format(i["iid"], i["title"]),
                        "value": "{}#{}".format(i["project_id"], i["iid"]),
                    }
                    for i in response
                ]
            )
