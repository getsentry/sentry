from abc import ABC, abstractmethod
from typing import Any, Generic, TypeVar

from django.db.models import Q
from rest_framework import serializers
from rest_framework.exceptions import NotFound
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import control_silo_endpoint
from sentry.auth.exceptions import IdentityNotValid
from sentry.integrations.api.bases.integration import IntegrationEndpoint
from sentry.integrations.models.integration import Integration
from sentry.integrations.source_code_management.issues import SourceCodeIssueIntegration
from sentry.integrations.source_code_management.metrics import (
    SCMIntegrationInteractionEvent,
    SCMIntegrationInteractionType,
)
from sentry.integrations.types import IntegrationProviderSlug
from sentry.integrations.utils.halt_reason import halt_if_integration_error
from sentry.integrations.utils.metrics import EventLifecycle
from sentry.organizations.services.organization import RpcOrganization
from sentry.shared_integrations.constants import ERR_HTML_RESPONSE, ERR_UNAUTHORIZED
from sentry.shared_integrations.exceptions import ApiError, IntegrationError

T = TypeVar("T", bound=SourceCodeIssueIntegration)

PREFETCH_PAGE_LIMIT = 1

# The response parser raises ValueError when the provider answers with a web page.
PROVIDER_ERRORS = (ApiError, IntegrationError, IdentityNotValid, ValueError)


class SourceCodeSearchSerializer(serializers.Serializer[dict[str, str]]):
    field = serializers.CharField(required=True)
    query = serializers.CharField(required=True, allow_blank=True)


@control_silo_endpoint
class SourceCodeSearchEndpoint(IntegrationEndpoint, Generic[T], ABC):
    owner = ApiOwner.CODING_WORKFLOWS
    publish_status = {
        "GET": ApiPublishStatus.PRIVATE,
    }

    @property
    def issue_field(self) -> str:
        return "externalIssue"

    # not used in VSTS
    @property
    def repository_field(self) -> str | None:
        return None

    @property
    @abstractmethod
    def integration_provider(self) -> str | None:
        raise NotImplementedError

    @property
    @abstractmethod
    def installation_class(self) -> type[T] | tuple[type[T], ...]:
        raise NotImplementedError

    @abstractmethod
    def handle_search_issues(self, installation: T, query: str, repo: str | None) -> Response:
        raise NotImplementedError

    def record_event(
        self,
        event: SCMIntegrationInteractionType,
        organization_id: int,
        integration_id: int,
    ) -> SCMIntegrationInteractionEvent:
        # XXX (mifu67): self.integration_provider is None for the GithubSharedSearchEndpoint,
        # which is used by both GitHub and GitHub Enterprise.
        provider_name = (
            IntegrationProviderSlug.GITHUB.value
            if self.integration_provider is None
            else self.integration_provider
        )
        return SCMIntegrationInteractionEvent(
            interaction_type=event,
            provider_key=provider_name,
            organization_id=organization_id,
            integration_id=integration_id,
        )

    # not used in VSTS
    def handle_search_repositories(
        self, integration: Integration, installation: T, query: str
    ) -> Response:
        with self.record_event(
            SCMIntegrationInteractionType.HANDLE_SEARCH_REPOSITORIES,
            organization_id=installation.organization_id,
            integration_id=integration.id,
        ).capture() as lifecycle:
            try:
                # Issue forms send an empty query to load options before the user types.
                repositories = installation.get_repositories(
                    query or None, page_number_limit=None if query else PREFETCH_PAGE_LIMIT
                )
            except PROVIDER_ERRORS as error:
                return self.handle_search_repositories_error(installation, error, lifecycle)
            return Response(
                [
                    {"label": repository["name"], "value": repository["identifier"]}
                    for repository in repositories
                ]
            )

    def handle_search_repositories_error(
        self,
        installation: T,
        error: Exception,
        lifecycle: EventLifecycle,
    ) -> Response:
        return self.handle_provider_error(installation, error, lifecycle)

    def handle_provider_error(
        self,
        installation: T,
        error: Exception,
        lifecycle: EventLifecycle,
    ) -> Response:
        halted = halt_if_integration_error(lifecycle, installation, error, not_found_halts=False)
        if not halted:
            lifecycle.record_failure(error)
        # Only an IntegrationError holds a message for users. The text of the other errors can be
        # the provider's raw response.
        if isinstance(error, IntegrationError):
            detail = str(error)
        elif isinstance(error, IdentityNotValid):
            detail = ERR_UNAUTHORIZED
        elif isinstance(error, ValueError) and halted:
            detail = ERR_HTML_RESPONSE.format(provider=installation.model.get_provider().name)
        else:
            detail = installation.message_from_error(error)
        return Response({"detail": detail}, status=400)

    def handle_search_field(
        self, installation: T, field: str, query: str, repo: str | None
    ) -> Response | None:
        return None

    def get(
        self, request: Request, organization: RpcOrganization, integration_id: int, **kwds: Any
    ) -> Response:
        integration_query = Q(
            organizationintegration__organization_id=organization.id, id=integration_id
        )

        if self.integration_provider:
            integration_query &= Q(provider=self.integration_provider)
        try:
            integration: Integration = Integration.objects.get(integration_query)
        except Integration.DoesNotExist:
            return Response(status=404)

        serializer = SourceCodeSearchSerializer(data=request.query_params)
        if not serializer.is_valid():
            return self.respond(serializer.errors, status=400)

        field = serializer.validated_data["field"]
        query = serializer.validated_data["query"]

        installation = integration.get_installation(organization.id)
        if not isinstance(installation, self.installation_class):
            raise NotFound(f"Integration by that id is not of type {self.integration_provider}.")

        if field == self.issue_field:
            repo = None

            if self.repository_field:  # only fetch repository
                repo = request.GET.get(self.repository_field)
                if repo is None:
                    return Response(
                        {"detail": f"{self.repository_field} is a required parameter"},
                        status=400,
                    )
                # The form sends an empty value until the user picks a repository.
                if not repo:
                    return Response([])

            return self.handle_search_issues(installation, query, repo)

        if self.repository_field and field == self.repository_field:
            return self.handle_search_repositories(integration, installation, query)

        repo = request.GET.get(self.repository_field) if self.repository_field else None
        response = self.handle_search_field(installation, field, query, repo)
        if response is not None:
            return response

        return Response({"detail": "Invalid field"}, status=400)
