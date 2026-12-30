from unittest.mock import MagicMock, call, patch

import responses

from sentry.integrations.github.integration import GitHubIntegrationProvider
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.integrations.source_code_management.repo_sync_status import (
    FEATURE,
    RepoSyncOk,
    RepoSyncTrigger,
    get_status,
)
from sentry.integrations.source_code_management.sync_repos import sync_repos_for_org
from sentry.models.repository import Repository
from sentry.organizations.services.organization.serial import serialize_rpc_organization
from sentry.silo.base import SiloMode
from sentry.testutils.cases import IntegrationTestCase
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.silo import assume_test_silo_mode, control_silo_test


@control_silo_test
class GitHubIntegrationPostInstallTest(IntegrationTestCase):
    provider = GitHubIntegrationProvider

    def setUp(self) -> None:
        super().setUp()
        self.integration = self.create_integration(
            organization=self.organization,
            provider="github",
            name="test-org",
            external_id="123456",
            metadata={"account_id": "789"},
        )

    @patch("sentry.integrations.services.repository.repository_service.get_repositories")
    @patch("sentry.integrations.tasks.migrate_repo.migrate_repo.apply_async")
    @patch("sentry.integrations.source_code_management.sync_repos.sync_repos_for_org.apply_async")
    def test_post_install_migrates_existing_repos(
        self,
        mock_sync: MagicMock,
        mock_migrate_repo: MagicMock,
        mock_get_repositories: MagicMock,
    ) -> None:
        mock_repo1 = MagicMock()
        mock_repo1.id = 1
        mock_repo2 = MagicMock()
        mock_repo2.id = 2
        mock_get_repositories.return_value = [mock_repo1, mock_repo2]

        provider = GitHubIntegrationProvider()
        provider.post_install(
            integration=self.integration,
            organization=serialize_rpc_organization(
                self.organization, include_projects=False, include_teams=False
            ),
            extra={"app_id": "app_1"},
        )

        assert mock_migrate_repo.call_count == 2

        expected_calls = [
            call(
                kwargs={
                    "repo_id": 1,
                    "integration_id": self.integration.id,
                    "organization_id": self.organization.id,
                }
            ),
            call(
                kwargs={
                    "repo_id": 2,
                    "integration_id": self.integration.id,
                    "organization_id": self.organization.id,
                }
            ),
        ]
        mock_migrate_repo.assert_has_calls(expected_calls, any_order=True)

        # GitHub migrations don't create webhooks, so the sync doesn't wait for them.
        org_integration = OrganizationIntegration.objects.get(
            integration=self.integration, organization_id=self.organization.id
        )
        mock_sync.assert_called_once_with(
            kwargs={"organization_integration_id": org_integration.id, "track_status": True},
            countdown=None,
        )

    @with_feature(FEATURE)
    @responses.activate
    @patch("sentry.integrations.github.client.get_jwt", return_value="jwt_token_1")
    def test_install_adds_repositories_and_reports_status(self, _: MagicMock) -> None:
        responses.add(
            responses.POST,
            "https://api.github.com/app/installations/123456/access_tokens",
            json={"token": "xxxxx", "expires_at": "3000-01-01T00:00:00Z"},
        )
        responses.add(
            responses.GET,
            "https://api.github.com/installation/repositories?per_page=100",
            json={
                "total_count": 1,
                "repositories": [
                    {"id": 1, "name": "example", "full_name": "test-org/example"},
                ],
            },
        )

        with patch.object(sync_repos_for_org, "apply_async") as mock_sync:
            GitHubIntegrationProvider().post_install(
                integration=self.integration,
                organization=serialize_rpc_organization(
                    self.organization, include_projects=False, include_teams=False
                ),
                extra={},
            )

        assert get_status(self.organization.id, self.integration.id) == RepoSyncOk(
            state="syncing", trigger=RepoSyncTrigger.INSTALL
        )

        with self.tasks():
            sync_repos_for_org(**mock_sync.call_args.kwargs["kwargs"])

        assert get_status(self.organization.id, self.integration.id) == RepoSyncOk(
            state="done", trigger=RepoSyncTrigger.INSTALL
        )
        with assume_test_silo_mode(SiloMode.CELL):
            repo = Repository.objects.get(organization_id=self.organization.id)
        assert repo.name == "test-org/example"
        assert repo.integration_id == self.integration.id
