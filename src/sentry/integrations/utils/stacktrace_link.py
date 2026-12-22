from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import TYPE_CHECKING, NotRequired, TypedDict

from sentry.constants import ObjectStatus
from sentry.integrations.base import IntegrationInstallation
from sentry.integrations.models.repository_project_path_config import RepositoryProjectPathConfig
from sentry.integrations.services.integration import integration_service
from sentry.integrations.source_code_management.repository import RepositoryIntegration
from sentry.issues.auto_source_code_config.code_mapping import (
    convert_stacktrace_frame_path_to_source_path,
)
from sentry.models.repository import Repository
from sentry.shared_integrations.exceptions import ApiError, ApiRateLimitedError
from sentry.utils.event_frames import EventFrame

if TYPE_CHECKING:
    from sentry.issues.endpoints.project_stacktrace_link import StacktraceLinkContext

logger = logging.getLogger(__name__)


class RepositoryLinkOutcome(TypedDict):
    sourceUrl: NotRequired[str]
    error: NotRequired[str]
    attemptedUrl: NotRequired[str]
    sourcePath: NotRequired[str]


def get_installation(config: RepositoryProjectPathConfig) -> IntegrationInstallation | None:
    integration = integration_service.get_integration(
        organization_integration_id=config.organization_integration_id, status=ObjectStatus.ACTIVE
    )
    if not integration:
        return None

    return integration.get_installation(
        organization_id=config.project_repository.project.organization_id
    )


def get_link(
    config: RepositoryProjectPathConfig,
    install: IntegrationInstallation | None,
    src_path: str,
    version: str | None = None,
) -> RepositoryLinkOutcome:
    result: RepositoryLinkOutcome = {}

    repository = config.project_repository.repository

    if not install:
        result["error"] = "integration_not_found"
        return result

    link = None
    try:
        if isinstance(install, RepositoryIntegration):
            link = install.get_stacktrace_link(
                repository, src_path, str(config.default_branch or ""), version
            )
    except ApiError as e:
        if e.code != 403:
            raise
        result["error"] = "integration_link_forbidden"

    # If the link was not found, attach the URL that we attempted.
    if link:
        result["sourceUrl"] = link
    else:
        result["error"] = result.get("error") or "file_not_found"
        assert isinstance(install, RepositoryIntegration)
        result["attemptedUrl"] = install.format_source_url(
            repository, src_path, str(config.default_branch or "")
        )
    result["sourcePath"] = src_path

    return result


class StacktraceLinkConfig(TypedDict):
    config: RepositoryProjectPathConfig
    outcome: RepositoryLinkOutcome
    repository: Repository


class StacktraceLinkOutcome(TypedDict):
    source_url: str | None
    error: str | None
    src_path: str | None
    current_config: StacktraceLinkConfig | None
    iteration_count: int


def get_stacktrace_config(
    configs: Sequence[RepositoryProjectPathConfig],
    ctx: StacktraceLinkContext,
) -> StacktraceLinkOutcome:
    """
    Try each code mapping until one links to a file that exists.

    Raises `ApiRateLimitedError` if there's no link and a provider was rate limiting us, since
    the file may exist in a repository we couldn't check.
    """
    rate_limited_integrations: set[int] = set()
    rate_limit_error: ApiRateLimitedError | None = None
    result: StacktraceLinkOutcome = {
        "source_url": None,
        "error": None,
        "src_path": None,
        "current_config": None,
        "iteration_count": 0,
    }
    # Projects can have hundreds of code mappings that share an integration, and loading an
    # installation takes several RPCs.
    installations: dict[int, IntegrationInstallation | None] = {}
    for config in configs:
        src_path = convert_stacktrace_frame_path_to_source_path(
            frame=EventFrame.from_dict(ctx),
            platform=ctx["platform"],
            sdk_name=ctx["sdk_name"],
            code_mapping=config,
        )
        result["src_path"] = src_path
        if not src_path:
            result["error"] = "stack_root_mismatch"
            continue

        org_integration_id = config.organization_integration_id
        # The limit is on the integration, so its other code mappings would hit it too.
        if org_integration_id in rate_limited_integrations:
            continue

        if org_integration_id not in installations:
            installations[org_integration_id] = get_installation(config)

        result["iteration_count"] += 1
        try:
            outcome = get_link(
                config,
                installations[org_integration_id],
                src_path,
                ctx["commit_id"],
            )
        except ApiRateLimitedError as e:
            rate_limited_integrations.add(org_integration_id)
            rate_limit_error = e
            continue

        repository = config.project_repository.repository
        result["current_config"] = {
            "config": config,
            "outcome": outcome,
            "repository": repository,
        }

        # Stop processing if a match is found
        if outcome.get("sourceUrl") and outcome["sourceUrl"]:
            result["source_url"] = outcome["sourceUrl"]
            return result

    if rate_limit_error is not None:
        raise rate_limit_error

    return result
