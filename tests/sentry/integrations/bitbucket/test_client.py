import jwt
import pytest
import requests
import responses
from requests import Request

from sentry.constants import ObjectStatus
from sentry.integrations.atlassian_forge.client import ForgeTokenAuth
from sentry.integrations.bitbucket.client import BitbucketApiClient, BitbucketAPIPath
from sentry.integrations.bitbucket.integration import BitbucketIntegration
from sentry.integrations.services.repository.serial import serialize_repository
from sentry.integrations.utils.atlassian_connect import get_query_hash
from sentry.models.repository import Repository
from sentry.shared_integrations.exceptions import (
    ApiError,
    ApiForbiddenError,
    ApiHostError,
    ApiRateLimitedError,
)
from sentry.shared_integrations.response.base import BaseApiResponse
from sentry.silo.base import SiloMode
from sentry.testutils.cases import BaseTestCase, TestCase
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.helpers.options import override_options
from sentry.testutils.silo import assume_test_silo_mode, cell_silo_test, control_silo_test

control_address = "http://controlserver"
secret = "hush-hush-im-invisible"

BITBUCKET_CODEOWNERS = {
    "filepath": ".bitbucket/CODEOWNERS",
    "html_url": "https://bitbucket.org/sentryuser/newsdiffs/src/master/.bitbucket/CODEOWNERS",
    "raw": "docs/* @jianyuan @getsentry/ecosystem\n* @jianyuan\n",
}


@control_silo_test
class BitbucketApiClientTest(TestCase, BaseTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.integration = self.create_integration(
            organization=self.organization,
            external_id="connection:123",
            provider="bitbucket",
            metadata={
                "public_key": "public-key",
                "base_url": "https://api.bitbucket.org",
                "shared_secret": "a-big-secret",
                "domain_name": "bitbucket.org/test-org",
                "icon": "https://bitbucket.org/account/test-org/avatar/",
                "scopes": ["issue:write", "pullrequest", "webhook", "repository"],
                "uuid": "u-u-i-d",
                "type": "team",
            },
        )
        install = self.integration.get_installation(self.organization.id)
        assert isinstance(install, BitbucketIntegration)
        self.install = install
        self.bitbucket_client: BitbucketApiClient = self.install.get_client()

    @freeze_time("2023-01-01 01:01:01")
    @override_options({"system.url-prefix": "https://sentry.example.com:9000/sentry/"})
    def test_finalize_request(self) -> None:
        method = "GET"
        username = self.integration.metadata["uuid"]
        path = BitbucketAPIPath.repositories.format(username=username)
        params = {"q": 'name~"fuzzy-repo-name"'}
        prepared_request = Request(
            method=method, url=f"{self.bitbucket_client.base_url}{path}", params=params
        ).prepare()
        self.bitbucket_client.finalize_request(prepared_request=prepared_request)

        # Extract JWT from Authorization header
        auth_header = prepared_request.headers["Authorization"]
        assert auth_header.startswith("JWT ")
        actual_jwt = auth_header.split(" ", 1)[1]

        decoded_jwt = jwt.decode(
            actual_jwt,
            key=self.integration.metadata["shared_secret"],
            algorithms=["HS256"],
        )
        descriptor = self.client.get("/extensions/bitbucket/descriptor/")
        assert descriptor.status_code == 200
        assert descriptor.json()["key"] == decoded_jwt["iss"]
        assert decoded_jwt == {
            "exp": 1672535161,
            "iat": 1672534861,
            "iss": "sentry.example.com.bitbucket",
            "qsh": get_query_hash(uri=path, method=method, query_params=params),
            "sub": self.integration.external_id,
        }


class BitbucketFileTestCase(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.integration = self.create_integration(
            organization=self.organization,
            external_id="connection:123",
            provider="bitbucket",
            metadata={"shared_secret": "a-big-secret", "uuid": "u-u-i-d"},
        )
        install = self.integration.get_installation(self.organization.id)
        assert isinstance(install, BitbucketIntegration)
        self.install = install
        self.bitbucket_client = install.get_client()
        self.repo = self.create_repo(
            project=self.project,
            provider="integrations:bitbucket",
            name="sentryuser/newsdiffs",
            integration_id=self.integration.id,
        )

    def src_url(self, path: str, ref: str = "master") -> str:
        return f"https://api.bitbucket.org/2.0/repositories/sentryuser/newsdiffs/src/{ref}/{path}"


@cell_silo_test
class BitbucketApiClientFileTest(BitbucketFileTestCase):
    @responses.activate
    def test_check_file(self) -> None:
        path = "src/sentry/integrations/bitbucket/client.py"
        version = "master"
        url = f"https://api.bitbucket.org/2.0/repositories/{self.repo.name}/src/{version}/{path}"

        responses.add(
            method=responses.HEAD,
            url=url,
            json={"text": 200},
        )

        resp = self.bitbucket_client.check_file(self.repo, path, version)
        assert isinstance(resp, BaseApiResponse)
        assert resp.status_code == 200

    @responses.activate
    def test_check_no_file(self) -> None:
        path = "src/santry/integrations/bitbucket/client.py"
        version = "master"
        url = f"https://api.bitbucket.org/2.0/repositories/{self.repo.name}/src/{version}/{path}"

        responses.add(method=responses.HEAD, url=url, status=404)

        with pytest.raises(ApiError):
            self.bitbucket_client.check_file(self.repo, path, version)

    @responses.activate
    def test_get_stacktrace_link(self) -> None:
        path = "/src/sentry/integrations/bitbucket/client.py"
        version = "master"
        url = f"https://api.bitbucket.org/2.0/repositories/{self.repo.name}/src/{version}/{path.lstrip('/')}"

        responses.add(
            method=responses.HEAD,
            url=url,
            json={"text": 200},
        )

        source_url = self.install.get_stacktrace_link(self.repo, path, "master", version)
        assert (
            source_url
            == "https://bitbucket.org/sentryuser/newsdiffs/src/master/src/sentry/integrations/bitbucket/client.py"
        )

    @responses.activate
    def test_get_codeowner_file(self) -> None:
        self.config = self.create_code_mapping(
            repo=self.repo,
            project=self.project,
        )

        path = ".bitbucket/CODEOWNERS"
        url = f"https://api.bitbucket.org/2.0/repositories/{self.config.project_repository.repository.name}/src/{self.config.default_branch}/{path}"

        responses.add(
            method=responses.HEAD,
            url=url,
            json={"text": 200},
        )
        responses.add(
            method=responses.GET,
            url=url,
            content_type="text/plain",
            body=BITBUCKET_CODEOWNERS["raw"],
        )

        result = self.install.get_codeowner_file(
            self.config.project_repository.repository, ref=self.config.default_branch
        )
        assert result == BITBUCKET_CODEOWNERS


@cell_silo_test
@with_feature("organizations:scm-platform-bitbucket")
class BitbucketApiClientScmFileTest(BitbucketFileTestCase):
    @responses.activate
    def test_get_stacktrace_link(self) -> None:
        responses.add(responses.HEAD, self.src_url("src/app.py"), content_type="text/plain")

        for _ in range(2):
            source_url = self.install.get_stacktrace_link(
                self.repo, "/src/app.py", "main", "master"
            )
            assert source_url == "https://bitbucket.org/sentryuser/newsdiffs/src/master/src/app.py"
        # The second link comes from the cache.
        assert len(responses.calls) == 1

    @responses.activate
    def test_get_stacktrace_link_falls_back_to_default_branch(self) -> None:
        responses.add(responses.HEAD, self.src_url("src/app.py", "abc123"), status=404)
        responses.add(responses.HEAD, self.src_url("src/app.py", "main"), content_type="text/plain")

        source_url = self.install.get_stacktrace_link(self.repo, "src/app.py", "main", "abc123")

        assert source_url == "https://bitbucket.org/sentryuser/newsdiffs/src/main/src/app.py"

    @responses.activate
    def test_get_stacktrace_link_directory(self) -> None:
        responses.add(responses.HEAD, self.src_url("src"), content_type="application/json")

        assert self.install.get_stacktrace_link(self.repo, "src", "master", None) is None

    @responses.activate
    def test_check_file_unauthorized(self) -> None:
        responses.add(responses.HEAD, self.src_url("src/app.py"), status=401)

        assert self.install.check_file(self.repo, "src/app.py", "master") is None

    @responses.activate
    def test_get_stacktrace_link_forbidden(self) -> None:
        responses.add(responses.HEAD, self.src_url("src/app.py"), status=403)

        with pytest.raises(ApiForbiddenError):
            self.install.get_stacktrace_link(self.repo, "src/app.py", "master", None)

    @responses.activate
    def test_check_file_unreachable(self) -> None:
        responses.add(
            responses.HEAD, self.src_url("src/app.py"), body=requests.ConnectionError("down")
        )

        with pytest.raises(ApiHostError):
            self.install.check_file(self.repo, "src/app.py", "master")

    def test_check_file_dot_segment(self) -> None:
        assert self.install.check_file(self.repo, "src/../../other/repo/app.py", "master") is None

    def test_check_file_without_version(self) -> None:
        assert self.bitbucket_client.check_file(self.repo, "src/app.py", None) is None

    @responses.activate
    def test_get_codeowner_file(self) -> None:
        url = self.src_url(".bitbucket/CODEOWNERS")
        responses.add(responses.HEAD, url, content_type="text/plain")
        responses.add(
            responses.GET, url, content_type="text/plain", body=BITBUCKET_CODEOWNERS["raw"]
        )

        assert self.install.get_codeowner_file(self.repo, ref="master") == BITBUCKET_CODEOWNERS

    @responses.activate
    def test_get_file_not_found(self) -> None:
        responses.add(responses.GET, self.src_url("src/app.py"), status=404)

        with pytest.raises(ApiError) as e:
            self.bitbucket_client.get_file(self.repo, "src/app.py", "master")
        assert e.value.code == 404

    @responses.activate
    def test_get_file_directory(self) -> None:
        responses.add(responses.GET, self.src_url("src"), json={"values": []})

        with pytest.raises(ApiError) as e:
            self.bitbucket_client.get_file(self.repo, "src", "master")
        assert e.value.code == 404

    @responses.activate
    def test_get_file_rate_limited(self) -> None:
        responses.add(responses.GET, self.src_url("src/app.py"), status=429)

        with pytest.raises(ApiRateLimitedError):
            self.bitbucket_client.get_file(self.repo, "src/app.py", "master")

    @responses.activate
    def test_get_file_cached(self) -> None:
        responses.add(
            responses.GET,
            self.src_url("src/app.py"),
            content_type="text/plain",
            body="print('héllo')\n".encode(),
        )

        for _ in range(2):
            content = self.bitbucket_client.get_file(self.repo, "src/app.py", "master")
            assert content == "print('héllo')\n"
        assert len(responses.calls) == 1

    @responses.activate
    def test_check_file_cache_is_per_repository(self) -> None:
        other_org = self.create_organization()
        other_integration = self.create_integration(
            organization=other_org,
            external_id="connection:456",
            provider="bitbucket",
            metadata={"shared_secret": "another-secret", "uuid": "u-u-i-d-2"},
        )
        other_install = other_integration.get_installation(other_org.id)
        assert isinstance(other_install, BitbucketIntegration)
        other_repo = self.create_repo(
            project=self.create_project(organization=other_org),
            provider="integrations:bitbucket",
            name="sentryuser/newsdiffs",
            integration_id=other_integration.id,
        )
        responses.add(responses.HEAD, self.src_url("src/app.py"), content_type="text/plain")
        responses.add(responses.HEAD, self.src_url("src/app.py"), status=404)

        assert self.install.check_file(self.repo, "src/app.py", "master")
        assert other_install.check_file(other_repo, "src/app.py", "master") is None

    @responses.activate
    def test_check_file_branch_with_slash(self) -> None:
        responses.add(
            responses.GET,
            "https://api.bitbucket.org/2.0/repositories/sentryuser/newsdiffs/commits/feature/x",
            json={"values": [{"hash": "abc123"}]},
        )
        responses.add(
            responses.HEAD, self.src_url("src/app.py", "abc123"), content_type="text/plain"
        )

        source_url = self.install.check_file(self.repo, "src/app.py", "feature/x")

        assert source_url == "https://bitbucket.org/sentryuser/newsdiffs/src/feature/x/src/app.py"

    def test_inactive_repository_is_not_found(self) -> None:
        self.repo.update(status=ObjectStatus.DISABLED)

        assert self.install.check_file(self.repo, "src/app.py", "master") is None
        with pytest.raises(ApiError) as e:
            self.bitbucket_client.get_file(self.repo, "src/app.py", "master")
        assert e.value.code == 404

    def test_missing_repository_is_not_found(self) -> None:
        Repository.objects.filter(id=self.repo.id).delete()

        assert self.install.check_file(self.repo, "src/app.py", "master") is None
        with pytest.raises(ApiError) as e:
            self.bitbucket_client.get_file(self.repo, "src/app.py", "master")
        assert e.value.code == 404


def test_timeout_defaults_to_the_client_timeout() -> None:
    assert BitbucketApiClient(ForgeTokenAuth("token")).timeout == BitbucketApiClient.timeout


def test_timeout_can_be_shortened() -> None:
    assert BitbucketApiClient(ForgeTokenAuth("token"), timeout=10).timeout == 10


WORKSPACE_UUID = "{b7ea02c9-0871-4858-a2a6-a190d7de977c}"


@control_silo_test
class BitbucketForgeClientTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.integration = self.create_integration(
            organization=self.organization,
            external_id=WORKSPACE_UUID,
            provider="bitbucket",
            name="acme",
            metadata={
                "domain_name": "bitbucket.org/acme",
                "uuid": WORKSPACE_UUID,
                "type": "team",
                "forge": {
                    "installation_id": "ari:cloud:ecosystem::installation/abc",
                    "api_base_url": "https://api.bitbucket.org",
                    "system_token": "forge-system-token",
                    "system_token_expires_at": 2000000000,
                },
            },
        )
        install = self.integration.get_installation(self.organization.id)
        assert isinstance(install, BitbucketIntegration)
        self.install = install

    def test_forge_integrations_sign_with_the_system_token(self) -> None:
        client = self.install.get_client()
        assert isinstance(client.auth, ForgeTokenAuth)
        assert client.auth.token == "forge-system-token"
        assert client.base_url == "https://api.bitbucket.org"

    @responses.activate
    def test_lists_repositories_with_the_system_token(self) -> None:
        responses.add(
            responses.GET,
            f"https://api.bitbucket.org/2.0/repositories/{WORKSPACE_UUID}",
            json={
                "values": [{"uuid": "{repo-1}", "full_name": "acme/api"}],
                "next": f"https://api.bitbucket.org/2.0/repositories/{WORKSPACE_UUID}?page=2",
            },
        )
        responses.add(
            responses.GET,
            f"https://api.bitbucket.org/2.0/repositories/{WORKSPACE_UUID}?page=2",
            json={"values": [{"uuid": "{repo-2}", "full_name": "acme/web"}]},
        )

        assert self.install.get_repositories() == [
            {"identifier": "acme/api", "name": "acme/api", "external_id": "{repo-1}"},
            {"identifier": "acme/web", "name": "acme/web", "external_id": "{repo-2}"},
        ]
        assert len(responses.calls) == 2
        for call in responses.calls:
            assert call.request.headers["Authorization"] == "Bearer forge-system-token"

    @responses.activate
    def test_checks_repository_access_without_reading_webhooks(self) -> None:
        with assume_test_silo_mode(SiloMode.CELL):
            repo = self.create_repo(
                project=self.project,
                provider="integrations:bitbucket",
                integration_id=self.integration.id,
            )
            repo.update(config={"name": "acme/api"})
            rpc_repo = serialize_repository(repo)
        responses.add(
            responses.GET,
            "https://api.bitbucket.org/2.0/repositories/acme/api",
            json={"full_name": "acme/api"},
        )

        assert self.install.has_repo_access(rpc_repo)
