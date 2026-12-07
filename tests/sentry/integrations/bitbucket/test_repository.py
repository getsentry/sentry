import datetime
from collections.abc import Mapping, MutableMapping
from datetime import timezone
from functools import cached_property
from unittest.mock import MagicMock, patch

import pytest
import responses
from requests import PreparedRequest
from responses import matchers

from fixtures.bitbucket import COMMIT_DIFF_PATCH, COMPARE_COMMITS_EXAMPLE, REPO
from sentry.constants import ObjectStatus
from sentry.exceptions import InvalidIdentity
from sentry.integrations.bitbucket.repository import BitbucketRepositoryProvider
from sentry.integrations.bitbucket.webhook_config import webhook_secret_fingerprint
from sentry.integrations.services.repository.serial import serialize_repository
from sentry.models.repository import Repository
from sentry.organizations.services.organization.serial import serialize_rpc_organization
from sentry.shared_integrations.constants import ERR_UNAUTHORIZED
from sentry.shared_integrations.exceptions import IntegrationError
from sentry.silo.base import SiloMode
from sentry.testutils.cases import IntegrationRepositoryTestCase, TestCase
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.silo import assume_test_silo_mode


class BitbucketRepositoryProviderTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.base_url = "https://api.bitbucket.org"
        self.shared_secret = "234567890"
        self.subject = "connect:1234567"
        self.integration, _ = self.create_provider_integration_for(
            self.organization,
            self.user,
            provider="bitbucket",
            external_id=self.subject,
            name="MyBitBucket",
            metadata={
                "base_url": self.base_url,
                "shared_secret": self.shared_secret,
                "subject": self.subject,
            },
        )
        self.repo = Repository.objects.create(
            provider="bitbucket",
            name="sentryuser/newsdiffs",
            organization_id=self.organization.id,
            config={"name": "sentryuser/newsdiffs"},
            integration_id=self.integration.id,
        )

    @cached_property
    def provider(self) -> BitbucketRepositoryProvider:
        return BitbucketRepositoryProvider("bitbucket")

    def test_get_client(self) -> None:
        installation = self.integration.get_installation(self.repo.organization_id)
        client = installation.get_client()
        assert client.base_url == self.base_url
        assert client.shared_secret == self.shared_secret
        assert client.subject == self.subject

    @responses.activate
    def test_compare_commits(self) -> None:
        responses.add(
            responses.GET,
            "https://api.bitbucket.org/2.0/repositories/sentryuser/newsdiffs/commits/e18e4e72de0d824edfbe0d73efe34cbd0d01d301",
            body=COMPARE_COMMITS_EXAMPLE,
        )
        responses.add(
            responses.GET,
            "https://api.bitbucket.org/2.0/repositories/sentryuser/newsdiffs/diff/e18e4e72de0d824edfbe0d73efe34cbd0d01d301",
            body=COMMIT_DIFF_PATCH,
        )

        res = self.provider.compare_commits(
            self.repo, None, "e18e4e72de0d824edfbe0d73efe34cbd0d01d301"
        )

        assert res == [
            {
                "author_email": "sentryuser@getsentry.com",
                "author_name": "Sentry User",
                "message": "README.md edited online with Bitbucket",
                "id": "e18e4e72de0d824edfbe0d73efe34cbd0d01d301",
                "repository": "sentryuser/newsdiffs",
                "patch_set": [{"path": "README.md", "type": "M"}],
                "timestamp": datetime.datetime(2017, 5, 16, 23, 21, 40, tzinfo=timezone.utc),
            }
        ]

    def _on_create_repository_discards_hook_when_repository_disabled(
        self, delete_status: int
    ) -> None:
        def create(request: PreparedRequest) -> tuple[int, dict[str, str], str]:
            Repository.objects.filter(id=self.repo.id).update(status=ObjectStatus.DISABLED)
            return 201, {}, '{"uuid": "hook-uuid"}'

        responses.add_callback(
            responses.POST,
            "https://api.bitbucket.org/2.0/repositories/sentryuser/newsdiffs/hooks",
            callback=create,
        )
        responses.add(
            responses.DELETE,
            "https://api.bitbucket.org/2.0/repositories/sentryuser/newsdiffs/hooks/hook-uuid",
            status=delete_status,
        )

        self.provider.on_create_repository(
            serialize_repository(self.repo), serialize_rpc_organization(self.organization)
        )

        assert [call.request.method for call in responses.calls] == ["POST", "DELETE"]
        self.repo.refresh_from_db()
        assert self.repo.status == ObjectStatus.DISABLED
        assert "webhook_id" not in self.repo.config

    @responses.activate
    def test_on_create_repository_discards_hook_when_repository_disabled(self) -> None:
        self._on_create_repository_discards_hook_when_repository_disabled(delete_status=204)

    @responses.activate
    def test_on_create_repository_discards_hook_when_repository_disabled_and_cleanup_fails(
        self,
    ) -> None:
        self._on_create_repository_discards_hook_when_repository_disabled(delete_status=500)

    @responses.activate
    def test_on_create_repository_preserves_concurrent_changes(self) -> None:
        def create(request: PreparedRequest) -> tuple[int, dict[str, str], str]:
            Repository.objects.filter(id=self.repo.id).update(name="renamed")
            return 201, {}, '{"uuid": "hook-uuid"}'

        responses.add_callback(
            responses.POST,
            "https://api.bitbucket.org/2.0/repositories/sentryuser/newsdiffs/hooks",
            callback=create,
        )

        self.provider.on_create_repository(
            serialize_repository(self.repo), serialize_rpc_organization(self.organization)
        )

        self.repo.refresh_from_db()
        assert self.repo.name == "renamed"
        assert self.repo.config == {"name": "sentryuser/newsdiffs", "webhook_id": "hook-uuid"}

    @patch("sentry.integrations.bitbucket.repository.refresh_repository_webhook")
    def test_on_create_repository_refreshes_existing_hook_with_stale_secret(
        self, refresh: MagicMock
    ) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.integration.update(
                metadata={**self.integration.metadata, "pending_webhook_secret": "pending"}
            )
        self.repo.update(config={**self.repo.config, "webhook_id": "hook-uuid"})

        self.provider.on_create_repository(
            serialize_repository(self.repo), serialize_rpc_organization(self.organization)
        )

        refresh.assert_called_once()
        assert refresh.call_args.args[0].id == self.integration.id
        assert refresh.call_args.args[1:] == (self.organization.id, self.repo.id)

    @patch("sentry.integrations.bitbucket.repository.refresh_repository_webhook")
    def test_on_create_repository_skips_existing_hook_with_current_secret(
        self, refresh: MagicMock
    ) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.integration.update(
                metadata={**self.integration.metadata, "webhook_secret": "current"}
            )
        self.repo.update(
            config={
                **self.repo.config,
                "webhook_id": "hook-uuid",
                "webhook_secret_fingerprint": webhook_secret_fingerprint("current"),
            }
        )

        self.provider.on_create_repository(
            serialize_repository(self.repo), serialize_rpc_organization(self.organization)
        )

        refresh.assert_not_called()

    @responses.activate
    def test_on_create_repository_uses_pending_secret(self) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.integration.update(
                metadata={**self.integration.metadata, "pending_webhook_secret": "pending"}
            )
        responses.add(
            responses.POST,
            "https://api.bitbucket.org/2.0/repositories/sentryuser/newsdiffs/hooks",
            json={"uuid": "hook-uuid"},
            status=201,
            match=[
                responses.matchers.json_params_matcher({"secret": "pending"}, strict_match=False)
            ],
        )

        self.provider.on_create_repository(
            serialize_repository(self.repo), serialize_rpc_organization(self.organization)
        )

        self.repo.refresh_from_db()
        assert self.repo.config == {
            "name": "sentryuser/newsdiffs",
            "webhook_id": "hook-uuid",
            "webhook_secret_fingerprint": webhook_secret_fingerprint("pending"),
        }

    @responses.activate
    def test_build_repository_config(self) -> None:
        full_repo_name = "laurynsentry/helloworld"
        webhook_id = "web-hook-id"

        organization = self.create_organization()

        responses.add(
            responses.GET,
            "https://api.bitbucket.org/2.0/repositories/%s" % full_repo_name,
            json=REPO,
        )
        expected_post_payload = {
            "active": True,
            "description": "sentry-bitbucket-repo-hook",
            "events": ["repo:push", "pullrequest:fulfilled"],
            "secret": "supersecret",
            "url": f"http://testserver/extensions/bitbucket/organizations/{organization.id}/webhook/",
        }
        responses.add(
            responses.POST,
            "https://api.bitbucket.org/2.0/repositories/%s/hooks" % full_repo_name,
            json={"uuid": webhook_id},
            status=201,
            match=[responses.matchers.json_params_matcher(expected_post_payload)],
        )

        with assume_test_silo_mode(SiloMode.CONTROL):
            integration = self.create_provider_integration(
                provider="bitbucket",
                external_id="bitbucket_external_id",
                name="Hello world",
                metadata={
                    "base_url": "https://api.bitbucket.org",
                    "shared_secret": "23456789",
                    "webhook_secret": "supersecret",
                },
            )
            integration.add_organization(organization)
        data: MutableMapping[str, object] = {
            "provider": "integrations:bitbucket",
            "identifier": full_repo_name,
            "installation": integration.id,
        }
        rpc_organization = serialize_rpc_organization(organization)
        data = self.provider.get_repository_data(organization, data)
        assert data == {
            "provider": "integrations:bitbucket",
            "identifier": full_repo_name,
            "installation": integration.id,
            "external_id": REPO["uuid"],
            "name": full_repo_name,
        }
        repository_config = self.provider.build_repository_config(rpc_organization, data)

        assert repository_config == {
            "name": full_repo_name,
            "external_id": REPO["uuid"],
            "url": "https://bitbucket.org/laurynsentry/helloworld",
            "integration_id": integration.id,
            "config": {"name": full_repo_name},
        }

    def test_repository_external_slug(self) -> None:
        result = self.provider.repository_external_slug(self.repo)
        assert result == self.repo.name

    def test_get_repository_data_no_installation_id(self) -> None:
        with pytest.raises(IntegrationError) as e:
            self.provider.get_repository_data(self.organization, {})
        assert "requires an integration id" in str(e.value)

    def add_commits_response(self, sha: str, commits: list[str], pagelen: int | None) -> None:
        params = {} if pagelen is None else {"pagelen": str(pagelen)}
        responses.add(
            responses.GET,
            f"{self.api_url}/commits/{sha}",
            match=[matchers.query_param_matcher(params)],
            json={
                "values": [
                    {
                        "hash": commit,
                        "author": {"raw": "Sentry User <sentryuser@getsentry.com>"},
                        "date": "2017-05-16T23:21:40+00:00",
                        "message": f"Commit {commit}",
                    }
                    for commit in commits
                ]
            },
        )

    def add_changes_responses(self, sha: str, files: list[dict[str, object]]) -> None:
        responses.add(responses.GET, f"{self.api_url}/diffstat/{sha}", json={"values": files})
        responses.add(responses.GET, f"{self.api_url}/diff/{sha}", body=COMMIT_DIFF_PATCH)

    def commit_data(self, sha: str, patch_set: list[dict[str, str]]) -> dict[str, object]:
        return {
            "id": sha,
            "repository": "sentryuser/newsdiffs",
            "author_email": "sentryuser@getsentry.com",
            "author_name": "Sentry User",
            "message": f"Commit {sha}",
            "timestamp": datetime.datetime(2017, 5, 16, 23, 21, 40, tzinfo=timezone.utc),
            "patch_set": patch_set,
        }

    @cached_property
    def api_url(self) -> str:
        return f"{self.base_url}/2.0/repositories/sentryuser/newsdiffs"

    @responses.activate
    def test_compare_commits_range(self) -> None:
        self.add_commits_response("c3", ["c3", "c2", "c1"], pagelen=None)
        responses.add(responses.GET, f"{self.api_url}/diff/c3", body=COMMIT_DIFF_PATCH)

        res = self.provider.compare_commits(self.repo, "c2", "c3")

        assert res == [self.commit_data("c3", [{"path": "README.md", "type": "M"}])]

    @with_feature("organizations:scm-platform-bitbucket")
    @responses.activate
    def test_compare_commits_with_scm_recent(self) -> None:
        self.add_commits_response("c2", ["c2", "c1"], pagelen=10)
        self.add_changes_responses(
            "c2",
            [
                {
                    "status": "modified",
                    "old": {"path": "README.md"},
                    "new": {"path": "README.md"},
                    "lines_added": 1,
                    "lines_removed": 1,
                },
                {
                    "status": "renamed",
                    "old": {"path": "a.py"},
                    "new": {"path": "b.py"},
                    "lines_added": 0,
                    "lines_removed": 0,
                },
            ],
        )
        self.add_changes_responses(
            "c1",
            [
                {
                    "status": "added",
                    "old": None,
                    "new": {"path": "new.py"},
                    "lines_added": 3,
                    "lines_removed": 0,
                },
                {
                    "status": "removed",
                    "old": {"path": "old.py"},
                    "new": None,
                    "lines_added": 0,
                    "lines_removed": 3,
                },
            ],
        )

        res = self.provider.compare_commits(self.repo, None, "c2")

        assert res == [
            self.commit_data(
                "c2", [{"path": "README.md", "type": "M"}, {"path": "b.py", "type": "M"}]
            ),
            self.commit_data(
                "c1", [{"path": "new.py", "type": "A"}, {"path": "old.py", "type": "D"}]
            ),
        ]

    @with_feature("organizations:scm-platform-bitbucket")
    @responses.activate
    def test_compare_commits_with_scm_range(self) -> None:
        self.add_commits_response("c3", ["c3", "c2", "c1"], pagelen=90)
        self.add_changes_responses("c3", [])

        res = self.provider.compare_commits(self.repo, "c2", "c3")

        assert res == [self.commit_data("c3", [])]

    @with_feature("organizations:scm-platform-bitbucket")
    @responses.activate
    def test_compare_commits_with_scm_unauthorized(self) -> None:
        responses.add(responses.GET, f"{self.api_url}/commits/c3", status=401, json={})

        with pytest.raises(InvalidIdentity, match=ERR_UNAUTHORIZED):
            self.provider.compare_commits(self.repo, "c2", "c3")

    @with_feature("organizations:scm-platform-bitbucket")
    @responses.activate
    def test_compare_commits_with_scm_rate_limited(self) -> None:
        responses.add(
            responses.GET,
            f"{self.api_url}/commits/c3",
            status=429,
            json={"error": {"message": "Rate limit exceeded"}},
        )

        with pytest.raises(IntegrationError) as e:
            self.provider.compare_commits(self.repo, "c2", "c3")
        assert str(e.value) == "Error Communicating with Bitbucket (HTTP 429): Rate limit exceeded"

    @with_feature("organizations:scm-platform-bitbucket")
    @responses.activate
    def test_compare_commits_with_scm_not_found(self) -> None:
        responses.add(
            responses.GET,
            f"{self.api_url}/commits/c3",
            status=404,
            json={"error": {"message": "Commit not found"}},
        )

        with pytest.raises(IntegrationError) as e:
            self.provider.compare_commits(self.repo, "c2", "c3")
        assert str(e.value) == "Error Communicating with Bitbucket (HTTP 404): Commit not found"


class BitbucketCreateRepositoryTestCase(IntegrationRepositoryTestCase):
    provider_name = "integrations:bitbucket"

    def setUp(self) -> None:
        super().setUp()
        self.base_url = "https://api.bitbucket.org"
        self.shared_secret = "234567890"
        self.subject = "connect:1234567"
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.integration = self.create_provider_integration(
                provider="bitbucket",
                external_id=self.subject,
                name="MyBitBucket",
                metadata={
                    "base_url": self.base_url,
                    "shared_secret": self.shared_secret,
                    "subject": self.subject,
                },
            )
            self.integration.get_provider().setup()
            self.integration.add_organization(self.organization, self.user)
        self.repo = Repository.objects.create(
            provider="bitbucket",
            name="sentryuser/newsdiffs",
            organization_id=self.organization.id,
            config={"name": "sentryuser/newsdiffs"},
            integration_id=self.integration.id,
        )
        self.default_repository_config = {"full_name": "getsentry/example-repo", "id": "123"}

    def add_create_repository_responses(self, repository_config: Mapping[str, object]) -> None:
        responses.add(
            responses.GET,
            f"{self.base_url}/2.0/repositories/{self.repo.name}",
            json=repository_config,
        )
        responses.add(
            responses.POST,
            f"{self.base_url}/2.0/repositories/{self.repo.name}/hooks",
            json={"uuid": "99"},
        )

    def test_create_repository_data_no_installation_id(self) -> None:
        response = self.create_repository(self.default_repository_config, None)
        assert response.status_code == 400
        self.assert_error_message(response, "validation", "requires an integration id")

    def test_create_repository_data_integration_does_not_exist(self) -> None:
        integration_id = self.integration.id
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.integration.delete()

        response = self.create_repository(self.default_repository_config, integration_id)
        assert response.status_code == 404
        self.assert_error_message(
            response, "not found", "Integration matching query does not exist."
        )
