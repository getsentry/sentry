from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping
from typing import Any, Generic, NotRequired, TypedDict, TypeVar
from urllib.parse import quote as urlquote
from urllib.parse import unquote, urlparse, urlunparse

import sentry_sdk

from sentry.auth.exceptions import IdentityNotValid
from sentry.integrations.base import IntegrationInstallation
from sentry.integrations.gitlab.constants import GITLAB_CLOUD_BASE_URL
from sentry.integrations.services.repository import RpcRepository
from sentry.integrations.source_code_management.metrics import (
    SCMIntegrationInteractionEvent,
    SCMIntegrationInteractionType,
    get_current_scm_interaction_type,
    normalize_scm_provider_key,
)
from sentry.integrations.types import (
    CUSTOMER_FIXABLE_HALT_REASONS,
    HOST_HALT_REASONS,
    HaltReason,
    IntegrationProviderSlug,
)
from sentry.integrations.utils.halt_reason import halt_if_integration_error
from sentry.integrations.utils.metrics import EventLifecycle
from sentry.models.repository import Repository
from sentry.shared_integrations.exceptions import (
    ApiConnectionResetError,
    ApiError,
    ApiForbiddenError,
    ApiHostError,
    ApiRateLimitedError,
    ApiRetryError,
    ApiTimeoutError,
    ApiUnauthorized,
    IntegrationConfigurationError,
    IntegrationError,
    ProxiedApiAuthorizationError,
    ProxiedApiHostError,
    UnsupportedResponseType,
)
from sentry.silo.util import PROXY_BASE_PATH
from sentry.users.models.identity import Identity
from sentry.utils import metrics

CHECK_FILE_METRIC = "integrations.source_code_management.check_file"


class RepositoryInfo(TypedDict):
    """Common shape returned by get_repositories() across all SCM providers."""

    name: str
    identifier: str
    external_id: str
    default_branch: NotRequired[str | None]  # GitHub, GitHub Enterprise
    url: NotRequired[str]  # GitLab, VSTS
    instance: NotRequired[str]  # GitLab, VSTS
    project: NotRequired[str]  # Bitbucket Server, VSTS
    path: NotRequired[str]  # GitLab (path_with_namespace)
    project_id: NotRequired[int]  # GitLab
    repo: NotRequired[str]  # Bitbucket Server
    repo_name: NotRequired[str]  # VSTS (bare repo name for API calls)


class BaseRepositoryIntegration(ABC):
    def get_repo_external_id(self, repo: Mapping[str, Any]) -> str:
        """
        Extract the external_id from a raw repository API response.

        This is the canonical definition of how each provider maps its
        API response to the external_id stored in Sentry's Repository model.
        Override in provider-specific installation classes as needed.

        Default assumes the API returns an ``id`` field.
        """
        return str(repo["id"])

    @abstractmethod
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
        Get a list of available repositories for an installation

        >>> def get_repositories(self):
        >>>     return self.get_client().get_repositories()

        return [{
            'name': display_name,
            'identifier': external_repo_id,
            'external_id': provider_internal_id,
        }]

        The shape of the `identifier` should match the data
        returned by the integration's
        IntegrationRepositoryProvider.repository_external_slug()

        The `external_id` is derived from `self.get_repo_external_id(repo)`.

        You can use the `query` argument to filter repositories.
        When `accessible_only` is True and a query is provided,
        only repositories the installation has access to are
        returned, filtering locally instead of using the provider's
        search API.

        When ``raise_on_page_limit`` is True and the provider's fetch hits a
        pagination cap with more data still available, ``ApiPaginationTruncated``
        is raised with the partial result attached. Providers without a
        pagination cap may accept and ignore this argument.

        ``parallel`` is a hint that pages after the first may be fetched
        concurrently. Providers that do not implement parallel pagination may
        accept and ignore this argument.

        """
        raise NotImplementedError


ClientT = TypeVar("ClientT", bound="RepositoryClient", default="RepositoryClient")


class RepositoryIntegration(
    IntegrationInstallation, BaseRepositoryIntegration, Generic[ClientT], ABC
):
    @property
    def codeowners_locations(self) -> list[str] | None:
        """
        A list of possible locations for the CODEOWNERS file.
        """
        return None

    @property
    def repo_search(self) -> bool:
        return True

    @property
    @abstractmethod
    def integration_name(self) -> str:
        raise NotImplementedError

    @abstractmethod
    def get_client(self) -> ClientT:
        """Returns the client for the integration. The client must be a subclass of RepositoryClient."""
        raise NotImplementedError

    @abstractmethod
    def source_url_matches(self, url: str) -> bool:
        """Checks if the url matches the integration's source url. Used for stacktrace linking."""
        raise NotImplementedError

    @abstractmethod
    def format_source_url(self, repo: Repository, filepath: str, branch: str | None) -> str:
        """Formats the source code url used for stacktrace linking."""
        raise NotImplementedError

    @abstractmethod
    def extract_branch_from_source_url(self, repo: Repository, url: str) -> str:
        """Extracts the branch from the source code url. Used for stacktrace linking."""
        raise NotImplementedError

    @abstractmethod
    def extract_source_path_from_source_url(self, repo: Repository, url: str) -> str:
        """Extracts the source path from the source code url. Used for stacktrace linking."""
        raise NotImplementedError

    @abstractmethod
    def has_repo_access(self, repo: RpcRepository) -> bool:
        """Used for migrating repositories. Checks if the installation has access to the repository."""
        raise NotImplementedError

    @staticmethod
    def find_repo_info(repositories: list[RepositoryInfo], repo_name: str) -> RepositoryInfo | None:
        """
        Find a repository dict by matching identifier first, then name.
        """
        for repo_info in repositories:
            if repo_info.get("identifier") == repo_name:
                return repo_info
        for repo_info in repositories:
            if repo_info.get("name") == repo_name:
                return repo_info
        return None

    def get_repository_default_branch(self, repo: Repository) -> str | None:
        """
        Resolve a repository's default branch using integration repository metadata.
        """
        repositories = self.get_repositories(query=repo.name)
        repo_info = self.find_repo_info(repositories, repo.name)
        return repo_info.get("default_branch") if repo_info else None

    def is_customer_hosted(self) -> bool:
        """Whether the customer runs the provider's server, such as GitHub Enterprise Server."""
        return False

    def is_customer_fixable(self, reason: HaltReason) -> bool:
        """Whether a halt with this reason is for the integration's owner to fix.

        A host Sentry can't reach is the customer's to fix only when the customer runs it.
        """
        if reason not in CUSTOMER_FIXABLE_HALT_REASONS:
            return False
        return reason not in HOST_HALT_REASONS or self.is_customer_hosted()

    def is_broken_integration_error(self, exc: Exception) -> HaltReason | None:
        """Return a halt reason if this is a terminal integration error, else None.

        Terminal errors indicate a broken or misconfigured integration that
        will not self-heal through retries (e.g. revoked credentials, suspended
        installs, unreachable hosts). Provider subclasses can override to add
        provider-specific terminal states or refine the default behaviour.
        """
        from requests.exceptions import TooManyRedirects

        from sentry.auth.exceptions import IdentityNotValid

        if isinstance(exc, IdentityNotValid):
            return "identity_not_valid"
        if isinstance(exc, Identity.DoesNotExist):
            return "identity_not_found"

        if isinstance(exc, ApiError):
            # Failing to reach our own integration proxy says nothing about the integration.
            # When the proxy can't reach the provider, the error names the provider instead.
            # Retried 503s come from the proxy too: only the cell retries on a status.
            if isinstance(exc, ApiRetryError) or (
                exc.url and urlparse(exc.url).path.startswith(PROXY_BASE_PATH)
            ):
                return None
            if isinstance(exc, ProxiedApiAuthorizationError):
                return "authorization_failed"
            if self.is_rate_limited_error(exc):
                return "rate_limited"
            if isinstance(exc, ApiUnauthorized):
                return "unauthorized"
            if isinstance(exc, ApiHostError):
                return "host_unreachable"
            if isinstance(exc, ApiTimeoutError):
                return "host_timeout"
            if isinstance(exc, ApiConnectionResetError):
                return "connection_reset"
            if isinstance(exc, UnsupportedResponseType):
                return "unsupported_response"
            if isinstance(exc, ApiRateLimitedError):
                return "rate_limited"
            # Self-hosted instances that are down, or behind a proxy or
            # Cloudflare (520-530) that can't reach them. A plain 500 is left
            # to retry. The next scheduled sync tries again.
            if exc.code is not None and 502 <= exc.code < 600:
                return "host_unreachable"
            return None

        # Self-hosted instances behind SSO or a captcha return an HTML login
        # page instead of JSON, and the response parser raises ValueError.
        if isinstance(exc, ValueError) and "not a valid response type" in str(exc).lower():
            return "unsupported_response"

        if isinstance(exc, IntegrationConfigurationError):
            return "configuration_error"
        if isinstance(exc, IntegrationError):
            cause = exc.__context__
            if isinstance(cause, Exception):
                return self.is_broken_integration_error(cause)
            return None

        if isinstance(exc, TooManyRedirects):
            return "too_many_redirects"

        return None

    def _halt_if_broken_integration(self, lifecycle: EventLifecycle, exc: Exception) -> bool:
        """Halt the lifecycle if the error is one the integration's owner has to fix."""
        return halt_if_integration_error(lifecycle, self, exc, not_found_halts=False)

    def record_event(self, event: SCMIntegrationInteractionType) -> SCMIntegrationInteractionEvent:
        return SCMIntegrationInteractionEvent(
            interaction_type=event,
            provider_key=self.integration_name,
            organization_id=self.organization.id,
            integration_id=self.org_integration.integration_id,
        )

    def _check_file(
        self,
        repo: Repository,
        filepath: str,
        branch: str | None = None,
    ) -> str | None:
        """
        Calls the client's `check_file` method to see if the file exists.
        Returns the link to the file if it exists, otherwise return `None`.

        So far only GitHub, GitLab and VSTS have this implemented, all of which give
        use back 404s. If for some reason an integration gives back a different
        status code, this method could be overwritten.

        repo: Repository (object)
        filepath: file from the stacktrace (string)
        branch: commitsha or default_branch (string)
        """
        filepath = filepath.lstrip("/")
        try:
            client = self.get_client()
        except IntegrationConfigurationError:
            # This is likely due to access being revoked by the user, or
            # some other misconfiguration on the integration's side.
            return None
        except (Identity.DoesNotExist, IntegrationError):
            sentry_sdk.capture_exception()
            return None
        try:
            response = client.check_file(repo, filepath, branch)
            if not response:
                return None
        except IdentityNotValid:
            return None
        except (ApiRetryError, ProxiedApiHostError):
            # Ignore unreachable self-hosted GitLab instances.
            if (
                self.integration_name == IntegrationProviderSlug.GITLAB.value
                and client.base_url != GITLAB_CLOUD_BASE_URL
            ):
                return None
            raise
        except ApiUnauthorized:
            return None
        except (ApiForbiddenError, IntegrationConfigurationError):
            # Re-raise since 403 errors need to be propagated to the user.
            raise
        except ApiError as e:
            if e.code in (404, 400):
                return None
            # TODO(ecosystem): Remove this once we have a better way to handle this
            # It involves decomposing this logic.
            if (
                e.json
                and e.json.get("typeKey") == "AadUserStateException"
                and self.integration_name == IntegrationProviderSlug.AZURE_DEVOPS.value
            ):
                return None
            raise

        return self.format_source_url(repo, filepath, branch)

    def check_file(
        self,
        repo: Repository,
        filepath: str,
        branch: str | None = None,
    ) -> str | None:
        parent_interaction_type = get_current_scm_interaction_type() or "unattributed"
        metric_tags = {
            "integration_name": normalize_scm_provider_key(self.integration_name),
            "parent_interaction_type": str(parent_interaction_type),
        }
        try:
            source_url = self._check_file(repo, filepath, branch)
        except ApiRateLimitedError:
            metrics.incr(CHECK_FILE_METRIC, tags={**metric_tags, "result": "rate_limited"})
            raise
        except Exception:
            metrics.incr(CHECK_FILE_METRIC, tags={**metric_tags, "result": "error"})
            raise

        metrics.incr(
            CHECK_FILE_METRIC,
            tags={
                **metric_tags,
                "result": "file_found" if source_url is not None else "unavailable",
            },
        )
        return source_url

    def encode_source_url(self, url: str) -> str:
        """Percent-encode a source URL's path, such as square brackets in a filepath."""
        parsed = urlparse(url)
        encoded_path = urlquote(unquote(parsed.path), safe="/")
        return urlunparse(parsed._replace(path=encoded_path))

    def get_stacktrace_link(
        self, repo: Repository, filepath: str, default: str, version: str | None
    ) -> str | None:
        """
        Handle formatting and returning back the stack trace link if the client
        request was successful.

        Uses the version first, and re-tries with the default branch if we 404
        trying to use the version (commit sha).

        If no file was found return `None`, and re-raise for non-"Not Found"
        errors, like 403 "Account Suspended".
        """
        with self.record_event(
            SCMIntegrationInteractionType.GET_STACKTRACE_LINK
        ).capture() as lifecycle:
            lifecycle.add_extras(
                {
                    "filepath": filepath,
                    "default": default,
                    "version": version or "",
                    "organization_id": repo.organization_id,
                }
            )
            scope = sentry_sdk.get_isolation_scope()
            scope.set_tag("stacktrace_link.tried_version", False)
            scope.set_attribute("stacktrace_link.tried_version", False)

            try:
                if version:
                    scope.set_tag("stacktrace_link.tried_version", True)
                    scope.set_attribute("stacktrace_link.tried_version", True)
                    source_url = self.check_file(
                        repo,
                        filepath,
                        version,
                    )
                    if source_url:
                        scope.set_tag("stacktrace_link.used_version", True)
                        scope.set_attribute("stacktrace_link.used_version", True)
                        return self.encode_source_url(source_url)

                scope.set_tag("stacktrace_link.used_version", False)
                scope.set_attribute("stacktrace_link.used_version", False)
                source_url = self.check_file(
                    repo,
                    filepath,
                    default,
                )
            except (ApiForbiddenError, IntegrationConfigurationError) as e:
                # Similar to the `_check_file` implementation, we need to re-raise
                # for 403 errors as these need to be propagated to the user.
                lifecycle.record_halt(e)
                raise
            except Exception as e:
                self._halt_if_broken_integration(lifecycle, e)
                raise

            return self.encode_source_url(source_url) if source_url else None

    def get_codeowner_file(
        self, repo: Repository, ref: str | None = None
    ) -> Mapping[str, str] | None:
        """
        Find and get the contents of a CODEOWNERS file. Returns the link to the file if it exists, otherwise return `None`.

        args:
         * repo - Repository object
         * ref (optional) - if needed when searching/fetching the file

        returns an Object {} with the following keys:
         * html_url - the web url link to view the codeowner file
         * filepath - full path of the file i.e. CODEOWNERS, .github/CODEOWNERS, docs/CODEOWNERS
         * raw - the decoded raw contents of the codeowner file
        """
        with self.record_event(
            SCMIntegrationInteractionType.GET_CODEOWNER_FILE
        ).capture() as lifecycle:
            lifecycle.add_extras(
                {
                    "ref": ref or "",
                    "organization_id": repo.organization_id,
                }
            )
            if self.codeowners_locations is None:
                raise NotImplementedError("Implement self.codeowners_locations to use this method.")

            for filepath in self.codeowners_locations:
                try:
                    html_url = self.check_file(
                        repo,
                        filepath,
                        ref,
                    )
                except Exception as e:
                    self._halt_if_broken_integration(lifecycle, e)
                    raise
                if html_url:
                    try:
                        contents = self.get_client().get_file(repo, filepath, ref, codeowners=True)
                    except ApiError:
                        continue
                    return {"filepath": filepath, "html_url": html_url, "raw": contents}
            return None


class RepositoryClient(ABC):
    base_url: str

    @abstractmethod
    def check_file(self, repo: Repository, path: str, version: str | None) -> object | None:
        """Check if the file exists. Currently used for stacktrace linking and CODEOWNERS."""
        raise NotImplementedError

    @abstractmethod
    def get_file(
        self, repo: Repository, path: str, ref: str | None, codeowners: bool = False
    ) -> str:
        """Get the file contents. Currently used for CODEOWNERS."""
        raise NotImplementedError
