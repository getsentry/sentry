from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch
from urllib.parse import quote, urlencode

import pytest
import responses
from django.urls import reverse

from sentry.constants import ObjectStatus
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
    IntegrationError,
)
from sentry.silo.base import SiloMode
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.silo import assume_test_silo_mode, control_silo_test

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
        self.path = reverse(
            "sentry-extensions-bitbucket-search", args=[self.organization.slug, self.integration.id]
        )

    @responses.activate
    def test_get_repositories_with_uuid(self) -> None:
        uuid = "{a21bd75c-0ce2-402d-b70b-e57de6fba4b3}"
        self.integration.metadata["uuid"] = uuid
        url = f"https://api.bitbucket.org/2.0/repositories/{quote(uuid)}"
        responses.add(
            responses.GET,
            url,
            json={"values": [{"full_name": "sentryuser/stuf", "uuid": "{abc-001}"}]},
        )
        installation = self.integration.get_installation(self.organization.id)
        assert isinstance(installation, BitbucketIntegration)
        result = installation.get_repositories()
        assert result == [
            {"identifier": "sentryuser/stuf", "name": "sentryuser/stuf", "external_id": "{abc-001}"}
        ]

    @responses.activate
    def test_get_repositories_multiple_pages(self) -> None:
        """get_repos aggregates all pages by following the 'next' URL."""
        base_url = "https://api.bitbucket.org/2.0/repositories/sentryuser"
        responses.add(
            responses.GET,
            base_url,
            json={
                "values": [{"full_name": "sentryuser/repo-1", "uuid": "{r1}"}],
                "next": f"{base_url}?pagelen=100&page=2",
            },
        )
        responses.add(
            responses.GET,
            f"{base_url}?pagelen=100&page=2",
            json={
                "values": [{"full_name": "sentryuser/repo-2", "uuid": "{r2}"}],
                "next": f"{base_url}?pagelen=100&page=3",
            },
        )
        responses.add(
            responses.GET,
            f"{base_url}?pagelen=100&page=3",
            json={"values": [{"full_name": "sentryuser/repo-3", "uuid": "{r3}"}]},
        )

        installation = self.integration.get_installation(self.organization.id)
        assert isinstance(installation, BitbucketIntegration)
        result = installation.get_repositories()
        assert result == [
            {"identifier": "sentryuser/repo-1", "name": "sentryuser/repo-1", "external_id": "{r1}"},
            {"identifier": "sentryuser/repo-2", "name": "sentryuser/repo-2", "external_id": "{r2}"},
            {"identifier": "sentryuser/repo-3", "name": "sentryuser/repo-3", "external_id": "{r3}"},
        ]

    @responses.activate
    def test_get_repositories_respects_page_limit(self) -> None:
        """Pagination stops at the page_number_limit."""
        base_url = "https://api.bitbucket.org/2.0/repositories/sentryuser"
        # Page 1 has a next link but we pass page_number_limit=1
        responses.add(
            responses.GET,
            base_url,
            json={
                "values": [{"full_name": "sentryuser/repo-1", "uuid": "{r1}"}],
                "next": f"{base_url}?pagelen=100&page=2",
            },
        )
        # Page 2 should not be fetched
        responses.add(
            responses.GET,
            f"{base_url}?pagelen=100&page=2",
            json={"values": [{"full_name": "sentryuser/repo-2", "uuid": "{r2}"}]},
        )

        installation = self.integration.get_installation(self.organization.id)
        assert isinstance(installation, BitbucketIntegration)
        result = installation.get_repositories(page_number_limit=1)
        assert result == [
            {"identifier": "sentryuser/repo-1", "name": "sentryuser/repo-1", "external_id": "{r1}"},
        ]
        assert len(responses.calls) == 1

    @responses.activate
    def test_get_repositories_raises_when_page_limit_cuts_off_pages(self) -> None:
        base_url = "https://api.bitbucket.org/2.0/repositories/sentryuser"
        responses.add(
            responses.GET,
            base_url,
            json={
                "values": [{"full_name": "sentryuser/repo-1", "uuid": "{r1}"}],
                "next": f"{base_url}?pagelen=100&page=2",
            },
        )
        responses.add(
            responses.GET,
            f"{base_url}?pagelen=100&page=2",
            json={
                "values": [{"full_name": "sentryuser/repo-2", "uuid": "{r2}"}],
                "next": f"{base_url}?pagelen=100&page=3",
            },
        )

        installation = self.integration.get_installation(self.organization.id)
        assert isinstance(installation, BitbucketIntegration)
        with pytest.raises(ApiPaginationTruncated) as exc_info:
            installation.get_repositories(page_number_limit=2, raise_on_page_limit=True)
        assert exc_info.value.partial_data == [
            {"identifier": "sentryuser/repo-1", "name": "sentryuser/repo-1", "external_id": "{r1}"},
            {"identifier": "sentryuser/repo-2", "name": "sentryuser/repo-2", "external_id": "{r2}"},
        ]
        assert len(responses.calls) == 2

    @responses.activate
    def test_get_repositories_no_raise_when_last_page_at_limit(self) -> None:
        base_url = "https://api.bitbucket.org/2.0/repositories/sentryuser"
        responses.add(
            responses.GET,
            base_url,
            json={
                "values": [{"full_name": "sentryuser/repo-1", "uuid": "{r1}"}],
                "next": f"{base_url}?pagelen=100&page=2",
            },
        )
        responses.add(
            responses.GET,
            f"{base_url}?pagelen=100&page=2",
            json={"values": [{"full_name": "sentryuser/repo-2", "uuid": "{r2}"}]},
        )

        installation = self.integration.get_installation(self.organization.id)
        assert isinstance(installation, BitbucketIntegration)
        result = installation.get_repositories(page_number_limit=2, raise_on_page_limit=True)
        assert result == [
            {"identifier": "sentryuser/repo-1", "name": "sentryuser/repo-1", "external_id": "{r1}"},
            {"identifier": "sentryuser/repo-2", "name": "sentryuser/repo-2", "external_id": "{r2}"},
        ]

    @responses.activate
    def test_get_repositories_zero_page_limit_returns_first_page(self) -> None:
        """A page_number_limit of 0 still returns the first page but fetches no further."""
        base_url = "https://api.bitbucket.org/2.0/repositories/sentryuser"
        responses.add(
            responses.GET,
            base_url,
            json={
                "values": [{"full_name": "sentryuser/repo-1", "uuid": "{r1}"}],
                "next": f"{base_url}?pagelen=100&page=2",
            },
        )
        responses.add(
            responses.GET,
            f"{base_url}?pagelen=100&page=2",
            json={"values": [{"full_name": "sentryuser/repo-2", "uuid": "{r2}"}]},
        )

        installation = self.integration.get_installation(self.organization.id)
        assert isinstance(installation, BitbucketIntegration)
        result = installation.get_repositories(page_number_limit=0)
        assert result == [
            {"identifier": "sentryuser/repo-1", "name": "sentryuser/repo-1", "external_id": "{r1}"},
        ]
        assert len(responses.calls) == 1

    @responses.activate
    def test_get_repositories_clamps_excessive_page_limit(self) -> None:
        """A page_number_limit above the class max is clamped to the default."""
        base_url = "https://api.bitbucket.org/2.0/repositories/sentryuser"
        responses.add(
            responses.GET,
            base_url,
            json={"values": [{"full_name": "sentryuser/repo-1", "uuid": "{r1}"}]},
        )

        installation = self.integration.get_installation(self.organization.id)
        assert isinstance(installation, BitbucketIntegration)
        client = installation.get_client()
        result = installation.get_repositories(page_number_limit=client.page_number_limit + 100)
        assert result == [
            {"identifier": "sentryuser/repo-1", "name": "sentryuser/repo-1", "external_id": "{r1}"},
        ]
        assert len(responses.calls) == 1

    @responses.activate
    def test_get_repositories_exact_match(self) -> None:
        querystring = urlencode({"q": 'name="stuf"'})
        responses.add(
            responses.GET,
            f"https://api.bitbucket.org/2.0/repositories/sentryuser?{querystring}",
            json={"values": [{"full_name": "sentryuser/stuf", "uuid": "{abc-001}"}]},
        )

        querystring = urlencode({"q": 'name~"stuf"'})
        responses.add(
            responses.GET,
            f"https://api.bitbucket.org/2.0/repositories/sentryuser?{querystring}",
            json={
                "values": [
                    {"full_name": "sentryuser/stuff", "uuid": "{abc-002}"},
                    {"full_name": "sentryuser/stuff-2010", "uuid": "{abc-003}"},
                    {"full_name": "sentryuser/stuff-2011", "uuid": "{abc-004}"},
                    {"full_name": "sentryuser/stuff-2012", "uuid": "{abc-005}"},
                    {"full_name": "sentryuser/stuff-2013", "uuid": "{abc-006}"},
                    {"full_name": "sentryuser/stuff-2014", "uuid": "{abc-007}"},
                    {"full_name": "sentryuser/stuff-2015", "uuid": "{abc-008}"},
                    {"full_name": "sentryuser/stuff-2016", "uuid": "{abc-009}"},
                    {"full_name": "sentryuser/stuff-2016", "uuid": "{abc-009}"},
                    {"full_name": "sentryuser/stuff-2017", "uuid": "{abc-010}"},
                    {"full_name": "sentryuser/stuff-2018", "uuid": "{abc-011}"},
                    {"full_name": "sentryuser/stuff-2019", "uuid": "{abc-012}"},
                ]
            },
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
            {
                "identifier": "sentryuser/stuff-2011",
                "name": "sentryuser/stuff-2011",
                "external_id": "{abc-004}",
            },
            {
                "identifier": "sentryuser/stuff-2012",
                "name": "sentryuser/stuff-2012",
                "external_id": "{abc-005}",
            },
            {
                "identifier": "sentryuser/stuff-2013",
                "name": "sentryuser/stuff-2013",
                "external_id": "{abc-006}",
            },
            {
                "identifier": "sentryuser/stuff-2014",
                "name": "sentryuser/stuff-2014",
                "external_id": "{abc-007}",
            },
            {
                "identifier": "sentryuser/stuff-2015",
                "name": "sentryuser/stuff-2015",
                "external_id": "{abc-008}",
            },
            {
                "identifier": "sentryuser/stuff-2016",
                "name": "sentryuser/stuff-2016",
                "external_id": "{abc-009}",
            },
            {
                "identifier": "sentryuser/stuff-2017",
                "name": "sentryuser/stuff-2017",
                "external_id": "{abc-010}",
            },
            {
                "identifier": "sentryuser/stuff-2018",
                "name": "sentryuser/stuff-2018",
                "external_id": "{abc-011}",
            },
            {
                "identifier": "sentryuser/stuff-2019",
                "name": "sentryuser/stuff-2019",
                "external_id": "{abc-012}",
            },
        ]

    @responses.activate
    def test_get_repositories_no_exact_match(self) -> None:
        querystring = urlencode({"q": 'name~"stu"'})
        responses.add(
            responses.GET,
            f"https://api.bitbucket.org/2.0/repositories/sentryuser?{querystring}",
            json={
                "values": [
                    {"full_name": "sentryuser/stuff", "uuid": "{abc-002}"},
                    {"full_name": "sentryuser/stuff-2010", "uuid": "{abc-003}"},
                    {"full_name": "sentryuser/stuff-2011", "uuid": "{abc-004}"},
                    {"full_name": "sentryuser/stuff-2012", "uuid": "{abc-005}"},
                    {"full_name": "sentryuser/stuff-2013", "uuid": "{abc-006}"},
                    {"full_name": "sentryuser/stuff-2014", "uuid": "{abc-007}"},
                    {"full_name": "sentryuser/stuff-2015", "uuid": "{abc-008}"},
                    {"full_name": "sentryuser/stuff-2016", "uuid": "{abc-009}"},
                    {"full_name": "sentryuser/stuff-2016", "uuid": "{abc-009}"},
                    {"full_name": "sentryuser/stuff-2017", "uuid": "{abc-010}"},
                    {"full_name": "sentryuser/stuff-2018", "uuid": "{abc-011}"},
                    {"full_name": "sentryuser/stuff-2019", "uuid": "{abc-012}"},
                ]
            },
        )

        querystring = urlencode({"q": 'name="stu"'})
        responses.add(
            responses.GET,
            f"https://api.bitbucket.org/2.0/repositories/sentryuser?{querystring}",
            json={"values": []},
        )

        installation = self.integration.get_installation(self.organization.id)
        assert isinstance(installation, BitbucketIntegration)
        result = installation.get_repositories("stu")
        assert result == [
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
            {
                "identifier": "sentryuser/stuff-2011",
                "name": "sentryuser/stuff-2011",
                "external_id": "{abc-004}",
            },
            {
                "identifier": "sentryuser/stuff-2012",
                "name": "sentryuser/stuff-2012",
                "external_id": "{abc-005}",
            },
            {
                "identifier": "sentryuser/stuff-2013",
                "name": "sentryuser/stuff-2013",
                "external_id": "{abc-006}",
            },
            {
                "identifier": "sentryuser/stuff-2014",
                "name": "sentryuser/stuff-2014",
                "external_id": "{abc-007}",
            },
            {
                "identifier": "sentryuser/stuff-2015",
                "name": "sentryuser/stuff-2015",
                "external_id": "{abc-008}",
            },
            {
                "identifier": "sentryuser/stuff-2016",
                "name": "sentryuser/stuff-2016",
                "external_id": "{abc-009}",
            },
            {
                "identifier": "sentryuser/stuff-2017",
                "name": "sentryuser/stuff-2017",
                "external_id": "{abc-010}",
            },
            {
                "identifier": "sentryuser/stuff-2018",
                "name": "sentryuser/stuff-2018",
                "external_id": "{abc-011}",
            },
            {
                "identifier": "sentryuser/stuff-2019",
                "name": "sentryuser/stuff-2019",
                "external_id": "{abc-012}",
            },
        ]

    def add_scm_pages(self, page_count: int) -> None:
        base_url = "https://api.bitbucket.org/2.0/repositories/sentryuser"
        for page in range(1, page_count + 1):
            params = {"pagelen": "100", "fields": REPOSITORY_LIST_FIELDS}
            if page > 1:
                params["page"] = str(page)
            body: dict[str, Any] = {
                "values": [bitbucket_repo(f"sentryuser/repo-{page}", f"{{r{page}}}")]
            }
            if page < page_count:
                body["next"] = f"{base_url}?pagelen=100&page={page + 1}"
            responses.add(
                responses.GET,
                base_url,
                match=[responses.matchers.query_param_matcher(params)],
                json=body,
            )

    @with_feature("organizations:scm-platform-bitbucket")
    @responses.activate
    def test_get_repositories_with_scm_follows_every_page(self) -> None:
        self.add_scm_pages(3)

        installation = self.integration.get_installation(self.organization.id)
        assert isinstance(installation, BitbucketIntegration)
        result = installation.get_repositories()

        assert result == [
            {"identifier": "sentryuser/repo-1", "name": "sentryuser/repo-1", "external_id": "{r1}"},
            {"identifier": "sentryuser/repo-2", "name": "sentryuser/repo-2", "external_id": "{r2}"},
            {"identifier": "sentryuser/repo-3", "name": "sentryuser/repo-3", "external_id": "{r3}"},
        ]

    @with_feature("organizations:scm-platform-bitbucket")
    @responses.activate
    def test_get_repositories_with_scm_stops_at_the_page_limit(self) -> None:
        self.add_scm_pages(3)

        installation = self.integration.get_installation(self.organization.id)
        assert isinstance(installation, BitbucketIntegration)

        assert [
            repo["external_id"] for repo in installation.get_repositories(page_number_limit=2)
        ] == [
            "{r1}",
            "{r2}",
        ]
        assert [
            repo["external_id"] for repo in installation.get_repositories(page_number_limit=0)
        ] == ["{r1}"]
        assert len(responses.calls) == 3

    @with_feature("organizations:scm-platform-bitbucket")
    @responses.activate
    def test_get_repositories_with_scm_raises_when_the_page_limit_cuts_off_pages(self) -> None:
        self.add_scm_pages(3)

        installation = self.integration.get_installation(self.organization.id)
        assert isinstance(installation, BitbucketIntegration)
        with pytest.raises(ApiPaginationTruncated) as exc_info:
            installation.get_repositories(page_number_limit=2, raise_on_page_limit=True)

        assert [repo["external_id"] for repo in exc_info.value.partial_data] == ["{r1}", "{r2}"]

    @with_feature("organizations:scm-platform-bitbucket")
    @responses.activate
    def test_get_repositories_with_scm_no_raise_when_the_last_page_is_at_the_limit(self) -> None:
        self.add_scm_pages(2)

        installation = self.integration.get_installation(self.organization.id)
        assert isinstance(installation, BitbucketIntegration)
        result = installation.get_repositories(page_number_limit=2, raise_on_page_limit=True)

        assert [repo["external_id"] for repo in result] == ["{r1}", "{r2}"]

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

    @with_feature("organizations:scm-platform-bitbucket")
    @responses.activate
    def test_get_repositories_search_with_scm_puts_the_exact_match_first(self) -> None:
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

    @with_feature("organizations:scm-platform-bitbucket")
    @responses.activate
    def test_get_repositories_search_with_scm_finds_an_exact_match_past_the_first_page(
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

    @with_feature("organizations:scm-platform-bitbucket")
    @responses.activate
    def test_get_repositories_search_with_scm_without_an_exact_match(self) -> None:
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

    @with_feature("organizations:scm-platform-bitbucket")
    @responses.activate
    def test_get_repositories_search_with_scm_skips_the_exact_lookup_for_a_non_slug(
        self,
    ) -> None:
        self.add_scm_search_response("my stuff", [bitbucket_repo("sentryuser/stuff", "{abc-002}")])

        installation = self.integration.get_installation(self.organization.id)
        assert isinstance(installation, BitbucketIntegration)
        result = installation.get_repositories("my stuff")

        assert [repo["external_id"] for repo in result] == ["{abc-002}"]
        assert len(responses.calls) == 1

    @with_feature("organizations:scm-platform-bitbucket")
    @responses.activate
    def test_get_repositories_search_with_scm_raises_the_clients_error(self) -> None:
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

    @with_feature("organizations:scm-platform-bitbucket")
    @responses.activate
    def test_has_repo_access_with_scm(self) -> None:
        responses.add(
            responses.GET,
            "https://api.bitbucket.org/2.0/repositories/sentryuser/newsdiffs/hooks",
            json={"values": []},
        )
        installation = self.integration.get_installation(self.organization.id)
        assert isinstance(installation, BitbucketIntegration)

        assert installation.has_repo_access(self.disabled_legacy_repo())

    @with_feature("organizations:scm-platform-bitbucket")
    @responses.activate
    def test_has_repo_access_with_scm_denied(self) -> None:
        responses.add(
            responses.GET,
            "https://api.bitbucket.org/2.0/repositories/sentryuser/newsdiffs/hooks",
            status=403,
            json={},
        )
        installation = self.integration.get_installation(self.organization.id)
        assert isinstance(installation, BitbucketIntegration)

        assert not installation.has_repo_access(self.disabled_legacy_repo())

    @with_feature("organizations:scm-platform-bitbucket")
    @responses.activate
    def test_migrate_repo_with_scm(self) -> None:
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

    @responses.activate
    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_failure")
    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_halt")
    def test_get_repository_choices_halt_lifecycle(
        self, mock_record_halt: MagicMock, mock_record_failure: MagicMock
    ) -> None:
        responses.add(
            responses.GET,
            "https://api.bitbucket.org/2.0/repositories/sentryuser",
            status=404,
            json={"error": {"message": "No workspace with identifier sentryuser"}},
        )
        installation = self.integration.get_installation(self.organization.id)
        assert isinstance(installation, BitbucketIntegration)
        with pytest.raises(
            IntegrationError, match="Unable to retrieve repositories. Please try again later."
        ):
            installation.get_repository_choices(None, {})
        assert mock_record_halt.call_count == 1
        assert mock_record_failure.call_count == 0

    @responses.activate
    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_failure")
    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_halt")
    def test_get_repository_choices_failure_lifecycle(
        self, mock_record_halt: MagicMock, mock_record_failure: MagicMock
    ) -> None:
        responses.add(
            responses.GET,
            "https://api.bitbucket.org/2.0/repositories/sentryuser",
            status=404,
            json={"error": {"message": "Some other error, sentry is responsible"}},
        )
        installation = self.integration.get_installation(self.organization.id)
        assert isinstance(installation, BitbucketIntegration)
        with pytest.raises(
            IntegrationError, match="Unable to retrieve repositories. Please try again later."
        ):
            installation.get_repository_choices(None, {})
        assert mock_record_halt.call_count == 0
        assert mock_record_failure.call_count == 1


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
