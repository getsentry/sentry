import datetime
from collections.abc import Mapping
from datetime import timezone
from functools import cached_property
from time import time
from typing import Any, cast

import pytest
import responses

from fixtures.vsts import COMMIT_DETAILS_EXAMPLE, COMPARE_COMMITS_EXAMPLE, FILE_CHANGES_EXAMPLE
from sentry.integrations.vsts.repository import VstsRepositoryProvider
from sentry.models.repository import Repository
from sentry.organizations.services.organization.serial import serialize_rpc_organization
from sentry.shared_integrations.exceptions import ApiError
from sentry.silo.base import SiloMode
from sentry.testutils.cases import IntegrationRepositoryTestCase, TestCase
from sentry.testutils.silo import assume_test_silo_mode, control_silo_test
from sentry.users.models.identity import Identity

COMMIT_ID = "6c36052c58bde5e57040ebe6bdb9f6a52c906fff"


@control_silo_test
class VisualStudioRepositoryProviderTest(TestCase):
    def setUp(self) -> None:
        self.base_url = "https://visualstudio.com/"
        self.vsts_external_id = "654321"

    @cached_property
    def provider(self) -> VstsRepositoryProvider:
        return VstsRepositoryProvider("integrations:vsts")

    def create_vsts_repo(self) -> Repository:
        integration = self.create_provider_integration(
            provider="vsts",
            external_id=self.vsts_external_id,
            name="Hello world",
            metadata={"domain_name": self.base_url},
        )
        default_auth = Identity.objects.create(
            idp=self.create_identity_provider(type="vsts"),
            user=self.user,
            external_id="123",
            data={
                "access_token": "123456789",
                "expires": int(time()) + 3600,
                "refresh_token": "rxxx-xxxx",
                "token_type": "jwt-bearer",
            },
        )
        integration.add_organization(self.organization, self.user, default_auth.id)
        with assume_test_silo_mode(SiloMode.CELL):
            repo = Repository.objects.create(
                provider="visualstudio",
                name="example",
                organization_id=self.organization.id,
                external_id="123",
                config={"instance": self.base_url, "project": "project-name", "name": "example"},
                integration_id=integration.id,
            )
        return repo

    def add_compare_commits_responses(
        self, file_changes_status: int = 200, commit_details_status: int = 200
    ) -> None:
        responses.add(
            responses.POST,
            "https://visualstudio.com/_apis/git/repositories/123/commitsBatch",
            body=COMPARE_COMMITS_EXAMPLE,
        )
        responses.add(
            responses.GET,
            f"https://visualstudio.com/_apis/git/repositories/123/commits/{COMMIT_ID}/changes",
            body=FILE_CHANGES_EXAMPLE if file_changes_status == 200 else "{}",
            status=file_changes_status,
        )
        responses.add(
            responses.GET,
            f"https://visualstudio.com/_apis/git/repositories/123/commits/{COMMIT_ID}",
            body=COMMIT_DETAILS_EXAMPLE if commit_details_status == 200 else "{}",
            status=commit_details_status,
        )

    @responses.activate
    def test_compare_commits(self) -> None:
        self.add_compare_commits_responses()
        repo = self.create_vsts_repo()

        res = self.provider.compare_commits(repo, "a", "b")

        assert res == [
            {
                "patch_set": [{"path": "/README.md", "type": "M"}],
                "author_email": "max@sentry.io",
                "author_name": "max bittker",
                "message": "Updated README.md\n\nSecond line\n\nFixes SENTRY-1",
                "id": "6c36052c58bde5e57040ebe6bdb9f6a52c906fff",
                "repository": "example",
                "timestamp": datetime.datetime(2018, 4, 24, 0, 3, 18, tzinfo=timezone.utc),
            }
        ]

    @responses.activate
    def test_compare_commits_keeps_commit_when_its_changes_are_not_found(self) -> None:
        self.add_compare_commits_responses(file_changes_status=404)
        repo = self.create_vsts_repo()

        res = self.provider.compare_commits(repo, "a", "b")

        commit: Mapping[str, Any] = res[0]
        assert (len(res), commit["id"], commit.get("patch_set")) == (1, COMMIT_ID, None)

    @responses.activate
    def test_compare_commits_keeps_changes_when_commit_details_are_not_found(self) -> None:
        self.add_compare_commits_responses(commit_details_status=404)
        repo = self.create_vsts_repo()

        res = self.provider.compare_commits(repo, "a", "b")

        commit: Mapping[str, Any] = res[0]
        assert commit["patch_set"] == [{"path": "/README.md", "type": "M"}]

    @responses.activate
    def test_compare_commits_raises_when_fetching_changes_fails(self) -> None:
        self.add_compare_commits_responses(file_changes_status=500)
        repo = self.create_vsts_repo()

        with pytest.raises(ApiError):
            self.provider.compare_commits(repo, "a", "b")

    @responses.activate
    def test_build_repository_config(self) -> None:
        organization = self.create_organization()
        integration = self.create_provider_integration(
            provider="vsts",
            external_id=self.vsts_external_id,
            name="Hello world",
            metadata={"domain_name": self.base_url},
        )
        data = {
            "name": "MyFirstProject",
            "external_id": "654321",
            "url": "https://mbittker.visualstudio.com/_git/MyFirstProject/",
            "instance": self.base_url,
            "project": "MyFirstProject",
            "installation": integration.id,
        }
        repository_config = self.provider.build_repository_config(
            serialize_rpc_organization(organization, include_projects=False, include_teams=False),
            data,
        )

        assert repository_config == {
            "name": "MyFirstProject",
            "external_id": self.vsts_external_id,
            "url": "https://mbittker.visualstudio.com/_git/MyFirstProject/",
            "config": {
                "project": "MyFirstProject",
                "name": "MyFirstProject",
                "instance": self.base_url,
            },
            "integration_id": integration.id,
        }

    def test_repository_external_slug(self) -> None:
        repo = Repository(
            name="MyFirstProject",
            url="https://mbittker.visualstudio.com/_git/MyFirstProject/",
            external_id=self.vsts_external_id,
        )
        result = self.provider.repository_external_slug(repo)
        assert result == repo.external_id

    def test_repository_external_slug_without_external_id(self) -> None:
        repo = Repository(
            name="MyFirstProject",
            url="https://mbittker.visualstudio.com/_git/MyFirstProject/",
            external_id=None,
        )
        result = self.provider.repository_external_slug(repo)
        assert result is None


@control_silo_test
class AzureDevOpsRepositoryProviderTest(IntegrationRepositoryTestCase):
    provider_name = "integrations:vsts"

    def setUp(self) -> None:
        super().setUp()
        self.base_url = "https://visualstudio.com/"
        self.vsts_external_id = "654321"
        self.integration = self.create_provider_integration(
            provider="vsts",
            external_id=self.vsts_external_id,
            name="Hello world",
            metadata={"domain_name": self.base_url},
        )
        default_auth = Identity.objects.create(
            idp=self.create_identity_provider(type="vsts"),
            user=self.user,
            external_id="123",
            data={
                "access_token": "123456789",
                "expires": int(time()) + 3600,
                "refresh_token": "rxxx-xxxx",
                "token_type": "jwt-bearer",
            },
        )
        self.integration.add_organization(self.organization, self.user, default_auth.id)
        with assume_test_silo_mode(SiloMode.CELL):
            self.repo = Repository.objects.create(
                provider="visualstudio",
                name="example",
                organization_id=self.organization.id,
                config={"instance": self.base_url, "project": "project-name", "name": "example"},
                integration_id=self.integration.id,
            )
        self.integration.get_provider().setup()

        self.default_repository_config = {
            "project": {"name": "getsentry"},
            "name": "example-repo",
            "id": "123",
            "_links": {
                "web": {"href": "https://example.gitlab.com/getsentry/projects/example-repo"}
            },
        }
        self.login_as(self.user)

    def tearDown(self) -> None:
        super().tearDown()
        responses.reset()

    def add_create_repository_responses(self, repository_config: Mapping[str, object]) -> None:
        responses.add(
            responses.GET,
            "https://visualstudio.com/_apis/git/repositories/123",
            json=repository_config,
        )

    @assume_test_silo_mode(SiloMode.CELL)
    def assert_repository(
        self, repository_config: Mapping[str, object], organization_id: int | None = None
    ) -> None:
        repo = Repository.objects.get(
            organization_id=organization_id or self.organization.id,
            provider=self.provider_name,
            external_id=repository_config["id"],
        )
        assert repo.name == repository_config["name"]
        links = cast(Mapping[str, Mapping[str, object]], repository_config["_links"])
        assert repo.url == links["web"]["href"]
        assert repo.integration_id == self.integration.id
        assert repo.config == {
            "instance": self.base_url,
            "project": cast(Mapping[str, object], repository_config["project"])["name"],
            "name": repository_config["name"],
        }

    @responses.activate
    def test_create_repository(self) -> None:
        response = self.create_repository(self.default_repository_config, self.integration.id)
        assert response.status_code == 201
        self.assert_repository(self.default_repository_config)

    def test_data_has_no_installation_id(self) -> None:
        response = self.create_repository(self.default_repository_config, None)
        assert response.status_code == 400
        self.assert_error_message(response, "validation", "requires an integration id")

    def test_data_integration_does_not_exist(self) -> None:
        integration_id = self.integration.id
        self.integration.delete()

        response = self.create_repository(self.default_repository_config, integration_id)
        assert response.status_code == 404
        self.assert_error_message(
            response, "not found", "Integration matching query does not exist."
        )

    def test_org_given_has_no_installation(self) -> None:
        organization = self.create_organization(owner=self.user)
        response = self.create_repository(
            self.default_repository_config, self.integration.id, organization.slug
        )
        assert response.status_code == 404

    @responses.activate
    def test_get_repo_request_fails(self) -> None:
        responses.add(
            responses.GET,
            "https://visualstudio.com/_apis/git/repositories/123",
            json=self.default_repository_config,
            status=503,
        )
        response = self.create_repository(
            self.default_repository_config, self.integration.id, add_responses=False
        )
        assert response.status_code == 503
