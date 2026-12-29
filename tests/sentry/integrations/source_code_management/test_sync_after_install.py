from unittest.mock import MagicMock, patch

import pytest

from sentry.integrations.base import IntegrationProvider
from sentry.integrations.bitbucket.integration import BitbucketIntegrationProvider
from sentry.integrations.bitbucket_server.integration import BitbucketServerIntegrationProvider
from sentry.integrations.cursor_origin.integration import CursorOriginIntegrationProvider
from sentry.integrations.github.integration import GitHubIntegrationProvider
from sentry.integrations.github_enterprise.integration import GitHubEnterpriseIntegrationProvider
from sentry.integrations.gitlab.integration import GitlabIntegrationProvider
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.integrations.perforce.integration import PerforceIntegrationProvider
from sentry.integrations.source_code_management.sync_repos import (
    MIGRATION_HEAD_START_SECONDS,
    SCM_SYNC_PROVIDERS,
)
from sentry.integrations.vsts.integration import VstsIntegrationProvider
from sentry.models.organization import Organization
from sentry.organizations.services.organization.serial import serialize_rpc_organization
from sentry.silo.base import SiloMode
from sentry.testutils.factories import Factories
from sentry.testutils.pytest.fixtures import django_db_all
from sentry.testutils.silo import assume_test_silo_mode, control_silo_test

SYNC_TASK = "sentry.integrations.source_code_management.sync_repos.sync_repos_for_org.apply_async"
MIGRATE_TASK = "sentry.integrations.tasks.migrate_repo.migrate_repo.apply_async"

PROVIDERS: list[type[IntegrationProvider]] = [
    GitHubIntegrationProvider,
    GitHubEnterpriseIntegrationProvider,
    GitlabIntegrationProvider,
    BitbucketIntegrationProvider,
    BitbucketServerIntegrationProvider,
    VstsIntegrationProvider,
    PerforceIntegrationProvider,
    CursorOriginIntegrationProvider,
]


def _install(
    provider_class: type[IntegrationProvider], organization: Organization
) -> OrganizationIntegration:
    integration = Factories.create_integration(
        organization=organization, provider=provider_class.key, external_id="install-1"
    )
    with assume_test_silo_mode(SiloMode.CELL):
        rpc_organization = serialize_rpc_organization(organization)
    provider_class().post_install(integration, rpc_organization, extra={})
    return OrganizationIntegration.objects.get(
        integration=integration, organization_id=organization.id
    )


def test_covers_every_synced_provider() -> None:
    assert {provider.key for provider in PROVIDERS} == set(SCM_SYNC_PROVIDERS)


@django_db_all
@control_silo_test
@pytest.mark.parametrize("provider_class", PROVIDERS)
@patch("sentry.integrations.gitlab.tasks.update_all_project_webhooks.delay")
@patch(SYNC_TASK)
def test_install_queues_sync(
    mock_sync: MagicMock, _: MagicMock, provider_class: type[IntegrationProvider]
) -> None:
    org_integration = _install(provider_class, Factories.create_organization())

    mock_sync.assert_called_once_with(
        kwargs={"organization_integration_id": org_integration.id, "track_status": True},
        countdown=None,
    )


@django_db_all
@control_silo_test
@pytest.mark.parametrize(
    ("provider_class", "legacy_provider"),
    [
        (BitbucketIntegrationProvider, "bitbucket"),
        (BitbucketServerIntegrationProvider, "bitbucket_server"),
        (VstsIntegrationProvider, "visualstudio"),
    ],
)
@patch(MIGRATE_TASK)
@patch(SYNC_TASK)
def test_sync_gives_migrations_a_head_start(
    mock_sync: MagicMock,
    mock_migrate: MagicMock,
    provider_class: type[IntegrationProvider],
    legacy_provider: str,
) -> None:
    organization = Factories.create_organization()
    project = Factories.create_project(organization=organization)
    with assume_test_silo_mode(SiloMode.CELL):
        Factories.create_repo(project=project, name="org/example", provider=legacy_provider)

    _install(provider_class, organization)

    mock_migrate.assert_called_once()
    assert mock_sync.call_args.kwargs["countdown"] == MIGRATION_HEAD_START_SECONDS
