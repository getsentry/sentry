from __future__ import annotations

import errno
import hashlib
import logging
import re
import socket
import ssl
from collections.abc import Iterator, Mapping
from types import SimpleNamespace
from typing import Any, TypedDict, cast

from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import URLValidator
from django.db import models
from django.http import HttpRequest
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers
from rest_framework.fields import CharField, ChoiceField

from sentry.api.serializers.rest_framework.base import CamelSnakeSerializer
from sentry.exceptions import RestrictedIPAddress
from sentry.integrations.base import (
    FeatureDescription,
    IntegrationData,
    IntegrationFeatures,
    IntegrationMetadata,
    IntegrationProvider,
)
from sentry.integrations.models.integration import Integration
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.integrations.perforce.client import (
    InvalidP4Port,
    PerforceClient,
    PerforceConfigurationError,
    validate_p4port_transport,
)
from sentry.integrations.perforce.p4protocol.protocol import P4Exception
from sentry.integrations.pipeline import IntegrationPipeline
from sentry.integrations.services.repository import RpcRepository
from sentry.integrations.source_code_management.commit_context import CommitContextIntegration
from sentry.integrations.source_code_management.repository import (
    RepositoryInfo,
    RepositoryIntegration,
)
from sentry.integrations.types import HaltReason
from sentry.models.repository import Repository
from sentry.organizations.services.organization.model import RpcOrganization
from sentry.pipeline.types import PipelineStepResult
from sentry.pipeline.views.base import ApiPipelineSteps
from sentry.shared_integrations.exceptions import ApiError, ApiUnauthorized, IntegrationError

logger = logging.getLogger(__name__)


class PerforceMetadata(TypedDict, total=False):
    """Type definition for Perforce integration metadata stored in Integration.metadata."""

    p4port: str
    user: str
    password: str
    auth_type: str
    client: str
    ssl_fingerprint: str
    web_url: str
    charset: str


DESCRIPTION = """
Connect your Sentry organization to your P4 Core server to enable
stacktrace linking, commit tracking, suspect commit detection, and code ownership.
View source code directly from error stack traces and identify suspect commits that
may have introduced issues.
"""

FEATURES = [
    FeatureDescription(
        """
        Link your Sentry stack traces back to your Perforce depot files with support
        for P4 Code Review viewer. Automatically maps error locations to
        source code using configurable code mappings.
        """,
        IntegrationFeatures.STACKTRACE_LINK,
    ),
    FeatureDescription(
        """
        Track commits and changelists from your Perforce depots. Browse and add
        depots to your Sentry projects for comprehensive source code integration.
        Suspect commits are automatically identified by analyzing which changelists
        modified the code where errors occur.
        """,
        IntegrationFeatures.COMMITS,
    ),
]

metadata = IntegrationMetadata(
    description=DESCRIPTION.strip(),
    features=FEATURES,
    author="Sentry",
    noun=_("Installation"),
    issue_url="https://github.com/getsentry/sentry/issues",
    source_url="https://github.com/getsentry/sentry/tree/master/src/sentry/integrations/perforce",
    aspects={
        "alerts": [],
        "configure_integration": {"title": "Configure your Perforce server connection"},
    },
)


class AuthType(models.TextChoices):
    PASSWORD = "password", _("Password")
    TICKET = "ticket", _("P4 Ticket")


class Charset(models.TextChoices):
    """
    Whether the Perforce server is running in Unicode mode (`p4d -xi`).

    A Unicode-enabled server rejects clients that don't declare a charset on
    connect. The value here is passed verbatim to `p4.charset` before
    `p4.connect()`. "none" preserves legacy behavior (non-Unicode server) by
    skipping `p4.charset` entirely.
    """

    NONE = "none", _("Non-Unicode server (default)")
    UTF8 = "utf8", _("Unicode server (UTF-8)")


class PerforceInstallationSerializer(CamelSnakeSerializer[Any]):
    p4port = CharField(required=True)
    user = CharField(required=True)
    auth_type = ChoiceField(choices=AuthType.choices, default=AuthType.PASSWORD)
    password = CharField(required=True, write_only=True)
    client = CharField(required=False, allow_blank=True, default="")
    ssl_fingerprint = CharField(required=False, allow_blank=True, default="")
    # CharField (not URLField) on purpose: a URLField's URLValidator runs
    # *before* validate_web_url and rejects schemeless input, making the
    # scheme normalization below unreachable. We validate explicitly instead.
    web_url = CharField(required=False, allow_blank=True, default="")
    charset = ChoiceField(choices=Charset.choices, default=Charset.NONE)

    def validate_p4port(self, value: str) -> str:
        value = value.strip().rstrip("/")
        try:
            validate_p4port_transport(value)
        except InvalidP4Port as e:
            raise serializers.ValidationError(str(e))
        return value

    def validate_web_url(self, value: str) -> str:
        value = value.strip().rstrip("/")
        if not value:
            return value
        # The Swarm web URL is used verbatim as the base of stacktrace links, so it
        # must carry a scheme; otherwise links render as schemeless/relative URLs.
        # Normalize scheme-relative ("//host") and schemeless ("host") inputs to
        # https:// before validating, then reject anything that still isn't a URL.
        if value.startswith("//"):
            value = f"https:{value}"
        elif not value.startswith(("http://", "https://")):
            value = f"https://{value}"
        # DRF already converts a DjangoValidationError from here into a 400, but
        # re-raise as a DRF ValidationError explicitly so the contract is obvious.
        try:
            URLValidator(schemes=["http", "https"])(value)
        except DjangoValidationError:
            raise serializers.ValidationError("Enter a valid URL.")
        return value

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if attrs["p4port"].startswith("ssl") and not attrs.get("ssl_fingerprint"):
            raise serializers.ValidationError(
                {"ssl_fingerprint": "SSL fingerprint is required when P4PORT uses ssl"}
            )
        return attrs


# Allowlist of metadata keys safe to return from get_config_data().
# The `password` key holds either a Perforce password or a P4 ticket (see
# PerforceInstallationSerializer.auth_type). Both are live credentials usable
# against the external Perforce server, so this list is allowlist-only —
# anything new added to metadata stays out of the API response by default.
_CONFIG_DATA_ALLOWLIST = frozenset(
    {"p4port", "user", "auth_type", "ssl_fingerprint", "client", "web_url", "charset"}
)


# Errnos for a host or network Sentry has no route to.
_UNREACHABLE_ERRNOS = frozenset({errno.EHOSTUNREACH, errno.ENETUNREACH})

# What the server says when the login ticket has expired or was never valid.
_EXPIRED_LOGIN_MESSAGES = (
    "Your session has expired",
    "Perforce password (P4PASSWD) invalid or unset",
)


def _error_chain(exc: BaseException) -> Iterator[BaseException]:
    """The error, then each error it was raised from or while handling."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        yield current
        current = current.__cause__ or current.__context__


class PerforceIntegration(RepositoryIntegration[PerforceClient], CommitContextIntegration):
    """
    Integration for P4 Core version control system.
    Provides stacktrace linking to depot files and suspect commit detection.
    """

    integration_name = "perforce"

    @property
    def integration_id(self) -> int:
        return self.model.id

    def __init__(
        self,
        model: Integration,
        organization_id: int,
    ):
        super().__init__(model=model, organization_id=organization_id)
        self._client: PerforceClient | None = None

    def is_customer_hosted(self) -> bool:
        return True

    def is_broken_integration_error(self, exc: Exception) -> HaltReason | None:
        if isinstance(exc, PerforceConfigurationError):
            return "configuration_error"
        for cause in _error_chain(exc):
            # An untrusted certificate fails until the settings change. Other SSL errors, such as
            # a dropped connection, are left to retry.
            if isinstance(cause, (RestrictedIPAddress, ssl.SSLCertVerificationError)):
                return "configuration_error"
            if isinstance(cause, ssl.SSLError):
                break
            if isinstance(cause, TimeoutError):
                return "host_timeout"
            if isinstance(cause, (ConnectionResetError, BrokenPipeError)):
                return "connection_reset"
            # Refused connections and host names that don't resolve. Other OSErrors, such as a
            # full disk on Sentry's side, aren't the customer's.
            if isinstance(cause, (ConnectionRefusedError, socket.gaierror)) or (
                isinstance(cause, OSError) and cause.errno in _UNREACHABLE_ERRNOS
            ):
                return "host_unreachable"
            # The server hung up, which can happen during login. It says nothing about whether the
            # login is valid.
            if isinstance(cause, P4Exception) and "closed the connection" in str(cause):
                return "connection_reset"
            # The server rejects every command once the login ticket expires.
            if isinstance(cause, P4Exception) and any(
                message in str(cause) for message in _EXPIRED_LOGIN_MESSAGES
            ):
                return "identity_not_valid"
        return super().is_broken_integration_error(exc)

    def get_repo_external_id(self, repo: Mapping[str, Any]) -> str:
        """
        Derive the external_id for a depot.

        Perforce has no provider-side repository id, so the depot path (e.g.
        ``//depot``) is the stable identifier. This must match what the
        manual-add path stores (``PerforceRepositoryProvider.get_repository_data``)
        so periodic sync and manual adds converge on the same Repository rows
        instead of creating duplicates.
        """
        return f"//{repo['name']}"

    def get_client(self) -> PerforceClient:
        """Get the Perforce client instance."""
        if self._client is not None:
            return self._client

        # Accessing self.org_integration will raise OrganizationIntegrationNotFound if it doesn't exist
        self._client = PerforceClient(
            integration=self.model,
            org_integration=self.org_integration,
        )
        return self._client

    def on_create_or_update_comment_error(self, api_error: ApiError, metrics_base: str) -> bool:
        """
        Handle errors from PR comment operations.
        Perforce doesn't have native pull requests, so this always returns False.
        """
        return False

    def source_url_matches(self, url: str) -> bool:
        """Check if URL is from this Perforce server."""
        if url.startswith("p4://"):
            return True

        web_url = self.model.metadata.get("web_url")
        if web_url and url.startswith(web_url):
            return True

        return False

    def _check_file(self, repo: Repository, filepath: str, branch: str | None = None) -> str | None:
        """
        Check if a file exists in the Perforce depot and return the URL.

        Uses the client's check_file method to verify file existence on the P4 server.

        Args:
            repo: Repository object
            filepath: File path (may be absolute depot path or relative path)
            branch: Branch/stream name (optional)

        Returns:
            Formatted URL if the file exists, None otherwise

        Raises:
            ApiUnauthorized: For authentication failures (should be shown to user)
            IntegrationError: For configuration errors (should be shown to user)
        """
        try:
            client = self.get_client()
            # Use client's check_file to verify file exists on P4 server
            result = client.check_file(repo, filepath, branch)
            if result is None:
                return None
            # File exists, return formatted URL
            return self.format_source_url(repo, filepath, branch)
        except (ApiUnauthorized, IntegrationError):
            # Re-raise auth/config errors so they're visible to users
            raise
        except ApiError:
            # Re-raise API errors for visibility
            raise
        except Exception:
            # For other errors (e.g., file not found), return None
            return None

    def format_source_url(self, repo: Repository, filepath: str, branch: str | None) -> str:
        """
        Format source URL for stacktrace linking.

        The Symbolic transformer includes revision info directly in the filepath
        using Perforce's file revision syntax (e.g., "processor.cpp#1").

        Args:
            repo: Repository object
            filepath: File path, may include #revision (e.g., "app/file.cpp#1")
            branch: Either a Perforce stream name (e.g., "main", "dev") inserted after
                   the depot path, or a changelist number (all digits) passed by the
                   stacktrace-link layer as the commit "sha". A changelist is a revision,
                   not a stream, so it is rendered as a revision specifier
                   ("@<changelist>") rather than spliced into the depot path.

        Returns:
            Formatted URL (p4:// or Swarm web viewer URL)
        """
        # Use client's build_depot_path to handle both relative and absolute paths correctly
        client = self.get_client()

        # `branch` is overloaded by the generic stacktrace-link layer: it is either a
        # stream name (the code mapping's default branch, e.g. "main") or a commit
        # "sha". In Perforce a commit sha is a changelist number (all digits). A
        # changelist is a *revision*, not a stream, so it must not be passed to
        # build_depot_path as a stream -- doing so yields a bogus
        # "//depot/<changelist>/..." path. Render it as a revision specifier instead.
        changelist: str | None = None
        stream = branch
        if branch is not None and branch.isdigit():
            changelist = branch
            stream = None

        full_path = client.build_depot_path(repo, filepath, stream)

        # A file revision may also arrive embedded in the path via the Symbolic
        # transformer's "#<rev>" syntax (e.g. "file.cpp#1").
        path_without_rev = full_path
        file_revision: str | None = None
        if "#" in full_path:
            path_without_rev, file_revision = full_path.rsplit("#", 1)

        # Swarm uses "@<changelist>" as the revision specifier for a changelist.
        revision = file_revision or (f"@{changelist}" if changelist else None)

        # If Swarm web viewer is configured, use it.
        # Web URL is stored in Integration.metadata.
        web_url = self.model.metadata.get("web_url")

        if web_url:
            # Swarm format: /files/<depot_path>?v=<revision>
            if revision:
                return f"{web_url}/files{path_without_rev}?v={revision}"
            return f"{web_url}/files{path_without_rev}"

        # Default: p4:// protocol URL with revision syntax.
        # Strip leading // from the path to avoid p4:////
        url = f"p4://{path_without_rev.lstrip('/')}"
        if file_revision:
            url = f"{url}#{file_revision}"
        elif changelist:
            url = f"{url}@{changelist}"
        return url

    def get_stacktrace_link(
        self, repo: Repository, filepath: str, default: str, version: str | None
    ) -> str | None:
        """
        Restore the Perforce changelist specifier after base URL-encoding.

        The base implementation percent-encodes the URL path, which turns the
        ``@<changelist>`` suffix that ``format_source_url`` appends to ``p4://``
        links into ``%40<changelist>``. ``@`` is Perforce's changelist operator
        and must stay literal for the link to resolve, so restore just that
        trailing suffix. Any other ``%40`` (e.g. an ``@`` inside a file name,
        which Perforce stores percent-encoded) is left untouched.
        """
        url = super().get_stacktrace_link(repo, filepath, default, version)
        if url is not None:
            url = re.sub(r"%40(\d+)$", r"@\1", url)
        return url

    def extract_branch_from_source_url(self, repo: Repository, url: str) -> str:
        """
        Extract branch/stream from URL.
        For Perforce, streams are part of the depot path, not separate refs.
        Returns empty string as we don't use branch refs.
        """
        return ""

    def extract_source_path_from_source_url(self, repo: Repository, url: str) -> str:
        """
        Extract file path from URL, removing revision specifiers.

        Handles URLs with revisions like:
        - p4://depot/path/file.cpp#42      (file revision)
        - p4://depot/path/file.cpp@2998    (changelist)
        - https://swarm/files//depot/path/file.cpp?v=@2998

        Returns just the file path without revision info.
        """
        depot_path = repo.config.get("depot_path", repo.name)

        # Handle Swarm web viewer URLs
        # Web URL is stored in Integration.metadata
        web_url = self.model.metadata.get("web_url")
        if web_url and url.startswith(web_url):
            # Strip Swarm base URL and /files prefix
            # e.g., "https://swarm.example.com/files//depot/path/file.cpp" -> "//depot/path/file.cpp"
            url = url[len(web_url) :]
            if url.startswith("/files"):
                url = url[6:]  # Remove "/files"

        # Remove p4:// prefix
        if url.startswith("p4://"):
            url = url[5:]

        # Remove query parameters first (Swarm carries the revision as `?v=@<cl>`,
        # so this also strips the changelist for web-viewer URLs).
        if "?" in url:
            url = url.split("?")[0]

        # Remove a `#<file-revision>` specifier.
        if "#" in url:
            url = url.split("#")[0]

        # Remove a trailing `@<changelist>` specifier only. Splitting on any `@`
        # would truncate a path that legitimately contains one (e.g. a scoped dir
        # like `@babel`), so anchor to a numeric changelist at the very end.
        url = re.sub(r"@\d+$", "", url)

        # Normalize both paths by stripping leading slashes for comparison
        # depot_path is typically "//depot" from config
        # url after stripping prefix is "depot/path/file.cpp"
        normalized_depot = depot_path.lstrip("/")
        normalized_url = url.lstrip("/")

        # Remove depot prefix to get relative path
        # Ensure exact match by checking for separator or exact equality
        if normalized_url.startswith(normalized_depot + "/") or normalized_url == normalized_depot:
            return normalized_url[len(normalized_depot) :].lstrip("/")

        return url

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
        Get list of depots/streams from Perforce server.

        Args:
            query: Optional search query to filter depot names
            page_number_limit: Ignored (kept for base class compatibility)

        Returns:
            List of repository dictionaries
        """
        try:
            client = self.get_client()
            depots = client.get_depots()

            repositories: list[RepositoryInfo] = []
            for depot in depots:
                depot_name = depot["name"]
                depot_path = f"//{depot_name}"

                # Filter by query if provided
                if query and query.lower() not in depot_name.lower():
                    continue

                repositories.append(
                    {
                        "name": depot_name,
                        "identifier": depot_path,
                        "external_id": self.get_repo_external_id(depot),
                        "default_branch": None,  # Perforce uses depot paths, not branch refs
                    }
                )

            return repositories

        except ApiError:
            # Re-raise authentication/connection errors so user sees them
            raise
        except Exception as e:
            raise IntegrationError(f"Failed to fetch repositories from Perforce: {str(e)}")

    def has_repo_access(self, repo: RpcRepository) -> bool:
        """Check if integration can access the depot."""
        try:
            client = self.get_client()
            depot_path = repo.config.get("depot_path", repo.name)

            # Verify depot exists by checking depot list instead of listing all files
            # Using "..." wildcard would fetch metadata for all files in large repos
            depots = client.get_depots()

            # Extract depot name from path (e.g., "//depot" -> "depot")
            depot_name = depot_path.lstrip("/").split("/")[0]

            # Check if depot exists in the list
            return any(depot["name"] == depot_name for depot in depots)

        except Exception:
            return False

    def get_organization_config(self) -> list[dict[str, Any]]:
        """
        Get configuration form fields for organization-level settings.

        Returns the form schema (field definitions, labels, help text, types).
        Current values are provided separately via get_config_data().
        """
        return [
            {
                "name": "p4port",
                "type": "string",
                "label": "P4PORT (Server Address)",
                "placeholder": "ssl:perforce.company.com:1666",
                "help": "Perforce server address in P4PORT format. Examples: 'ssl:perforce.company.com:1666' (encrypted), 'perforce.company.com:1666' or 'tcp:perforce.company.com:1666' (plaintext). SSL is strongly recommended for production use.",
                "required": True,
            },
            {
                "name": "user",
                "type": "string",
                "label": "Perforce Username",
                "placeholder": "sentry-bot",
                "help": "Username for authenticating with Perforce. Required for both password and ticket authentication.",
                "required": True,
            },
            {
                "name": "auth_type",
                "type": "choice",
                "label": "Authentication Type",
                "choices": [
                    ["password", "Password"],
                    ["ticket", "P4 Ticket"],
                ],
                "help": "Select whether you're providing a password or a P4 ticket. Tickets are obtained via 'p4 login -p' and don't require re-authentication.",
                "required": True,
            },
            {
                "name": "password",
                "type": "secret",
                "label": "Password / Ticket",
                "placeholder": "••••••••",
                "help": "Your Perforce password or P4 authentication ticket (depending on the authentication type selected above).",
                "required": True,
            },
            {
                "name": "ssl_fingerprint",
                "type": "string",
                "label": "SSL Fingerprint (Required for SSL)",
                "placeholder": "AB:CD:EF:01:23:45:67:89:AB:CD:EF:01:23:45:67:89:AB:CD:EF:01",
                "help": "SSL fingerprint for secure connections. Required when using 'ssl:' protocol. Obtain with: p4 -p ssl:host:port trust -y",
                "required": False,
            },
            {
                "name": "client",
                "type": "string",
                "label": "Perforce Client/Workspace (Optional)",
                "placeholder": "sentry-workspace",
                "help": "Optional: Specify a client workspace name",
                "required": False,
            },
            {
                "name": "web_url",
                "type": "string",
                "label": "P4 Core URL (Optional)",
                "placeholder": "https://swarm.company.com",
                "help": "Optional: URL to P4 Core web viewer for browsing files",
                "required": False,
            },
            {
                "name": "charset",
                "type": "choice",
                "label": "Server Encoding",
                "choices": [
                    [Charset.NONE.value, Charset.NONE.label],
                    [Charset.UTF8.value, Charset.UTF8.label],
                ],
                "help": (
                    "Select 'Unicode server (UTF-8)' if your Perforce server was "
                    "initialized in Unicode mode (`p4d -xi`). Unicode servers "
                    "reject clients that do not declare a charset on connect."
                ),
                "required": True,
            },
        ]

    def get_config_data(self) -> Mapping[str, Any]:
        """
        Get current configuration values for the integration.

        This is called by the serializer to populate the form fields with existing values.
        Since we store credentials in integration.metadata (not org_integration.config),
        we override the base implementation to read from metadata.

        Returns only fields in _CONFIG_DATA_ALLOWLIST. The credential field is
        excluded — it surfaces in the org integrations API response, which is
        readable by org:read.

        Returns:
            Dictionary of non-secret configuration values that will be used to
            populate the form fields defined in get_organization_config().
        """
        return {k: v for k, v in self.model.metadata.items() if k in _CONFIG_DATA_ALLOWLIST}

    def update_organization_config(self, data: Mapping[str, Any]) -> None:
        """
        Update organization configuration by saving to integration.metadata.

        Since each organization has its own private Perforce integration instance,
        we store credentials in integration.metadata instead of org_integration.config.

        Only updates fields that are present in data, preserving existing values
        for fields not included in the update.

        Args:
            data: Updated configuration data from the form (only changed fields)
        """
        from sentry.integrations.services.integration import integration_service

        data = dict(data)

        if "p4port" in data:
            p4port = str(data["p4port"]).strip().rstrip("/")
            try:
                validate_p4port_transport(p4port)
            except InvalidP4Port as e:
                raise IntegrationError(str(e))
            data["p4port"] = p4port

        # Update integration metadata with new values
        metadata = dict(self.model.metadata)  # Create a mutable copy
        metadata.update(data)  # Only update fields present in data

        # Update the integration with new metadata
        integration_service.update_integration(
            integration_id=self.model.id,
            metadata=metadata,
        )

        # Refresh self.model from database to get updated metadata
        refreshed = integration_service.get_integration(integration_id=self.model.id)
        if refreshed:
            self.model = refreshed

        # Invalidate cached client so it gets recreated with new credentials
        self._client = None

    def _get_debug_metadata_keys(self) -> list[str]:
        return ["p4port", "user", "auth_type", "web_url"]


class PerforceIntegrationProvider(IntegrationProvider):
    """Provider for Perforce integration."""

    key = "perforce"
    name = "Perforce"
    metadata = metadata
    integration_cls = PerforceIntegration
    features = frozenset(
        [
            IntegrationFeatures.STACKTRACE_LINK,
            IntegrationFeatures.COMMITS,
        ]
    )

    def get_pipeline_api_steps(self) -> ApiPipelineSteps[IntegrationPipeline]:
        return [PerforceInstallationApiStep()]

    def build_integration(self, state: Mapping[str, Any]) -> IntegrationData:
        """
        Build integration data from installation state.

        Each organization gets its own private Perforce integration instance,
        even if multiple orgs connect to the same Perforce server. This ensures
        credentials and configuration are isolated per organization.

        Credentials are stored in Integration.metadata since each integration
        is unique per organization (external_id includes org_id).

        Args:
            state: Installation state from pipeline

        Returns:
            Integration data dictionary

        Raises:
            IntegrationError: If organization_id is not provided
        """
        # Validate organization_id is present
        organization_id = state.get("organization_id")
        if not organization_id:
            raise IntegrationError("Organization ID is required for Perforce integration")

        # Use p4port if available, otherwise fall back to host:port for legacy
        installation_data = state.get("installation_data", {})
        p4port = (
            installation_data.get("p4port")
            or state.get("p4port")
            or f"{state.get('host', 'localhost')}:{state.get('port', '1666')}"
        )

        # Create unique external_id per organization to ensure private integrations
        # Use hash to avoid exceeding 64-character external_id limit with long hostnames
        # Format: "perforce-org-{org_id}-{hash}" where hash is first 8 chars of SHA256(p4port)
        p4port_hash = hashlib.sha256(p4port.encode("utf-8")).hexdigest()[:8]
        external_id = f"perforce-org-{organization_id}-{p4port_hash}"

        # Store credentials in Integration.metadata
        metadata: PerforceMetadata = {
            "p4port": p4port,
            "user": installation_data.get("user", ""),
            "auth_type": installation_data.get("auth_type", "password"),  # Default to password
            "password": installation_data.get("password", ""),
            "charset": installation_data.get("charset", Charset.NONE.value),
        }

        # Add optional fields if provided
        if installation_data.get("client"):
            metadata["client"] = installation_data["client"]

        if installation_data.get("ssl_fingerprint"):
            metadata["ssl_fingerprint"] = installation_data["ssl_fingerprint"]

        if installation_data.get("web_url"):
            metadata["web_url"] = installation_data["web_url"]

        return {
            "name": state.get("name", f"Perforce ({p4port})"),
            "external_id": external_id,
            "metadata": dict(metadata),  # Cast TypedDict to dict for compatibility
        }

    def post_install(
        self,
        integration: Integration,
        organization: RpcOrganization,
        *,
        extra: dict[str, Any],
    ) -> None:
        """
        Actions after installation.

        Configuration is now stored in Integration.metadata (set by build_integration),
        so no additional setup is needed per organization.
        """
        pass

    def setup(self) -> None:
        """Setup integration provider."""
        from sentry.plugins.base import bindings

        from .repository import PerforceRepositoryProvider

        bindings.add(
            "integration-repository.provider",
            PerforceRepositoryProvider,
            id="integrations:perforce",
        )


class PerforceInstallationApiStep:
    step_name = "installation_config"

    def get_step_data(self, pipeline: IntegrationPipeline, request: HttpRequest) -> dict[str, Any]:
        return {}

    def get_serializer_cls(self) -> type:
        return PerforceInstallationSerializer

    def handle_post(
        self,
        validated_data: dict[str, str],
        pipeline: IntegrationPipeline,
        request: HttpRequest,
    ) -> PipelineStepResult:
        # We want to verify the supplied credentials before completing the
        # pipeline, but PerforceClient is built to read its config from a real
        # Integration row — which does not exist yet at this point in setup.
        #
        # Fake just enough of the Integration / OrganizationIntegration shape
        # for the client's constructor: a `metadata` dict on `integration`, and
        # any truthy object for `org_integration` (the constructor only checks
        # that it is not None). `get_depots()` does not touch either beyond
        # that, so this is safe for a one-shot connection probe.
        #
        # TODO(epurkhiser): We should decouple the client from the integration
        # so we don't have to do this.
        try:
            client = PerforceClient(
                integration=cast(
                    Integration,
                    SimpleNamespace(
                        metadata={
                            "p4port": validated_data.get("p4port"),
                            "user": validated_data.get("user"),
                            "password": validated_data.get("password"),
                            "auth_type": validated_data.get("auth_type", "password"),
                            "client": validated_data.get("client"),
                            "ssl_fingerprint": validated_data.get("ssl_fingerprint"),
                            "charset": validated_data.get("charset", Charset.NONE.value),
                        },
                    ),
                ),
                org_integration=cast(OrganizationIntegration, SimpleNamespace()),
            )
            client.get_depots()
        except ApiUnauthorized as e:
            return PipelineStepResult.error(
                f"Authentication failed: {e}. Please check your username and password."
            )
        except ApiError as e:
            return PipelineStepResult.error(
                f"Failed to connect to Perforce server: {e}. Please verify your server address and SSL fingerprint."
            )
        except Exception as e:
            logger.exception(
                "perforce.setup.connection-verification-failed",
                extra={
                    "p4port": validated_data.get("p4port"),
                    "error": str(e),
                },
            )
            return PipelineStepResult.error(f"Unexpected error during connection verification: {e}")

        pipeline.bind_state("installation_data", validated_data)
        pipeline.bind_state("organization_id", pipeline.organization.id)
        return PipelineStepResult.advance()
