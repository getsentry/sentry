from __future__ import annotations

import re
from collections.abc import Mapping
from itertools import chain
from typing import Any, TypedDict, cast

from django.http.request import HttpRequest
from django.urls import reverse
from django.utils.datastructures import OrderedSet
from django.utils.translation import gettext_lazy as _
from rest_framework.fields import CharField
from rest_framework.serializers import Serializer
from scm import actions as scm_actions
from scm.errors import ResourceNotFound, SCMCodedError
from scm.helpers import iter_all_pages
from scm.types import (
    GetRepositoryByNameProtocol,
    GitRepository,
    ListRepositoriesProtocol,
    ListRepositoryWebhooksProtocol,
    SearchRepositoriesProtocol,
)

from sentry.integrations.atlassian_forge.client import ForgeTokenAuth
from sentry.integrations.base import (
    FeatureDescription,
    IntegrationData,
    IntegrationFeatures,
    IntegrationMetadata,
    IntegrationProvider,
)
from sentry.integrations.models.integration import Integration
from sentry.integrations.pipeline import IntegrationPipeline
from sentry.integrations.services.repository import RpcRepository, repository_service
from sentry.integrations.source_code_management.repository import (
    RepositoryInfo,
    RepositoryIntegration,
)
from sentry.integrations.source_code_management.url import url_is_under
from sentry.integrations.tasks.migrate_repo import migrate_repo
from sentry.integrations.types import IntegrationProviderSlug
from sentry.integrations.utils.atlassian_connect import (
    AtlassianConnectValidationError,
    get_integration_from_jwt,
)
from sentry.models.apitoken import generate_token
from sentry.models.repository import Repository
from sentry.organizations.services.organization.model import RpcOrganization
from sentry.pipeline.types import PipelineStepResult
from sentry.pipeline.views.base import ApiPipelineSteps
from sentry.scm.errors import to_api_error
from sentry.scm.factory import new_installation, uses_scm_platform
from sentry.shared_integrations.exceptions import ApiError, ApiPaginationTruncated
from sentry.utils.http import absolute_uri

from .client import BitbucketApiClient, BitbucketConnectAuth
from .forge.pipeline import (
    FORGE_LINK_STATE_KEY,
    BitbucketForgeConfirmInstallStep,
    BitbucketInitialDataSerializer,
)
from .issues import BitbucketIssuesSpec
from .repository import BitbucketRepositoryProvider, bitbucket_scm
from .utils import parse_bitbucket_src_url

DESCRIPTION = """
Connect your Sentry organization to Bitbucket, enabling the following features:
"""

FEATURES = [
    FeatureDescription(
        """
        Track commits and releases (learn more
        [here](https://docs.sentry.io/learn/releases/))
        """,
        IntegrationFeatures.COMMITS,
    ),
    FeatureDescription(
        """
        Resolve Sentry issues via Bitbucket commits by
        including `Fixes PROJ-ID` in the message
        """,
        IntegrationFeatures.COMMITS,
    ),
    FeatureDescription(
        """
        Create Bitbucket issues from Sentry
        """,
        IntegrationFeatures.ISSUE_BASIC,
    ),
    FeatureDescription(
        """
        Link Sentry issues to existing Bitbucket issues
        """,
        IntegrationFeatures.ISSUE_BASIC,
    ),
    FeatureDescription(
        """
        Link your Sentry stack traces back to your Bitbucket source code with stack
        trace linking.
        """,
        IntegrationFeatures.STACKTRACE_LINK,
    ),
    FeatureDescription(
        """
        Import your Bitbucket [CODEOWNERS file](https://support.atlassian.com/bitbucket-cloud/docs/set-up-and-use-code-owners/) and use it alongside your ownership rules to assign Sentry issues.
        """,
        IntegrationFeatures.CODEOWNERS,
    ),
]

metadata = IntegrationMetadata(
    description=DESCRIPTION.strip(),
    features=FEATURES,
    author="The Sentry Team",
    noun=_("Installation"),
    issue_url="https://github.com/getsentry/sentry/issues/new?assignees=&labels=Component:%20Integrations&template=bug.yml&title=Bitbucket%20Integration%20Problem",
    source_url="https://github.com/getsentry/sentry/tree/master/src/sentry/integrations/bitbucket",
    aspects={},
)
# see https://developer.atlassian.com/bitbucket/api/2/reference/meta/authentication#scopes-bbc
scopes = ("issue:write", "pullrequest", "webhook", "repository")

MAX_SEARCH_RESULTS = 100

_REPO_SLUG = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*")


class BitbucketRepoPayload(TypedDict, total=False):
    full_name: str
    uuid: str


class BitbucketSearchResponse(TypedDict, total=False):
    values: list[BitbucketRepoPayload]


class BitbucketIntegration(RepositoryIntegration[BitbucketApiClient], BitbucketIssuesSpec):
    codeowners_locations = [".bitbucket/CODEOWNERS"]

    @property
    def integration_name(self) -> str:
        return IntegrationProviderSlug.BITBUCKET.value

    def get_client(self) -> BitbucketApiClient:
        forge = self.model.metadata.get("forge")
        if forge is not None:
            # A Forge installation. Forge refreshes the token hourly; Bitbucket rejects an
            # expired one. The base URL was checked to be Bitbucket's API when stored.
            return BitbucketApiClient(
                ForgeTokenAuth(forge["system_token"]),
                base_url=forge["api_base_url"],
                integration_id=self.model.id,
            )
        return BitbucketApiClient(
            BitbucketConnectAuth.for_integration(self.model), integration_id=self.model.id
        )

    # IntegrationInstallation methods

    def error_message_from_json(self, data: Mapping[str, object]) -> object:
        error = cast(Mapping[str, object], data.get("error", {}))
        return error.get("message", "unknown error")

    # RepositoryIntegration methods

    def get_repo_external_id(self, repo: Mapping[str, Any]) -> str:
        return str(repo["uuid"])

    def get_repositories(
        self,
        query: str | None = None,
        page_number_limit: int | None = None,
        accessible_only: bool = False,
        use_cache: bool = False,
        raise_on_page_limit: bool = False,
        parallel: bool = False,
    ) -> list[RepositoryInfo]:
        if uses_scm_platform(self.organization, self.model.provider):
            if query:
                return self._search_repositories_with_scm(query)
            return self._list_repositories_with_scm(page_number_limit, raise_on_page_limit)

        username = self.model.metadata.get("uuid", self.username)
        if not query:

            def to_repo_info(repos: list[dict[str, Any]]) -> list[RepositoryInfo]:
                return [
                    {
                        "identifier": repo["full_name"],
                        "name": repo["full_name"],
                        "external_id": self.get_repo_external_id(repo),
                    }
                    for repo in repos
                ]

            try:
                all_repos = self.get_client().get_repos(
                    username,
                    page_number_limit=page_number_limit,
                    raise_on_page_limit=raise_on_page_limit,
                )
            except ApiPaginationTruncated as e:
                raise ApiPaginationTruncated(to_repo_info(e.partial_data)) from e
            return to_repo_info(all_repos)

        client = self.get_client()
        exact_query = f'name="{query}"'
        fuzzy_query = f'name~"{query}"'
        exact_search_resp = client.search_repositories(username, exact_query)
        fuzzy_search_resp = client.search_repositories(username, fuzzy_query)

        seen: OrderedSet[str] = OrderedSet()
        repos: list[RepositoryInfo] = []
        for repo in chain(
            exact_search_resp.get("values", []),
            fuzzy_search_resp.get("values", []),
        ):
            if repo["full_name"] not in seen:
                seen.add(repo["full_name"])
                repos.append(
                    {
                        "identifier": repo["full_name"],
                        "name": repo["full_name"],
                        "external_id": self.get_repo_external_id(repo),
                    }
                )

        return repos

    def _search_repositories_with_scm(self, query: str) -> list[RepositoryInfo]:
        """The workspace's repositories whose names contain the query, with an exact match first."""
        try:
            scm = new_installation(
                self.organization_id, self.model.id, referrer="repository-search"
            )
            assert isinstance(scm, SearchRepositoriesProtocol)
            assert isinstance(scm, GetRepositoryByNameProtocol)
            exact = self._get_repository_by_slug(scm, query)
            # Bitbucket's default page holds only 10 repositories.
            result = scm_actions.search_repositories(scm, query, {"per_page": MAX_SEARCH_RESULTS})
        except SCMCodedError as e:
            raise to_api_error(e) from e
        repos = result["data"]
        if exact is not None:
            repos = [exact, *(r for r in repos if r["external_id"] != exact["external_id"])]
        return [_repository_info(repo) for repo in repos]

    def _get_repository_by_slug(
        self, scm: GetRepositoryByNameProtocol, query: str
    ) -> GitRepository | None:
        """The repository whose slug is the query, which the search's page can leave out."""
        if not _REPO_SLUG.fullmatch(query):
            return None
        workspace = self.model.metadata.get("uuid", self.username)
        try:
            return scm_actions.get_repository_by_name(scm, f"{workspace}/{query}")["data"]
        except ResourceNotFound:
            return None

    def _list_repositories_with_scm(
        self, page_number_limit: int | None, raise_on_page_limit: bool
    ) -> list[RepositoryInfo]:
        """The workspace's repositories, up to the same page limit as the Bitbucket client."""
        max_pages = BitbucketApiClient.page_number_limit
        if page_number_limit is not None:
            max_pages = max(1, min(page_number_limit, max_pages))

        repos: list[RepositoryInfo] = []
        try:
            scm = new_installation(self.organization_id, self.model.id, referrer="repository-list")
            assert isinstance(scm, ListRepositoriesProtocol)
            pages = iter_all_pages(
                lambda pagination: scm_actions.list_repositories(scm, pagination),
                per_page=BitbucketApiClient.page_size,
            )
            for page_number, page in enumerate(pages, start=1):
                repos.extend(_repository_info(repo) for repo in page["data"])
                if page_number == max_pages:
                    if raise_on_page_limit and page["meta"]["next_cursor"]:
                        raise ApiPaginationTruncated(repos)
                    break
        except SCMCodedError as e:
            raise to_api_error(e) from e
        return repos

    def has_repo_access(self, repo: RpcRepository) -> bool:
        if uses_scm_platform(self.organization, self.model.provider):
            return self._has_repo_access_with_scm(repo)

        client = self.get_client()
        try:
            if self.model.metadata.get("forge") is not None:
                # The Forge token can't read webhooks.
                client.get_repo(repo.config["name"])
            else:
                client.get_hooks(repo.config["name"])
        except ApiError:
            return False
        return True

    def _has_repo_access_with_scm(self, repo: RpcRepository) -> bool:
        try:
            scm = bitbucket_scm(repo, self.model.id, referrer="repository-access")
            assert isinstance(scm, ListRepositoryWebhooksProtocol)
            scm_actions.list_repository_webhooks(scm)
        except SCMCodedError:
            return False
        return True

    def source_url_matches(self, url: str) -> bool:
        # domain_name is "bitbucket.org/<workspace>" for teams but a bare username for
        # personal accounts, so it can't narrow this down to one workspace.
        return url_is_under(url, "https://bitbucket.org")

    def format_source_url(self, repo: Repository, filepath: str, branch: str | None) -> str:
        return f"https://bitbucket.org/{repo.name}/src/{branch}/{filepath}"

    def extract_branch_from_source_url(self, repo: Repository, url: str) -> str:
        if not repo.url:
            return ""
        branch, _ = parse_bitbucket_src_url(repo.url, url)
        return branch

    def extract_source_path_from_source_url(self, repo: Repository, url: str) -> str:
        if not repo.url:
            return ""
        _, source_path = parse_bitbucket_src_url(repo.url, url)
        return source_path

    def _get_debug_metadata_keys(self) -> list[str]:
        return ["domain_name", "scopes", "uuid", "type"]

    # Bitbucket only methods

    @property
    def username(self) -> str:
        return self.model.name


def _repository_info(repo: GitRepository) -> RepositoryInfo:
    return {
        "identifier": repo["full_name"],
        "name": repo["full_name"],
        "external_id": repo["external_id"],
    }


class BitbucketVerifySerializer(Serializer):
    jwt = CharField(required=True)


class BitbucketAuthorizeApiStep:
    step_name = "authorize"

    def get_step_data(self, pipeline: IntegrationPipeline, request: HttpRequest) -> dict[str, Any]:
        descriptor_uri = absolute_uri("/extensions/bitbucket/descriptor/")
        authorize_url = (
            f"https://bitbucket.org/site/addons/authorize?descriptor_uri={descriptor_uri}"
        )
        return {"authorizeUrl": authorize_url}

    def get_serializer_cls(self) -> type:
        return BitbucketVerifySerializer

    def handle_post(
        self,
        validated_data: dict[str, Any],
        pipeline: IntegrationPipeline,
        request: HttpRequest,
    ) -> PipelineStepResult:
        callback_path = reverse(
            "sentry-extension-setup",
            kwargs={"provider_id": IntegrationProviderSlug.BITBUCKET.value},
        )
        try:
            integration = get_integration_from_jwt(
                token=validated_data["jwt"],
                path=callback_path,
                provider=IntegrationProviderSlug.BITBUCKET.value,
                query_params=None,
            )
        except AtlassianConnectValidationError:
            return PipelineStepResult.error("Unable to verify installation.")
        pipeline.bind_state("external_id", integration.external_id)
        return PipelineStepResult.advance()


class BitbucketIntegrationProvider(IntegrationProvider):
    key = IntegrationProviderSlug.BITBUCKET.value
    name = "Bitbucket"
    metadata = metadata
    scopes = scopes
    integration_cls = BitbucketIntegration
    features = frozenset(
        [
            IntegrationFeatures.ISSUE_BASIC,
            IntegrationFeatures.COMMITS,
            IntegrationFeatures.STACKTRACE_LINK,
            IntegrationFeatures.CODEOWNERS,
        ]
    )

    def get_pipeline_api_steps(self) -> ApiPipelineSteps[IntegrationPipeline]:
        # A link from the Forge app names an integration that already exists, so there's
        # nothing to authorize; the user only confirms it.
        pipeline = getattr(self, "pipeline", None)
        if pipeline is not None and pipeline.fetch_state(FORGE_LINK_STATE_KEY):
            return [BitbucketForgeConfirmInstallStep()]
        return [BitbucketAuthorizeApiStep()]

    def get_initial_data_serializer_cls(self) -> type[BitbucketInitialDataSerializer]:
        return BitbucketInitialDataSerializer

    def post_install(
        self,
        integration: Integration,
        organization: RpcOrganization,
        *,
        extra: dict[str, Any],
    ) -> None:
        repos = repository_service.get_repositories(
            organization_id=organization.id,
            providers=[IntegrationProviderSlug.BITBUCKET.value, "integrations:bitbucket"],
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

    def build_integration(self, state: Mapping[str, Any]) -> IntegrationData:
        if state.get("publicKey"):
            principal_data = state["principal"]
            username = principal_data.get("username") or principal_data.get("display_name")
            account_type = principal_data["type"]
            domain = f"bitbucket.org/{username}" if account_type == "team" else username
            secret = generate_token()

            return {
                "provider": self.key,
                "external_id": state["clientKey"],
                "name": username,
                "metadata": {
                    "public_key": state["publicKey"],
                    "shared_secret": state["sharedSecret"],
                    "webhook_secret": secret,
                    "domain_name": domain,
                    "icon": principal_data["links"]["avatar"]["href"],
                    "scopes": self.scopes,
                    "uuid": principal_data["uuid"],
                    "type": account_type,  # team or user account
                },
            }
        else:
            return {
                "provider": self.key,
                "external_id": state["external_id"],
                "expect_exists": True,
            }

    def setup(self) -> None:
        from sentry.plugins.base import bindings

        bindings.add(
            "integration-repository.provider",
            BitbucketRepositoryProvider,
            id=f"integrations:{self.key}",
        )
