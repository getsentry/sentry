import datetime
from datetime import timezone
from functools import cached_property

import meteorjson as orjson
import pytest
import responses
from requests import PreparedRequest

from fixtures.bitbucket_server import (
    COMMIT_CHANGELIST_EXAMPLE,
    COMMIT_CHANGELIST_WITH_PAGES_FIRST_COMMIT_EXAMPLE,
    COMMIT_CHANGELIST_WITH_PAGES_SECOND_COMMIT_EXAMPLE_1_2,
    COMMIT_CHANGELIST_WITH_PAGES_SECOND_COMMIT_EXAMPLE_2_2,
    COMPARE_COMMITS_EXAMPLE,
    COMPARE_COMMITS_WITH_PAGES_1_2_EXAMPLE,
    COMPARE_COMMITS_WITH_PAGES_2_2_EXAMPLE,
    EXAMPLE_PRIVATE_KEY,
    REPO,
)
from sentry.constants import ObjectStatus
from sentry.integrations.bitbucket_server.repository import BitbucketServerRepositoryProvider
from sentry.integrations.bitbucket_server.webhook_config import build_webhook_update_data
from sentry.integrations.models.integration import Integration
from sentry.integrations.services.repository.serial import serialize_repository
from sentry.models.repository import Repository
from sentry.organizations.services.organization.serial import serialize_rpc_organization
from sentry.shared_integrations.exceptions import IntegrationError
from sentry.silo.base import SiloMode
from sentry.testutils.cases import APITestCase
from sentry.testutils.silo import assume_test_silo_mode
from sentry.users.models.identity import Identity, IdentityStatus


class BitbucketServerRepositoryProviderTest(APITestCase):
    @cached_property
    def integration(self) -> Integration:
        with assume_test_silo_mode(SiloMode.CONTROL):
            integration = self.create_provider_integration(
                provider="bitbucket_server",
                name="Example Bitbucket",
                metadata={"verify_ssl": False, "base_url": "https://bitbucket.example.com"},
            )
            identity_provider = self.create_identity_provider(
                external_id="bitbucket.example.com:sentry-test", type="bitbucket_server"
            )
            identity = Identity.objects.create(
                idp=identity_provider,
                user=self.user,
                scopes=(),
                status=IdentityStatus.VALID,
                data={
                    "consumer_key": "sentry-test",
                    "private_key": EXAMPLE_PRIVATE_KEY,
                    "access_token": "access-token",
                    "access_token_secret": "access-token-secret",
                },
            )
            integration.add_organization(self.organization, self.user, default_auth_id=identity.id)
        return integration

    @cached_property
    def provider(self) -> BitbucketServerRepositoryProvider:
        return BitbucketServerRepositoryProvider("bitbucket_server")

    def test_get_client(self) -> None:
        installation = self.integration.get_installation(self.organization.id)
        client = installation.get_client()
        assert client.base_url == self.integration.metadata["base_url"]
        assert client.verify_ssl == self.integration.metadata["verify_ssl"]

    @responses.activate
    def test_compare_commits(self) -> None:
        repo = Repository.objects.create(
            provider="bitbucket_server",
            name="sentryuser/newsdiffs",
            organization_id=self.organization.id,
            config={
                "name": "sentryuser/newsdiffs",
                "project": "sentryuser",
                "repo": "newsdiffs",
            },
            integration_id=self.integration.id,
        )

        responses.add(
            responses.GET,
            "https://bitbucket.example.com/rest/api/1.0/projects/sentryuser/repos/newsdiffs/commits",
            json=COMPARE_COMMITS_EXAMPLE,
        )

        responses.add(
            responses.GET,
            "https://bitbucket.example.com/rest/api/1.0/projects/sentryuser/repos/newsdiffs/commits/e18e4e72de0d824edfbe0d73efe34cbd0d01d301/changes",
            json=COMMIT_CHANGELIST_EXAMPLE,
        )

        res = self.provider.compare_commits(repo, None, "e18e4e72de0d824edfbe0d73efe34cbd0d01d301")

        assert res == [
            {
                "author_email": "sentryuser@getsentry.com",
                "author_name": "Sentry User",
                "message": "README.md edited online with Bitbucket",
                "id": "e18e4e72de0d824edfbe0d73efe34cbd0d01d301",
                "repository": "sentryuser/newsdiffs",
                "patch_set": [
                    {"path": "a.txt", "type": "M"},
                    {"path": "b.txt", "type": "A"},
                    {"path": "c.txt", "type": "D"},
                    {"path": "e.txt", "type": "D"},
                    {"path": "d.txt", "type": "A"},
                ],
                "timestamp": datetime.datetime(2019, 12, 19, 13, 56, 56, tzinfo=timezone.utc),
            }
        ]

    @responses.activate
    def test_compare_commits_with_two_pages(self) -> None:
        repo = Repository.objects.create(
            provider="bitbucket_server",
            name="sentryuser/newsdiffs",
            organization_id=self.organization.id,
            config={
                "name": "sentryuser/newsdiffs",
                "project": "sentryuser",
                "repo": "newsdiffs",
            },
            integration_id=self.integration.id,
        )

        responses.add(
            responses.GET,
            "https://bitbucket.example.com/rest/api/1.0/projects/sentryuser/repos/newsdiffs/commits?merges=exclude&limit=1000&since=d0352305beb41afb3a4ea79e3a97bf6a97520339&start=0&until=042bc8434e0c178d8745c7d9f90bddab9c927887",
            json=COMPARE_COMMITS_WITH_PAGES_1_2_EXAMPLE,
        )

        responses.add(
            responses.GET,
            "https://bitbucket.example.com/rest/api/1.0/projects/sentryuser/repos/newsdiffs/commits?merges=exclude&limit=1000&since=d0352305beb41afb3a4ea79e3a97bf6a97520339&start=1&until=042bc8434e0c178d8745c7d9f90bddab9c927887",
            json=COMPARE_COMMITS_WITH_PAGES_2_2_EXAMPLE,
        )

        responses.add(
            responses.GET,
            "https://bitbucket.example.com/rest/api/1.0/projects/sentryuser/repos/newsdiffs/commits/d0352305beb41afb3a4ea79e3a97bf6a97520339/changes",
            json=COMMIT_CHANGELIST_WITH_PAGES_FIRST_COMMIT_EXAMPLE,
        )

        responses.add(
            responses.GET,
            "https://bitbucket.example.com/rest/api/1.0/projects/sentryuser/repos/newsdiffs/commits/042bc8434e0c178d8745c7d9f90bddab9c927887/changes?limit=1000&start=0",
            json=COMMIT_CHANGELIST_WITH_PAGES_SECOND_COMMIT_EXAMPLE_1_2,
        )

        responses.add(
            responses.GET,
            "https://bitbucket.example.com/rest/api/1.0/projects/sentryuser/repos/newsdiffs/commits/042bc8434e0c178d8745c7d9f90bddab9c927887/changes?limit=1000&start=1",
            json=COMMIT_CHANGELIST_WITH_PAGES_SECOND_COMMIT_EXAMPLE_2_2,
        )

        res = self.provider.compare_commits(
            repo,
            "d0352305beb41afb3a4ea79e3a97bf6a97520339",
            "042bc8434e0c178d8745c7d9f90bddab9c927887",
        )

        assert res == [
            {
                "author_email": "sentryuser@getsentry.com",
                "author_name": "Sentry User",
                "message": "Fist commit",
                "id": "d0352305beb41afb3a4ea79e3a97bf6a97520339",
                "repository": "sentryuser/newsdiffs",
                "patch_set": [{"path": "a.txt", "type": "M"}, {"path": "b.txt", "type": "A"}],
                "timestamp": datetime.datetime(2019, 12, 19, 13, 56, 56, tzinfo=timezone.utc),
            },
            {
                "author_email": "sentryuser@getsentry.com",
                "author_name": "Sentry User",
                "message": "Second commit",
                "id": "042bc8434e0c178d8745c7d9f90bddab9c927887",
                "repository": "sentryuser/newsdiffs",
                "patch_set": [
                    {"path": "c.txt", "type": "D"},
                    {"path": "e.txt", "type": "D"},
                    {"path": "d.txt", "type": "A"},
                ],
                "timestamp": datetime.datetime(2019, 12, 19, 13, 56, 56, tzinfo=timezone.utc),
            },
        ]

    @responses.activate
    def test_on_create_repository_creates_signed_hook(self) -> None:
        repo = Repository.objects.create(
            provider="integrations:bitbucket_server",
            name="sentryuser/newsdiffs",
            organization_id=self.organization.id,
            config={"name": "sentryuser/newsdiffs", "project": "sentryuser", "repo": "newsdiffs"},
            integration_id=self.integration.id,
        )
        responses.add(
            responses.POST,
            "https://bitbucket.example.com/rest/api/1.0/projects/sentryuser/repos/newsdiffs/webhooks",
            json={"id": 79},
            status=201,
        )
        rpc_repo = serialize_repository(repo)

        self.provider.on_create_repository(rpc_repo, serialize_rpc_organization(self.organization))

        hook = orjson.loads(responses.calls[0].request.body)
        secret = hook["configuration"]["secret"]
        assert len(secret) == 64
        assert hook == {
            "name": "sentry-bitbucket-server-repo-hook",
            "url": f"http://testserver/extensions/bitbucket-server/organizations/{self.organization.id}/webhook/{self.integration.id}/",
            "active": True,
            "events": ["repo:refs_changed", "pr:merged"],
            "configuration": {"secret": secret},
        }
        repo.refresh_from_db()
        assert repo.config["webhook_id"] == 79
        assert repo.config["webhook_secret"] == secret
        assert rpc_repo.config["webhook_secret"] == secret

    def test_build_webhook_update_data_preserves_existing_fields(self) -> None:
        assert build_webhook_update_data(
            {
                "id": 79,
                "name": "custom-hook-name",
                "url": "https://sentry.example.com/custom-webhook",
                "active": False,
                "events": ["repo:refs_changed"],
                "sslVerificationRequired": False,
                "configuration": {
                    "secret": "old-secret",
                    "custom-setting": "preserved",
                },
            },
            secret="new-secret",
        ) == {
            "name": "custom-hook-name",
            "url": "https://sentry.example.com/custom-webhook",
            "active": False,
            "events": ["repo:refs_changed"],
            "sslVerificationRequired": False,
            "configuration": {
                "secret": "new-secret",
                "custom-setting": "preserved",
            },
        }

    @responses.activate
    def test_on_create_repository_keeps_existing_hook(self) -> None:
        repo = Repository.objects.create(
            provider="integrations:bitbucket_server",
            name="sentryuser/newsdiffs",
            organization_id=self.organization.id,
            config={
                "name": "sentryuser/newsdiffs",
                "project": "sentryuser",
                "repo": "newsdiffs",
                "webhook_id": 79,
            },
            integration_id=self.integration.id,
        )

        self.provider.on_create_repository(
            serialize_repository(repo), serialize_rpc_organization(self.organization)
        )

        assert len(responses.calls) == 0
        repo.refresh_from_db()
        assert "webhook_secret" not in repo.config

    @responses.activate
    def test_on_delete_repository_without_webhook(self) -> None:
        repo = Repository.objects.create(
            provider="integrations:bitbucket_server",
            name="sentryuser/newsdiffs",
            organization_id=self.organization.id,
            config={"name": "sentryuser/newsdiffs", "project": "sentryuser", "repo": "newsdiffs"},
            integration_id=self.integration.id,
        )

        self.provider.on_delete_repository(repo)

        assert len(responses.calls) == 0

    def _on_create_repository_discards_hook_when_repository_disabled(
        self, delete_status: int
    ) -> None:
        repo = Repository.objects.create(
            provider="integrations:bitbucket_server",
            name="sentryuser/newsdiffs",
            organization_id=self.organization.id,
            config={"name": "sentryuser/newsdiffs", "project": "sentryuser", "repo": "newsdiffs"},
            integration_id=self.integration.id,
        )

        def create(request: PreparedRequest) -> tuple[int, dict[str, str], str]:
            Repository.objects.filter(id=repo.id).update(status=ObjectStatus.DISABLED)
            return 201, {}, '{"id": 79}'

        responses.add_callback(
            responses.POST,
            "https://bitbucket.example.com/rest/api/1.0/projects/sentryuser/repos/newsdiffs/webhooks",
            callback=create,
        )
        responses.add(
            responses.DELETE,
            "https://bitbucket.example.com/rest/api/1.0/projects/sentryuser/repos/newsdiffs/webhooks/79",
            status=delete_status,
        )

        self.provider.on_create_repository(
            serialize_repository(repo), serialize_rpc_organization(self.organization)
        )

        assert [call.request.method for call in responses.calls] == ["POST", "DELETE"]
        repo.refresh_from_db()
        assert repo.status == ObjectStatus.DISABLED
        assert "webhook_id" not in repo.config
        assert "webhook_secret" not in repo.config

    @responses.activate
    def test_on_create_repository_discards_hook_when_repository_disabled(self) -> None:
        self._on_create_repository_discards_hook_when_repository_disabled(delete_status=204)

    @responses.activate
    def test_on_create_repository_discards_hook_when_repository_disabled_and_cleanup_fails(
        self,
    ) -> None:
        self._on_create_repository_discards_hook_when_repository_disabled(delete_status=500)

    @responses.activate
    def test_build_repository_config(self) -> None:
        project = "laurynsentry"
        repo = "helloworld"
        full_repo_name = f"{project}/{repo}"

        webhook_id = 79
        responses.add(
            responses.GET,
            f"https://bitbucket.example.com/rest/api/1.0/projects/{project}/repos/{repo}",
            json=REPO,
        )
        responses.add(
            responses.POST,
            "https://bitbucket.example.com/rest/api/1.0/projects/%s/repos/%s/webhooks"
            % (project, repo),
            json={"id": webhook_id},
            status=201,
        )

        organization = serialize_rpc_organization(self.organization)
        integration = self.integration

        data = {
            "provider": "integrations:bitbucket_server",
            "identifier": project + "/" + repo,
            "installation": integration.id,
        }
        repository_config = self.provider.get_repository_data(organization, data)
        assert repository_config == {
            "provider": "integrations:bitbucket_server",
            "repo": repo,
            "project": project,
            "identifier": project + "/" + repo,
            "name": full_repo_name,
            "installation": integration.id,
            "external_id": str(REPO["id"]),
        }

        data["identifier"] = full_repo_name
        repo_config_data = self.provider.build_repository_config(organization, data)

        assert repo_config_data == {
            "name": full_repo_name,
            "external_id": str(REPO["id"]),
            "url": "https://bitbucket.example.com/projects/laurynsentry/repos/helloworld/browse",
            "integration_id": integration.id,
            "config": {
                "name": full_repo_name,
                "project": project,
                "repo": repo,
            },
        }

    def test_repository_external_slug(self) -> None:
        repo = Repository.objects.create(
            provider="bitbucket_server",
            name="sentryuser/newsdiffs",
            organization_id=self.organization.id,
            config={"name": "sentryuser/newsdiffs"},
            integration_id=self.integration.id,
        )

        result = self.provider.repository_external_slug(repo)
        assert result == repo.name

    def test_get_repository_data_no_installation_id(self) -> None:
        with pytest.raises(IntegrationError) as e:
            self.provider.get_repository_data(serialize_rpc_organization(self.organization), {})
        assert "requires an integration id" in str(e.value)
