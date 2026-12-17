from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch
from urllib.parse import quote

import pytest
import responses
from django.urls import reverse

from sentry.constants import ObjectStatus
from sentry.integrations.bitbucket.client import BitbucketApiClient
from sentry.integrations.bitbucket.integration import (
    BitbucketIntegration,
    BitbucketIntegrationProvider,
)
from sentry.integrations.models.integration import Integration
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.integrations.pipeline import IntegrationPipeline
from sentry.integrations.services.integration.model import RpcIntegration
from sentry.integrations.services.repository.model import RpcRepository
from sentry.integrations.tasks.migrate_repo import migrate_repo
from sentry.integrations.utils.atlassian_connect import AtlassianConnectValidationError
from sentry.models.repository import Repository
from sentry.shared_integrations.exceptions import (
    ApiPaginationTruncated,
    ApiUnauthorized,
)
from sentry.silo.base import SiloMode
from sentry.testutils.cases import APITestCase
from sentry.testutils.silo import assume_test_silo_mode, control_silo_test

WORKSPACE_UUID = "{b7ea02c9-0871-4858-a2a6-a190d7de977c}"

REPOSITORY_LIST_FIELDS = (
    "next,values.uuid,values.full_name,values.mainbranch.name,values.is_private,values.size,"
    "values.description"
)


def bitbucket_repo(full_name: str, uuid: str) -> dict[str, Any]:
    return {
        "uuid": uuid,
        "full_name": full_name,
        "mainbranch": {"name": "main"},
        "is_private": True,
        "size": 1000,
        "description": "",
    }


@control_silo_test
class BitbucketIntegrationTest(APITestCase):
    provider = BitbucketIntegrationProvider

    def setUp(self) -> None:
        self.base_url = "https://api.bitbucket.org"
        self.shared_secret = "234567890"
        self.subject = "connect:1234567"
        self.integration = self.create_provider_integration(
            provider=self.provider.key,
            external_id=self.subject,
            name="sentryuser",
            metadata={
                "base_url": self.base_url,
                "domain_name": "bitbucket.org/Test-Organization",
                "shared_secret": self.shared_secret,
                "subject": self.subject,
            },
        )
        self.login_as(self.user)
        self.integration.add_organization(self.organization, self.user)

    def add_repo_pages(self, pages: dict[int, list[str]]) -> None:
        """Add sorted repo pages of one repo each, where `pages` maps a page number to its repo."""
        patcher = patch("scm.providers.bitbucket.provider.MAX_PAGE_SIZE", 1)
        patcher.start()
        self.addCleanup(patcher.stop)
        base_url = "https://api.bitbucket.org/2.0/repositories/sentryuser"
        total = len(pages)
        for page, names in pages.items():
            params = {"pagelen": "1", "sort": "created_on", "fields": REPOSITORY_LIST_FIELDS}
            body: dict[str, Any] = {
                "values": [bitbucket_repo(f"sentryuser/{name}", f"{{{name}}}") for name in names]
            }
            if page == 1:
                params["fields"] = f"size,{REPOSITORY_LIST_FIELDS}"
                body["size"] = total
            else:
                params["page"] = str(page)
            if page < max(pages):
                body["next"] = f"{base_url}?pagelen=1&page={page + 1}"
            responses.add(
                responses.GET,
                base_url,
                match=[responses.matchers.query_param_matcher(params)],
                json=body,
            )

    def get_repositories(self, **kwargs: Any) -> list[str]:
        installation = self.integration.get_installation(self.organization.id)
        assert isinstance(installation, BitbucketIntegration)
        return [repo["external_id"] for repo in installation.get_repositories(**kwargs)]

    @responses.activate
    def test_get_repositories_reads_every_page(self) -> None:
        self.add_repo_pages({1: ["r1"], 2: ["r2"], 3: ["r3"]})

        installation = self.integration.get_installation(self.organization.id)
        assert isinstance(installation, BitbucketIntegration)
        result = installation.get_repositories(raise_on_page_limit=True)

        assert result == [
            {"identifier": "sentryuser/r1", "name": "sentryuser/r1", "external_id": "{r1}"},
            {"identifier": "sentryuser/r2", "name": "sentryuser/r2", "external_id": "{r2}"},
            {"identifier": "sentryuser/r3", "name": "sentryuser/r3", "external_id": "{r3}"},
        ]

    @responses.activate
    def test_get_repositories_keeps_the_newest_pages_at_the_page_limit(self) -> None:
        self.add_repo_pages({1: ["r1"], 2: ["r2"], 3: ["r3"]})

        assert self.get_repositories(page_number_limit=2) == ["{r1}", "{r3}"]
        assert self.get_repositories(page_number_limit=0) == ["{r1}"]
        with pytest.raises(ApiPaginationTruncated) as exc_info:
            self.get_repositories(page_number_limit=2, raise_on_page_limit=True)
        assert [repo["external_id"] for repo in exc_info.value.partial_data] == ["{r1}", "{r3}"]

    @responses.activate
    def test_get_repositories_no_raise_when_the_last_page_is_at_the_limit(self) -> None:
        self.add_repo_pages({1: ["r1"], 2: ["r2"]})

        assert self.get_repositories(page_number_limit=2, raise_on_page_limit=True) == [
            "{r1}",
            "{r2}",
        ]

    @responses.activate
    def test_get_repositories_raises_at_the_time_limit(self) -> None:
        self.add_repo_pages({1: ["r1"], 2: ["r2"]})

        with (
            patch(
                "sentry.integrations.bitbucket.integration.REPOSITORY_LIST_TIME_LIMIT_SECONDS", 0
            ),
            pytest.raises(ApiPaginationTruncated) as exc_info,
        ):
            self.get_repositories(raise_on_page_limit=True)

        assert [repo["external_id"] for repo in exc_info.value.partial_data] == ["{r1}"]
        assert len(responses.calls) == 1

    @responses.activate
    def test_get_repositories_picker_uses_smaller_limits(self) -> None:
        self.add_repo_pages({1: ["r1"], 2: ["r2"], 3: ["r3"]})

        with patch.object(BitbucketApiClient, "page_number_limit", 2):
            assert self.get_repositories() == ["{r1}", "{r3}"]
            assert self.get_repositories(raise_on_page_limit=True) == ["{r1}", "{r2}", "{r3}"]

        responses.calls.reset()
        with patch("sentry.integrations.bitbucket.integration.PICKER_LIST_TIME_LIMIT_SECONDS", 0):
            assert self.get_repositories() == ["{r1}"]
        assert len(responses.calls) == 1

    @responses.activate
    def test_get_repositories_with_uuid(self) -> None:
        uuid = "{a21bd75c-0ce2-402d-b70b-e57de6fba4b3}"
        self.integration.update(metadata={**self.integration.metadata, "uuid": uuid})
        responses.add(
            responses.GET,
            f"https://api.bitbucket.org/2.0/repositories/{quote(uuid)}",
            json={"values": [bitbucket_repo("sentryuser/stuf", "{abc-001}")]},
        )

        installation = self.integration.get_installation(self.organization.id)
        assert isinstance(installation, BitbucketIntegration)
        result = installation.get_repositories()

        assert result == [
            {"identifier": "sentryuser/stuf", "name": "sentryuser/stuf", "external_id": "{abc-001}"}
        ]

    def add_scm_search_response(self, query: str, repos: list[dict[str, Any]]) -> None:
        responses.add(
            responses.GET,
            "https://api.bitbucket.org/2.0/repositories/sentryuser",
            match=[
                responses.matchers.query_param_matcher(
                    {"q": f'name~"{query}"', "pagelen": "100", "fields": REPOSITORY_LIST_FIELDS}
                )
            ],
            json={
                "values": repos,
                "next": "https://api.bitbucket.org/2.0/repositories/sentryuser?page=2",
            },
        )

    def add_scm_repo_response(self, full_name: str, uuid: str | None) -> None:
        url = f"https://api.bitbucket.org/2.0/repositories/{full_name}"
        if uuid is None:
            responses.add(responses.GET, url, status=404, json={"type": "error"})
            return
        responses.add(
            responses.GET,
            url,
            json={
                **bitbucket_repo(full_name, uuid),
                "workspace": {"slug": "sentryuser", "uuid": "{c0ffee00}"},
            },
        )

    @responses.activate
    def test_get_repositories_search_puts_the_exact_match_first(self) -> None:
        self.add_scm_repo_response("sentryuser/stuf", "{abc-001}")
        self.add_scm_search_response(
            "stuf",
            [
                bitbucket_repo("sentryuser/stuff", "{abc-002}"),
                bitbucket_repo("sentryuser/stuf", "{abc-001}"),
                bitbucket_repo("sentryuser/stuff-2010", "{abc-003}"),
            ],
        )

        installation = self.integration.get_installation(self.organization.id)
        assert isinstance(installation, BitbucketIntegration)
        result = installation.get_repositories("stuf")

        assert result == [
            {
                "identifier": "sentryuser/stuf",
                "name": "sentryuser/stuf",
                "external_id": "{abc-001}",
            },
            {
                "identifier": "sentryuser/stuff",
                "name": "sentryuser/stuff",
                "external_id": "{abc-002}",
            },
            {
                "identifier": "sentryuser/stuff-2010",
                "name": "sentryuser/stuff-2010",
                "external_id": "{abc-003}",
            },
        ]

    @responses.activate
    def test_get_repositories_search_finds_an_exact_match_past_the_first_page(
        self,
    ) -> None:
        self.add_scm_repo_response("sentryuser/stuf", "{exact}")
        self.add_scm_search_response(
            "stuf", [bitbucket_repo(f"sentryuser/stuf-{i}", f"{{fuzzy-{i}}}") for i in range(100)]
        )

        installation = self.integration.get_installation(self.organization.id)
        assert isinstance(installation, BitbucketIntegration)
        result = installation.get_repositories("stuf")

        assert len(result) == 101
        assert result[0] == {
            "identifier": "sentryuser/stuf",
            "name": "sentryuser/stuf",
            "external_id": "{exact}",
        }
        assert result[1]["external_id"] == "{fuzzy-0}"

    @responses.activate
    def test_get_repositories_search_without_an_exact_match(self) -> None:
        self.add_scm_repo_response("sentryuser/stuf", None)
        self.add_scm_search_response(
            "stuf",
            [
                bitbucket_repo("sentryuser/stuff", "{abc-002}"),
                bitbucket_repo("sentryuser/stuff-2010", "{abc-003}"),
            ],
        )

        installation = self.integration.get_installation(self.organization.id)
        assert isinstance(installation, BitbucketIntegration)
        result = installation.get_repositories("stuf")

        assert [repo["external_id"] for repo in result] == ["{abc-002}", "{abc-003}"]

    @responses.activate
    def test_get_repositories_search_skips_the_exact_lookup_for_a_non_slug(
        self,
    ) -> None:
        self.add_scm_search_response("my stuff", [bitbucket_repo("sentryuser/stuff", "{abc-002}")])

        installation = self.integration.get_installation(self.organization.id)
        assert isinstance(installation, BitbucketIntegration)
        result = installation.get_repositories("my stuff")

        assert [repo["external_id"] for repo in result] == ["{abc-002}"]
        assert len(responses.calls) == 1

    @responses.activate
    def test_get_repositories_search_raises_the_clients_error(self) -> None:
        responses.add(
            responses.GET,
            "https://api.bitbucket.org/2.0/repositories/sentryuser/stuf",
            status=401,
            json={"type": "error", "error": {"message": "Unauthorized"}},
        )

        installation = self.integration.get_installation(self.organization.id)
        assert isinstance(installation, BitbucketIntegration)
        with pytest.raises(ApiUnauthorized) as e:
            installation.get_repositories("stuf")
        assert installation.is_broken_integration_error(e.value) == "unauthorized"

    def disabled_legacy_repo(self) -> RpcRepository:
        return RpcRepository(
            id=1,
            organization_id=self.organization.id,
            name="sentryuser/newsdiffs",
            external_id="{repo-uuid}",
            config={"name": "sentryuser/newsdiffs"},
            integration_id=None,
            provider="bitbucket",
            status=ObjectStatus.DISABLED,
            url=None,
        )

    @responses.activate
    def test_has_repo_access(self) -> None:
        responses.add(
            responses.GET,
            "https://api.bitbucket.org/2.0/repositories/sentryuser/newsdiffs/hooks",
            json={"values": []},
        )
        installation = self.integration.get_installation(self.organization.id)
        assert isinstance(installation, BitbucketIntegration)

        assert installation.has_repo_access(self.disabled_legacy_repo())

    @responses.activate
    def test_has_repo_access_denied(self) -> None:
        responses.add(
            responses.GET,
            "https://api.bitbucket.org/2.0/repositories/sentryuser/newsdiffs/hooks",
            status=403,
            json={},
        )
        installation = self.integration.get_installation(self.organization.id)
        assert isinstance(installation, BitbucketIntegration)

        assert not installation.has_repo_access(self.disabled_legacy_repo())

    @responses.activate
    def test_migrate_repo(self) -> None:
        hooks_url = "https://api.bitbucket.org/2.0/repositories/sentryuser/newsdiffs/hooks"
        responses.add(responses.GET, hooks_url, json={"values": []})
        responses.add(
            responses.POST,
            hooks_url,
            status=201,
            json={
                "uuid": "{hook-uuid}",
                "url": "https://example.com/hook",
                "events": ["repo:push", "pullrequest:fulfilled"],
                "active": True,
            },
        )
        with assume_test_silo_mode(SiloMode.CELL):
            repo = Repository.objects.create(
                organization_id=self.organization.id,
                name="sentryuser/newsdiffs",
                provider="bitbucket",
                external_id="{repo-uuid}",
                config={"name": "sentryuser/newsdiffs"},
                status=ObjectStatus.DISABLED,
            )

        migrate_repo(
            repo_id=repo.id,
            integration_id=self.integration.id,
            organization_id=self.organization.id,
        )

        with assume_test_silo_mode(SiloMode.CELL):
            repo.refresh_from_db()
        assert repo.integration_id == self.integration.id
        assert repo.status == ObjectStatus.ACTIVE
        assert repo.config == {"name": "sentryuser/newsdiffs", "webhook_id": "{hook-uuid}"}
        assert [call.request.method for call in responses.calls] == ["GET", "POST"]

    @responses.activate
    def test_source_url_matches(self) -> None:
        installation = self.integration.get_installation(self.organization.id)
        assert isinstance(installation, BitbucketIntegration)

        test_cases = [
            (
                "https://bitbucket.org/Test-Organization/sentry/src/master/src/sentry/integrations/bitbucket/integration.py",
                True,
            ),
            (
                "https://notbitbucket.org/Test-Organization/sentry/src/master/src/sentry/integrations/bitbucket/integration.py",
                False,
            ),
            (
                "https://bitbucket.org.evil.com/Test-Organization/sentry/src/master/src/app.py",
                False,
            ),
            ("https://jianyuan.io", False),
        ]
        for source_url, matches in test_cases:
            assert installation.source_url_matches(source_url) == matches

    @responses.activate
    def test_extract_branch_from_source_url(self) -> None:
        installation = self.integration.get_installation(self.organization.id)
        assert isinstance(installation, BitbucketIntegration)
        integration = Integration.objects.get(provider=self.provider.key)

        with assume_test_silo_mode(SiloMode.CELL):
            repo = Repository.objects.create(
                organization_id=self.organization.id,
                name="Test-Organization/repo",
                url="https://bitbucket.org/Test-Organization/repo",
                provider="integrations:bitbucket",
                external_id=123,
                config={"name": "Test-Organization/repo"},
                integration_id=integration.id,
            )
        source_url = "https://bitbucket.org/Test-Organization/repo/src/master/src/sentry/integrations/bitbucket/integration.py"

        assert installation.extract_branch_from_source_url(repo, source_url) == "master"

    @responses.activate
    def test_extract_source_path_from_source_url(self) -> None:
        installation = self.integration.get_installation(self.organization.id)
        assert isinstance(installation, BitbucketIntegration)
        integration = Integration.objects.get(provider=self.provider.key)

        with assume_test_silo_mode(SiloMode.CELL):
            repo = Repository.objects.create(
                organization_id=self.organization.id,
                name="Test-Organization/repo",
                url="https://bitbucket.org/Test-Organization/repo",
                provider="integrations:bitbucket",
                external_id=123,
                config={"name": "Test-Organization/repo"},
                integration_id=integration.id,
            )
        source_url = "https://bitbucket.org/Test-Organization/repo/src/master/src/sentry/integrations/bitbucket/integration.py"

        assert (
            installation.extract_source_path_from_source_url(repo, source_url)
            == "src/sentry/integrations/bitbucket/integration.py"
        )

    @responses.activate
    def test_extract_source_path_from_source_url_strips_query_params(self) -> None:
        installation = self.integration.get_installation(self.organization.id)
        assert isinstance(installation, BitbucketIntegration)
        integration = Integration.objects.get(provider=self.provider.key)

        with assume_test_silo_mode(SiloMode.CELL):
            repo = Repository.objects.create(
                organization_id=self.organization.id,
                name="Test-Organization/repo",
                url="https://bitbucket.org/Test-Organization/repo",
                provider="integrations:bitbucket",
                external_id=123,
                config={"name": "Test-Organization/repo"},
                integration_id=integration.id,
            )
        source_url = "https://bitbucket.org/Test-Organization/repo/src/master/src/sentry/integrations/bitbucket/integration.py?at=master"

        assert (
            installation.extract_source_path_from_source_url(repo, source_url)
            == "src/sentry/integrations/bitbucket/integration.py"
        )


@control_silo_test
class BitbucketApiPipelineTest(APITestCase):
    endpoint = "sentry-api-0-organization-pipeline"
    method = "post"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)
        self.subject = "connect:1234567"
        self.shared_secret = "234567890"
        self.integration = self.create_provider_integration(
            provider="bitbucket",
            external_id=self.subject,
            name="sentryuser",
            metadata={
                "base_url": "https://api.bitbucket.org",
                "shared_secret": self.shared_secret,
                "uuid": WORKSPACE_UUID,
            },
        )

    def _get_pipeline_url(self) -> str:
        return reverse(
            self.endpoint,
            args=[self.organization.slug, IntegrationPipeline.pipeline_name],
        )

    def _initialize_pipeline(self) -> Any:
        return self.client.post(
            self._get_pipeline_url(),
            data={"action": "initialize", "provider": "bitbucket"},
            format="json",
        )

    def _advance_step(self, data: dict[str, Any]) -> Any:
        return self.client.post(self._get_pipeline_url(), data=data, format="json")

    @responses.activate
    def test_initialize_pipeline(self) -> None:
        resp = self._initialize_pipeline()
        assert resp.status_code == 200
        assert resp.data["step"] == "authorize"
        assert resp.data["stepIndex"] == 0
        assert resp.data["totalSteps"] == 1
        assert resp.data["provider"] == "bitbucket"
        assert "authorizeUrl" in resp.data["data"]
        assert "bitbucket.org/site/addons/authorize" in resp.data["data"]["authorizeUrl"]

    @responses.activate
    def test_missing_jwt(self) -> None:
        self._initialize_pipeline()
        resp = self._advance_step({})
        assert resp.status_code == 400

    @responses.activate
    @patch(
        "sentry.integrations.bitbucket.integration.get_integration_from_jwt",
        side_effect=AtlassianConnectValidationError("Invalid JWT"),
    )
    def test_invalid_jwt(self, mock_verify: MagicMock) -> None:
        self._initialize_pipeline()
        resp = self._advance_step({"jwt": "invalid-token"})
        assert resp.status_code == 400
        assert "Unable to verify installation" in resp.data["data"]["detail"]

    @responses.activate
    @patch("sentry.integrations.bitbucket.integration.get_integration_from_jwt")
    def test_full_pipeline_flow(self, mock_verify: MagicMock) -> None:
        mock_verify.return_value = RpcIntegration(
            id=self.integration.id,
            provider=self.integration.provider,
            external_id=self.subject,
            name=self.integration.name,
            metadata=self.integration.metadata,
            status=self.integration.status,
        )

        resp = self._initialize_pipeline()
        assert resp.data["step"] == "authorize"

        resp = self._advance_step({"jwt": "valid-jwt-token"})
        assert resp.status_code == 200
        assert resp.data["status"] == "complete"
        assert "data" in resp.data

        assert OrganizationIntegration.objects.filter(
            organization_id=self.organization.id,
            integration=self.integration,
        ).exists()

    def verify_as_connect(self, mock_verify: MagicMock) -> None:
        mock_verify.return_value = RpcIntegration(
            id=self.integration.id,
            provider=self.integration.provider,
            external_id=self.subject,
            name=self.integration.name,
            metadata=self.integration.metadata,
            status=self.integration.status,
        )

    def create_forge_integration(self, status: int = ObjectStatus.ACTIVE) -> Integration:
        return self.create_provider_integration(
            provider="bitbucket",
            external_id=WORKSPACE_UUID,
            status=status,
            metadata={"forge": {"installation_id": "abc"}},
        )

    @responses.activate
    @patch("sentry.integrations.bitbucket.integration.get_integration_from_jwt")
    def test_refuses_connect_for_a_workspace_the_org_has_through_forge(
        self, mock_verify: MagicMock
    ) -> None:
        self.verify_as_connect(mock_verify)
        self.create_forge_integration().add_organization(self.organization, self.user)

        self._initialize_pipeline()
        resp = self._advance_step({"jwt": "valid-jwt-token"})

        assert resp.status_code == 400
        assert "already connected to this organization" in resp.data["data"]["detail"]
        assert not OrganizationIntegration.objects.filter(
            organization_id=self.organization.id, integration=self.integration
        ).exists()

    @responses.activate
    @patch("sentry.integrations.bitbucket.integration.get_integration_from_jwt")
    def test_refuses_connect_after_the_forge_app_is_uninstalled(
        self, mock_verify: MagicMock
    ) -> None:
        self.verify_as_connect(mock_verify)
        # Uninstalling the Forge app disables its integration but keeps the org's link.
        forge = self.create_forge_integration(status=ObjectStatus.DISABLED)
        forge.add_organization(self.organization, self.user)

        self._initialize_pipeline()
        resp = self._advance_step({"jwt": "valid-jwt-token"})

        assert resp.status_code == 400

    @responses.activate
    @patch("sentry.integrations.bitbucket.integration.get_integration_from_jwt")
    def test_allows_connect_when_only_another_org_has_the_workspace_through_forge(
        self, mock_verify: MagicMock
    ) -> None:
        self.verify_as_connect(mock_verify)
        self.create_forge_integration().add_organization(self.create_organization(), self.user)

        self._initialize_pipeline()
        resp = self._advance_step({"jwt": "valid-jwt-token"})

        assert resp.status_code == 200
        assert resp.data["status"] == "complete"
        assert OrganizationIntegration.objects.filter(
            organization_id=self.organization.id, integration=self.integration
        ).exists()

    @responses.activate
    @patch("sentry.integrations.bitbucket.integration.get_integration_from_jwt")
    def test_allows_connect_when_the_orgs_forge_link_is_being_removed(
        self, mock_verify: MagicMock
    ) -> None:
        self.verify_as_connect(mock_verify)
        org_integration = self.create_forge_integration().add_organization(
            self.organization, self.user
        )
        assert org_integration is not None
        org_integration.update(status=ObjectStatus.PENDING_DELETION)

        self._initialize_pipeline()
        resp = self._advance_step({"jwt": "valid-jwt-token"})

        assert resp.status_code == 200
        assert resp.data["status"] == "complete"
