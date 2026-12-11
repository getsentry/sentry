import datetime
from collections.abc import Mapping, MutableMapping
from datetime import timezone
from functools import cached_property

import pytest
import responses
from requests import PreparedRequest
from responses import matchers

from fixtures.bitbucket import COMMIT_DIFF_PATCH, COMPARE_COMMITS_EXAMPLE, REPO
from sentry.constants import ObjectStatus
from sentry.exceptions import InvalidIdentity
from sentry.integrations.bitbucket.client import BitbucketConnectAuth
from sentry.integrations.bitbucket.repository import BitbucketRepositoryProvider
from sentry.integrations.services.repository.serial import serialize_repository
from sentry.models.repository import Repository
from sentry.organizations.services.organization.serial import serialize_rpc_organization
from sentry.shared_integrations.constants import ERR_UNAUTHORIZED
from sentry.shared_integrations.exceptions import (
    ApiError,
    IntegrationConfigurationError,
    IntegrationError,
)
from sentry.silo.base import SiloMode
from sentry.testutils.cases import IntegrationRepositoryTestCase, TestCase
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.silo import assume_test_silo_mode, cell_silo_test
from sentry.utils import json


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
        assert isinstance(client.auth, BitbucketConnectAuth)
        assert client.auth.shared_secret == self.shared_secret
        assert client.auth.client_key == self.subject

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
            return 201, {}, json.dumps(self.hook("hook-uuid"))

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

    @with_feature("organizations:scm-platform-bitbucket")
    @responses.activate
    def test_on_create_repository_with_scm_discards_hook_when_repository_disabled(self) -> None:
        self._on_create_repository_discards_hook_when_repository_disabled(delete_status=204)

    @with_feature("organizations:scm-platform-bitbucket")
    @responses.activate
    def test_on_create_repository_with_scm_discards_hook_when_cleanup_fails(self) -> None:
        self._on_create_repository_discards_hook_when_repository_disabled(delete_status=500)

    def hook(self, uuid: str) -> dict[str, object]:
        return {
            "uuid": uuid,
            "url": f"http://testserver/extensions/bitbucket/organizations/{self.organization.id}/webhook/",
            "events": ["pullrequest:fulfilled", "repo:push"],
            "active": True,
        }

    @with_feature("organizations:scm-platform-bitbucket")
    @responses.activate
    def test_on_create_repository_with_scm(self) -> None:
        responses.add(
            responses.POST,
            self.hooks_url,
            json=self.hook("{hook-uuid}"),
            status=201,
            match=[
                matchers.json_params_matcher(
                    {
                        "description": "sentry-bitbucket-repo-hook",
                        "url": f"http://testserver/extensions/bitbucket/organizations/{self.organization.id}/webhook/",
                        "active": True,
                        "secret": "",
                        "events": ["repo:push", "pullrequest:fulfilled"],
                    }
                )
            ],
        )

        self.provider.on_create_repository(
            serialize_repository(self.repo), serialize_rpc_organization(self.organization)
        )

        self.repo.refresh_from_db()
        assert self.repo.config == {"name": "sentryuser/newsdiffs", "webhook_id": "{hook-uuid}"}

    @with_feature("organizations:scm-platform-bitbucket")
    @responses.activate
    def test_on_create_repository_with_scm_unauthorized(self) -> None:
        responses.add(responses.POST, self.hooks_url, status=401, json={})

        with pytest.raises(InvalidIdentity):
            self.provider.on_create_repository(
                serialize_repository(self.repo), serialize_rpc_organization(self.organization)
            )

        self.repo.refresh_from_db()
        assert "webhook_id" not in self.repo.config

    @with_feature("organizations:scm-platform-bitbucket")
    @responses.activate
    def test_on_create_repository_with_scm_error(self) -> None:
        responses.add(responses.POST, self.hooks_url, status=403, json={})

        with pytest.raises(IntegrationError):
            self.provider.on_create_repository(
                serialize_repository(self.repo), serialize_rpc_organization(self.organization)
            )

    def _on_delete_repository_with_scm(self, status: int) -> None:
        self.repo.update(
            config={**self.repo.config, "webhook_id": "{hook-uuid}"},
            status=ObjectStatus.PENDING_DELETION,
        )
        responses.add(responses.DELETE, f"{self.hooks_url}/%7Bhook-uuid%7D", status=status)

        self.provider.on_delete_repository(self.repo)

    @with_feature("organizations:scm-platform-bitbucket")
    @responses.activate
    def test_on_delete_repository_with_scm(self) -> None:
        self._on_delete_repository_with_scm(204)
        assert len(responses.calls) == 1

    @with_feature("organizations:scm-platform-bitbucket")
    @responses.activate
    def test_on_delete_repository_with_scm_missing_hook(self) -> None:
        self._on_delete_repository_with_scm(404)

    @with_feature("organizations:scm-platform-bitbucket")
    @responses.activate
    def test_on_delete_repository_with_scm_error(self) -> None:
        with pytest.raises(ApiError) as e:
            self._on_delete_repository_with_scm(500)
        assert e.value.code == 500

    @responses.activate
    def test_on_delete_repository_without_webhook(self) -> None:
        self.repo.update(status=ObjectStatus.PENDING_DELETION)

        self.provider.on_delete_repository(self.repo)

        assert len(responses.calls) == 0

    @cached_property
    def hooks_url(self) -> str:
        return f"{self.base_url}/2.0/repositories/sentryuser/newsdiffs/hooks"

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

    def _use_forge(self) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.integration.update(
                metadata={
                    "forge": {
                        "api_base_url": "https://api.atlassian.com/ex/bitbucket/cloud-id",
                        "system_token": "system-token",
                    }
                }
            )

    @responses.activate
    def test_on_create_repository_skips_hook_for_forge(self) -> None:
        self._use_forge()

        self.provider.on_create_repository(
            serialize_repository(self.repo), serialize_rpc_organization(self.organization)
        )

        assert len(responses.calls) == 0
        self.repo.refresh_from_db()
        assert "webhook_id" not in self.repo.config

    @responses.activate
    def test_on_delete_repository_skips_hook_for_forge(self) -> None:
        self._use_forge()

        self.provider.on_delete_repository(self.repo)

        assert len(responses.calls) == 0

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
        with pytest.raises(IntegrationConfigurationError) as e:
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

    def add_diff_response(self, sha: str, diff: bytes) -> None:
        responses.add(responses.GET, f"{self.api_url}/diff/{sha}", body=diff)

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
        self.add_diff_response(
            "c2",
            COMMIT_DIFF_PATCH
            + b"""
diff --git a/a.py b/b.py
similarity index 100%
rename from a.py
rename to b.py
""",
        )
        self.add_diff_response(
            "c1",
            b"""diff --git a/new.py b/new.py
new file mode 100644
index 0000000..1111111
--- /dev/null
+++ b/new.py
@@ -0,0 +1 @@
+print("new")
diff --git a/old.py b/old.py
deleted file mode 100644
index 2222222..0000000
--- a/old.py
+++ /dev/null
@@ -1 +0,0 @@
-print("old")
""",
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
        self.add_diff_response("c3", b"")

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
        assert isinstance(e.value.__context__, ApiError)
        assert e.value.__context__.code == 429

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
        assert isinstance(e.value.__context__, ApiError)
        assert e.value.__context__.code == 404


WORKSPACE_UUID = "{c0ffee00-0000-0000-0000-000000000000}"


@cell_silo_test
@with_feature("organizations:scm-platform-bitbucket")
class BitbucketRepositoryProviderScmTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.integration, _ = self.create_provider_integration_for(
            self.organization,
            self.user,
            provider="bitbucket",
            external_id="connect:1234567",
            name="sentryuser",
            metadata={
                "base_url": "https://api.bitbucket.org",
                "shared_secret": "234567890",
                "uuid": WORKSPACE_UUID,
            },
        )
        self.provider = BitbucketRepositoryProvider("bitbucket")
        self.config = {"installation": self.integration.id, "identifier": "sentryuser/newsdiffs"}

    def add_repo_response(self, workspace_uuid: str = WORKSPACE_UUID) -> None:
        responses.add(
            responses.GET,
            "https://api.bitbucket.org/2.0/repositories/sentryuser/newsdiffs",
            json={
                "uuid": "{a1b2c3d4-0000-0000-0000-000000000000}",
                "full_name": "sentryuser/newsdiffs",
                "mainbranch": {"name": "main"},
                "is_private": True,
                "size": 1000,
                "description": "",
                "workspace": {"slug": "sentryuser", "uuid": workspace_uuid},
            },
        )

    @responses.activate
    def test_get_repository_data(self) -> None:
        self.add_repo_response()

        config = self.provider.get_repository_data(self.organization, dict(self.config))

        assert config == {
            **self.config,
            "external_id": "{a1b2c3d4-0000-0000-0000-000000000000}",
            "name": "sentryuser/newsdiffs",
        }

    @responses.activate
    def test_get_repository_data_from_another_workspace(self) -> None:
        self.add_repo_response(workspace_uuid="{0ther000-0000-0000-0000-000000000000}")

        with pytest.raises(IntegrationError):
            self.provider.get_repository_data(self.organization, dict(self.config))

    @responses.activate
    def test_get_repository_data_unauthorized(self) -> None:
        responses.add(
            responses.GET,
            "https://api.bitbucket.org/2.0/repositories/sentryuser/newsdiffs",
            status=401,
            json={"type": "error", "error": {"message": "Unauthorized"}},
        )

        with pytest.raises(InvalidIdentity):
            self.provider.get_repository_data(self.organization, dict(self.config))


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
