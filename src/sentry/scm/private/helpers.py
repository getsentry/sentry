import functools
from collections.abc import Callable
from typing import NamedTuple, cast

import sentry_sdk
from django.db.models import Q
from scm import Secret
from scm.errors import ResourceServiceUnavailable, SCMCodedError, UnhandledException
from scm.git.types import GitOperation
from scm.providers.bitbucket.provider import BitbucketInstallationProvider, BitbucketProvider
from scm.providers.cursor_origin.provider import CursorOriginProvider
from scm.providers.github.provider import GitHubProvider
from scm.providers.gitlab.provider import GitLabProvider
from scm.types import (
    PROVIDER_SET,
    Installation,
    InstallationProvider,
    Provider,
    Repository,
    RepositoryId,
)

from sentry.constants import ObjectStatus
from sentry.hybridcloud.rpc.service import RpcRemoteException, RpcResponseException
from sentry.integrations.errors import OrganizationIntegrationNotFound
from sentry.integrations.services.integration.model import RpcIntegration
from sentry.integrations.services.integration.service import integration_service
from sentry.models.organization import Organization
from sentry.models.repository import Repository as RepositoryModel
from sentry.shared_integrations.client.proxy import IntegrationProxyClient
from sentry.shared_integrations.exceptions import IntegrationError
from sentry.utils import metrics

type IntegrationGetter = Callable[[int, int], RpcIntegration | None]


class Fetchers(NamedTuple):
    fetch_repository: Callable[[int, RepositoryId], Repository | None]
    fetch_provider: Callable[[int, Repository], Provider | None]


def make_fetchers(*, disable_proxy_retries: bool = False) -> Fetchers:
    """Return the repository and provider lookups to build one SourceCodeManager with.

    Both lookups can need the repository's integration, and fetching it is an RPC to the control silo,
    so they share a single fetch. The integration stays cached for as long as the lookups live: make new
    ones for every SourceCodeManager, never share them across requests.
    """
    get_integration = functools.cache(_get_integration)
    return Fetchers(
        fetch_repository=functools.partial(fetch_repository, get_integration=get_integration),
        fetch_provider=functools.partial(
            fetch_service_provider,
            get_integration=get_integration,
            disable_proxy_retries=disable_proxy_retries,
        ),
    )


class InstallationFetchers(NamedTuple):
    fetch_installation: Callable[[int, int], Installation | None]
    fetch_installation_provider: Callable[[int, Installation], InstallationProvider | None]


def make_installation_fetchers() -> InstallationFetchers:
    """Return the installation and provider lookups to build one installation client with.

    Like make_fetchers, they share one integration fetch, so make new ones for every client.
    """
    get_integration = functools.cache(_get_integration)
    return InstallationFetchers(
        fetch_installation=functools.partial(fetch_installation, get_integration=get_integration),
        fetch_installation_provider=functools.partial(
            fetch_installation_provider, get_integration=get_integration
        ),
    )


def _get_integration(organization_id: int, integration_id: int) -> RpcIntegration | None:
    return integration_service.get_integration(
        integration_id=integration_id,
        organization_id=organization_id,
    )


def fetch_installation(
    organization_id: int,
    integration_id: int,
    *,
    get_integration: IntegrationGetter = _get_integration,
) -> Installation | None:
    integration = get_integration(organization_id, integration_id)
    if integration is None or integration.provider not in PROVIDER_SET:
        return None
    return Installation(
        id=integration.id,
        is_active=integration.status == ObjectStatus.ACTIVE,
        provider_name=integration.provider,
    )


def fetch_installation_provider(
    organization_id: int,
    installation: Installation,
    *,
    get_integration: IntegrationGetter = _get_integration,
) -> InstallationProvider | None:
    integration = get_integration(organization_id, installation["id"])
    if not integration:
        return None

    try:
        client = integration.get_installation(organization_id=organization_id).get_client()
    except (IntegrationError, OrganizationIntegrationNotFound):
        return None

    if integration.provider == "bitbucket":
        # Installs without a uuid go by their name, as in BitbucketIntegration.get_repositories.
        workspace = integration.metadata.get("uuid", integration.name)
        return BitbucketInstallationProvider(client, organization_id, workspace)
    return None


def fetch_service_provider(
    organization_id: int,
    repository: Repository,
    *,
    get_integration: IntegrationGetter = _get_integration,
    disable_proxy_retries: bool = False,
) -> Provider | None:
    integration = get_integration(organization_id, repository["integration_id"])
    if not integration:
        return None

    try:
        client = integration.get_installation(organization_id=organization_id).get_client()
    except (IntegrationError, OrganizationIntegrationNotFound):
        return None

    if isinstance(client, IntegrationProxyClient):
        client.disable_proxy_retries = disable_proxy_retries

    if integration.provider in ("github", "github_enterprise"):
        return GitHubProvider(client, organization_id, repository)
    elif integration.provider == "gitlab":
        return GitLabProvider(client, organization_id, repository)
    elif integration.provider == "bitbucket":
        return BitbucketProvider(client, organization_id, repository)
    elif integration.provider == "cursor_origin":
        return CursorOriginProvider(
            client, organization_id, repository, installation_id=integration.external_id
        )
    else:
        return None


def fetch_access_token(repository: Repository, operation: GitOperation) -> Secret | None:
    """Return a token that can run git against the repository, minted or refreshed in control.

    The token is the integration's: an installation token for GitHub and Cursor Origin, or the OAuth
    token of the user who installed GitLab. It isn't scoped to the repository or the operation, so a
    fetch gets the same token as a push. It's wrapped in a Secret right away, so the frames an
    error report carries show it as [Filtered].

    Raises ResourceServiceUnavailable if control can't be reached, which GitServer answers with a
    503 that Seer retries. None, which GitServer answers with a 502, means control answered but
    has no token for the repository.
    """
    try:
        access_token = integration_service.get_access_token(
            integration_id=repository["integration_id"],
            organization_id=repository["organization_id"],
        )
    except (RpcRemoteException, RpcResponseException):
        # Control couldn't be reached, or answered with something other than an RPC response,
        # such as a load balancer's error page. Both usually pass, so the request is worth
        # retrying. Answered as an uncaught exception, it would be a 500 that git shows only as
        # "HTTP 500".
        sentry_sdk.capture_exception()
        raise ResourceServiceUnavailable(
            detail="Sentry could not reach its control silo for a provider token. The request can be retried."
        ) from None
    return Secret(access_token.token) if access_token is not None else None


def fetch_repository(
    organization_id: int,
    repository_id: RepositoryId,
    *,
    get_integration: IntegrationGetter = _get_integration,
) -> Repository | None:
    try:
        if isinstance(repository_id, int):
            repo = RepositoryModel.objects.get(organization_id=organization_id, id=repository_id)
        else:
            repo = RepositoryModel.objects.get(
                Q(external_id=repository_id[1]) | Q(name=repository_id[1]),
                organization_id=organization_id,
                provider=f"integrations:{repository_id[0]}",
            )
    except RepositoryModel.DoesNotExist:
        return None

    # Tag the current Sentry scope with the organization so that any exceptions
    # captured later in this request (e.g. ResourceForbidden from the SCM
    # provider) include the affected customer for distribution analysis.
    try:
        org = Organization.objects.get_from_cache(id=organization_id)
        sentry_sdk.set_tag("organization.slug", org.slug)
        sentry_sdk.set_tag("organization.id", organization_id)
    except Exception:
        pass

    # This state should be impossible, however, the invariant is not encoded into the data type.
    # If we encounter a null integration_id the repository is useless. Return "None" and let the
    # SCM fail gracefully. Failing to return "None" here could fetch _any_ integration belonging
    # to the organization.
    if not isinstance(repo.integration_id, int):
        return None

    # This state should be impossible, however, the invariant is not encoded into the data type.
    # If we encounter a null provider the repository is functionally useless and there is a
    # broader bug in the Sentry codebase. Return "None" and let the SCM fail gracefully.
    if not isinstance(repo.provider, str):
        return None

    provider_name = repo.provider.removeprefix("integrations:")
    web_base_url: str | None = None
    installation_id: str | None = None
    if provider_name == "github_enterprise":
        integration = get_integration(organization_id, repo.integration_id)
        if integration:
            domain_name = integration.metadata.get("domain_name")
            if domain_name:
                base_host = domain_name.split("/", 1)[0]
                web_base_url = f"https://{base_host}"
    elif provider_name == "gitlab":
        integration = get_integration(organization_id, repo.integration_id)
        if integration:
            # The same instance URL the GitLab API client and source links are built from, so it
            # keeps the scheme and any path prefix of a self-hosted instance. Installs from older
            # pipelines may have saved it with a trailing slash.
            base_url = integration.metadata.get("base_url")
            if base_url:
                web_base_url = base_url.rstrip("/")
    elif provider_name == "cursor_origin":
        integration = get_integration(organization_id, repo.integration_id)
        if integration:
            installation_id = integration.external_id

    repository: dict[str, object] = {
        "external_id": repo.external_id,
        "id": repo.id,
        "integration_id": repo.integration_id,
        "is_active": repo.status == ObjectStatus.ACTIVE,
        "name": repo.name,
        "organization_id": repo.organization_id,
        "provider_name": provider_name,
        "web_base_url": web_base_url,
        "installation_id": installation_id,
    }
    # A GitLab repository's name is its display name ("Group / Project"), which can't be used to
    # address the project on its host, e.g. in a clone URL. The project's real path is only kept
    # in its config.
    if provider_name == "gitlab":
        repository["path"] = repo.config.get("path")

    return cast(Repository, repository)


def report_error_to_sentry(e: Exception) -> None:
    if not isinstance(e, SCMCodedError) or isinstance(e, UnhandledException):
        sentry_sdk.capture_exception(e)


def record_count_metric(key: str, amount: int, tags: dict[str, str]) -> None:
    metrics.incr(key, amount, tags=tags)


def record_distribution_metric(key: str, amount: int, tags: dict[str, str], unit: str) -> None:
    metrics.distribution(key, amount, tags=tags, unit=unit)


def record_timer_metric(key: str, amount: float, tags: dict[str, str]) -> None:
    metrics.distribution(key, amount, tags=tags)
