import logging
from collections.abc import Mapping
from typing import Any, TypedDict

from taskbroker_client.retry import Retry

from sentry.constants import ObjectStatus
from sentry.integrations.services.integration import integration_service
from sentry.integrations.services.repository.service import repository_service
from sentry.integrations.source_code_management.metrics import (
    LinkAllReposHaltReason,
    SCMIntegrationInteractionEvent,
    SCMIntegrationInteractionType,
)
from sentry.integrations.source_code_management.repo_activity import record_last_pushes
from sentry.integrations.source_code_management.repo_sync_status import (
    record_sync_failed,
    record_synced,
)
from sentry.organizations.services.organization import organization_service
from sentry.plugins.providers.integration_repository import get_integration_repository_provider
from sentry.shared_integrations.exceptions import ApiError
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import integrations_control_tasks

logger = logging.getLogger(__name__)


class GitHubRepoInputConfig(TypedDict):
    external_id: str
    integration_id: int
    identifier: str


def get_repo_config(repo: Mapping[str, Any], integration_id: int) -> GitHubRepoInputConfig:
    return {
        "external_id": str(repo["id"]),
        "integration_id": integration_id,
        "identifier": repo["full_name"],
    }


@instrumented_task(
    name="sentry.integrations.github.tasks.link_all_repos",
    namespace=integrations_control_tasks,
    retry=Retry(times=3, on=(Exception,), ignore=(KeyError,)),
    processing_deadline_duration=60,
    silo_mode=SiloMode.CONTROL,
    silenced_exceptions=(KeyError,),
)
def link_all_repos(
    integration_key: str,
    integration_id: int,
    organization_id: int,
) -> None:
    with SCMIntegrationInteractionEvent(
        interaction_type=SCMIntegrationInteractionType.LINK_ALL_REPOS,
        integration_id=integration_id,
        organization_id=organization_id,
        provider_key=integration_key,
    ).capture() as lifecycle:
        integration = integration_service.get_integration(
            integration_id=integration_id, status=ObjectStatus.ACTIVE
        )
        if not integration:
            lifecycle.record_failure(str(LinkAllReposHaltReason.MISSING_INTEGRATION))
            return

        rpc_org = organization_service.get(id=organization_id)
        if rpc_org is None:
            lifecycle.record_failure(str(LinkAllReposHaltReason.MISSING_ORGANIZATION))
            return

        installation = integration.get_installation(organization_id=organization_id)

        client = installation.get_client()

        try:
            repositories = client.get_repos()
        except ApiError as e:
            if installation.is_rate_limited_error(e):
                lifecycle.record_halt(str(LinkAllReposHaltReason.RATE_LIMITED))
                record_sync_failed(
                    organization_id, integration_id, LinkAllReposHaltReason.RATE_LIMITED
                )
                return

            raise

        integration_repo_provider = get_integration_repository_provider(integration)

        repo_configs: list[GitHubRepoInputConfig] = []
        missing_repos = []
        for repo in repositories:
            try:
                repo_configs.append(get_repo_config(repo, integration_id))
            except KeyError:
                missing_repos.append(repo)
                continue

        created_repos, _reactivated_repos, existing_repos = (
            integration_repo_provider.create_repositories(
                configs=repo_configs, organization=rpc_org
            )
        )

        if created_repos:
            repository_service.auto_link_repos_by_name(
                organization_id=rpc_org.id, repo_ids=[r.id for r in created_repos]
            )
        record_synced(organization_id, integration_id)

        record_last_pushes(
            organization_id=rpc_org.id,
            integration_id=integration_id,
            provider=f"integrations:{integration.provider}",
            pushed_at_by_external_id={
                str(repo["id"]): repo.get("pushed_at") for repo in repositories if "id" in repo
            },
        )

        if existing_repos:
            lifecycle.record_halt(
                str(LinkAllReposHaltReason.REPOSITORY_NOT_CREATED),
                {"missing_repos": existing_repos, "integration_id": integration_id},
            )

        if missing_repos:
            lifecycle.record_halt(
                str(LinkAllReposHaltReason.REPOSITORY_NOT_CREATED),
                {"missing_repos": missing_repos, "integration_id": integration_id},
            )
