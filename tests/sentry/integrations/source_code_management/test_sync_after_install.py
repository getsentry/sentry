from unittest.mock import MagicMock, patch

import pytest

from sentry.integrations.base import IntegrationProvider
from sentry.integrations.bitbucket.integration import BitbucketIntegrationProvider
from sentry.integrations.bitbucket_server.integration import BitbucketServerIntegrationProvider
from sentry.integrations.github.integration import GitHubIntegrationProvider
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.integrations.perforce.integration import PerforceIntegrationProvider
from sentry.integrations.source_code_management.sync_repos import (
    SYNC_AFTER_INSTALL_DELAY_SECONDS,
    queue_sync_after_install,
)
from sentry.integrations.vsts.integration import VstsIntegrationProvider
from sentry.organizations.services.organization.serial import serialize_rpc_organization
from sentry.silo.base import SiloMode
from sentry.testutils.factories import Factories
from sentry.testutils.pytest.fixtures import django_db_all
from sentry.testutils.silo import assume_test_silo_mode, control_silo_test

SYNC_TASK = "sentry.integrations.source_code_management.sync_repos.sync_repos_for_org.apply_async"
LINK_ALL_REPOS_TASK = "sentry.integrations.github.integration.link_all_repos.apply_async"


@django_db_all
@control_silo_test
@pytest.mark.parametrize(
    "provider_class",
    [
        GitHubIntegrationProvider,
        BitbucketIntegrationProvider,
        BitbucketServerIntegrationProvider,
        VstsIntegrationProvider,
        PerforceIntegrationProvider,
    ],
)
@patch(LINK_ALL_REPOS_TASK)
@patch(SYNC_TASK)
def test_install_queues_sync(
    mock_sync: MagicMock, _: MagicMock, provider_class: type[IntegrationProvider]
) -> None:
    organization = Factories.create_organization()
    integration = Factories.create_integration(
        organization=organization, provider=provider_class.key, external_id="install-1"
    )
    org_integration = OrganizationIntegration.objects.get(
        integration=integration, organization_id=organization.id
    )
    with assume_test_silo_mode(SiloMode.CELL):
        rpc_organization = serialize_rpc_organization(organization)

    provider_class().post_install(integration, rpc_organization, extra={})

    mock_sync.assert_called_once_with(
        kwargs={"organization_integration_id": org_integration.id},
        countdown=SYNC_AFTER_INSTALL_DELAY_SECONDS,
    )


@django_db_all
@control_silo_test
@patch(SYNC_TASK)
def test_missing_org_integration_queues_nothing(mock_sync: MagicMock) -> None:
    queue_sync_after_install(organization_id=1, integration_id=1)

    mock_sync.assert_not_called()
