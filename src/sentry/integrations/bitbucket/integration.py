from __future__ import annotations

import re
from collections.abc import Mapping, MutableMapping
from typing import Any, cast

from django.http.request import HttpRequest
from django.urls import reverse
from django.utils.translation import gettext_lazy as _
from rest_framework.fields import CharField
from rest_framework.serializers import Serializer
from scm import actions as scm_actions
from scm.errors import ResourceNotFound, SCMCodedError
from scm.types import (
    GetRepositoryByNameProtocol,
    GetRepositoryProtocol,
    GitRepository,
    ListAllRepositoriesProtocol,
    ListRepositoryWebhooksProtocol,
    SearchRepositoriesProtocol,
)

from sentry.constants import ObjectStatus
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
from sentry.integrations.source_code_management.constants import SYNC_DEADLINE_SECONDS
from sentry.integrations.source_code_management.repository import (
    RepositoryInfo,
    RepositoryIntegration,
)
from sentry.integrations.source_code_management.sync_repos import queue_sync_after_install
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
from sentry.scm.factory import new_installation
from sentry.shared_integrations.exceptions import ApiPaginationTruncated, IntegrationError
from sentry.utils.http import absolute_uri

from .client import BitbucketApiClient, BitbucketConnectAuth
from .forge.migration import (
    MOVED_FROM_INTEGRATION_KEY,
    MoveOutcome,
    find_connect_org_integration_for_organization,
    is_linked_through_forge,
    move_org_integration_to_forge,
)
from .forge.pipeline import (
    FORGE_LINK_STATE_KEY,
    BitbucketForgeConfirmInstallStep,
    BitbucketInitialDataSerializer,
    is_link_for_pipeline_organization,
)
from .repository import BitbucketRepositoryProvider, bitbucket_scm
from .tasks import finish_move_to_forge_task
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

# Leave time for requests still running and for the sync's work after the listing.
REPOSITORY_LIST_TIME_LIMIT_SECONDS = SYNC_DEADLINE_SECONDS - 2 * 60
SYNC_REPOSITORY_PAGE_LIMIT = 1000
# Repo pickers wait on the listing in a web request.
PICKER_LIST_TIME_LIMIT_SECONDS = 20

MAX_SEARCH_RESULTS = 100

_REPO_SLUG = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*")


class BitbucketIntegration(RepositoryIntegration[BitbucketApiClient]):
    codeowners_locations = [".bitbucket/CODEOWNERS"]

    @property
    def integration_name(self) -> str:
        return IntegrationProviderSlug.BITBUCKET.value

    @property
    def is_forge(self) -> bool:
        return self.model.metadata.get("forge") is not None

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

    def update_organization_config(
        self, data: MutableMapping[str, Any]
    ) -> Mapping[str, Any] | None:
        # The Forge move sets this in the same config; it isn't a setting.
        return super().update_organization_config(
            {key: value for key, value in data.items() if key != MOVED_FROM_INTEGRATION_KEY}
        )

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
        if query:
            return self._search_repositories(query)
        return self._list_repositories(page_number_limit, raise_on_page_limit)

    def _search_repositories(self, query: str) -> list[RepositoryInfo]:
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

    def _list_repositories(
        self, page_number_limit: int | None, raise_on_page_limit: bool
    ) -> list[RepositoryInfo]:
        # Only the sync asks to know about truncation, and it can wait much longer.
        if raise_on_page_limit:
            max_pages = SYNC_REPOSITORY_PAGE_LIMIT
            time_limit = REPOSITORY_LIST_TIME_LIMIT_SECONDS
        else:
            max_pages = BitbucketApiClient.page_number_limit
            time_limit = PICKER_LIST_TIME_LIMIT_SECONDS
        if page_number_limit is not None:
            max_pages = max(1, min(page_number_limit, max_pages))
        try:
            scm = new_installation(self.organization_id, self.model.id, referrer="repository-list")
            assert isinstance(scm, ListAllRepositoriesProtocol)
            listing = scm_actions.list_all_repositories(scm, max_pages, time_limit)["data"]
        except SCMCodedError as e:
            raise to_api_error(e) from e

        repos = [_repository_info(repo) for repo in listing["repositories"]]
        if raise_on_page_limit and listing["truncated"]:
            raise ApiPaginationTruncated(repos)
        return repos

    def has_repo_access(self, repo: RpcRepository) -> bool:
        try:
            scm = bitbucket_scm(repo, self.model.id, referrer="repository-access")
            if self.is_forge:
                # The Forge token can't read webhooks.
                assert isinstance(scm, GetRepositoryProtocol)
                scm_actions.get_repository(scm)
            else:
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
        if pipeline.organization is not None and is_linked_through_forge(
            integration.metadata.get("uuid"), pipeline.organization.id
        ):
            return PipelineStepResult.error(
                "This Bitbucket workspace is already connected to this organization through "
                "the Sentry app for Bitbucket. Manage it from the app's settings page in "
                "Bitbucket."
            )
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

        queue_sync_after_install(
            organization_id=organization.id,
            integration_id=integration.id,
            migrating_repos=bool(repos),
        )

    def _move_connect_link_to_forge(self, external_id: str) -> None:
        """Before a link from the Forge app adds the organization, points the
        organization's link to the same workspace's Connect integration at the Forge
        integration instead, so it keeps its settings. The pipeline then finds the
        organization already linked."""
        pipeline = getattr(self, "pipeline", None)
        if pipeline is None or pipeline.organization is None:
            return
        forge_integration = Integration.objects.get_or_none(
            provider=self.key, external_id=external_id, status=ObjectStatus.ACTIVE
        )
        if forge_integration is None:
            return
        org_integration = find_connect_org_integration_for_organization(
            forge_integration, pipeline.organization.id
        )
        if org_integration is None:
            return
        # The organization confirms this move from a link a workspace admin got in the
        # Forge app, so the Connect credentials don't need to reach the workspace.
        outcome = move_org_integration_to_forge(
            org_integration.id, forge_integration.id, verify_connect=False
        )
        if outcome == MoveOutcome.PAUSED:
            # Linking now would give the organization a second, empty connection
            # instead of moving its existing one.
            raise IntegrationError(
                "This organization is already connected to the Bitbucket workspace through "
                "the Bitbucket Connect app, and moving it to the Sentry app for Bitbucket "
                "isn't available yet."
            )
        if outcome == MoveOutcome.CONFLICT:
            # Linking now would leave the organization with both connections.
            raise IntegrationError(
                "This organization's existing connection to the Bitbucket workspace couldn't "
                "be moved to the Sentry app for Bitbucket. Try again in a few minutes."
            )
        if outcome == MoveOutcome.MOVED:
            finish_move_to_forge_task.delay(org_integration_id=org_integration.id)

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
            # A Forge link only finishes in the organization it was made for.
            if state.get(FORGE_LINK_STATE_KEY):
                pipeline = getattr(self, "pipeline", None)
                if pipeline is None or not is_link_for_pipeline_organization(pipeline):
                    raise IntegrationError("This link is for a different Sentry organization.")
                self._move_connect_link_to_forge(state["external_id"])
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
