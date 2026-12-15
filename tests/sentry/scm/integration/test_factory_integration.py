import pytest
import responses
from scm.actions import get_repository, list_repositories
from scm.errors import InstallationInactive, InstallationNotFound
from scm.types import GetRepositoryProtocol, ListRepositoriesProtocol

from sentry.constants import ObjectStatus
from sentry.scm.factory import new, new_installation, uses_scm_platform
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.features import with_feature


class TestUsesScmPlatform(TestCase):
    @with_feature("organizations:scm-platform-bitbucket")
    def test_flagged_provider(self) -> None:
        assert uses_scm_platform(self.organization, "bitbucket")
        assert uses_scm_platform(self.organization, "integrations:bitbucket")

    def test_flag_off(self) -> None:
        assert not uses_scm_platform(self.organization, "bitbucket")

    @with_feature("organizations:scm-platform-bitbucket")
    def test_provider_without_a_flag(self) -> None:
        assert not uses_scm_platform(self.organization, "github")


class TestNewBitbucket(TestCase):
    @responses.activate
    def test_reads_through_the_bitbucket_client(self) -> None:
        integration = self.create_integration(
            organization=self.organization,
            provider="bitbucket",
            name="acme",
            external_id="connect:1234",
            metadata={"shared_secret": "secret", "base_url": "https://api.bitbucket.org"},
        )
        repo = self.create_repo(
            project=self.project,
            name="acme/widget",
            provider="integrations:bitbucket",
            external_id="{a1b2c3d4-0000-0000-0000-000000000000}",
            integration_id=integration.id,
        )
        responses.add(
            responses.GET,
            "https://api.bitbucket.org/2.0/repositories/acme/widget",
            json={
                "uuid": "{a1b2c3d4-0000-0000-0000-000000000000}",
                "full_name": "acme/widget",
                "mainbranch": {"name": "main"},
                "is_private": True,
                "size": 2000,
                "description": "",
            },
        )

        scm = new(self.organization.id, repo.id, referrer="shared")
        assert isinstance(scm, GetRepositoryProtocol)
        result = get_repository(scm)

        assert result["data"]["full_name"] == "acme/widget"
        assert result["data"]["default_branch"] == "main"
        assert responses.calls[0].request.headers["Authorization"].startswith("JWT ")


class TestNewInstallationBitbucket(TestCase):
    def setUp(self) -> None:
        self.integration = self.create_integration(
            organization=self.organization,
            provider="bitbucket",
            name="acme",
            external_id="connect:1234",
            metadata={
                "shared_secret": "secret",
                "base_url": "https://api.bitbucket.org",
                "uuid": "{c0ffee00-0000-0000-0000-000000000000}",
            },
        )

    @responses.activate
    def test_lists_the_workspace_through_the_bitbucket_client(self) -> None:
        responses.add(
            responses.GET,
            "https://api.bitbucket.org/2.0/repositories/%7Bc0ffee00-0000-0000-0000-000000000000%7D",
            json={
                "values": [
                    {
                        "uuid": "{a1b2c3d4-0000-0000-0000-000000000000}",
                        "full_name": "acme/widget",
                        "mainbranch": {"name": "main"},
                        "is_private": True,
                        "size": 2000,
                        "description": "",
                    }
                ]
            },
        )

        scm = new_installation(self.organization.id, self.integration.id, referrer="shared")
        assert isinstance(scm, ListRepositoriesProtocol)
        result = list_repositories(scm)

        assert [repo["full_name"] for repo in result["data"]] == ["acme/widget"]
        assert result["data"][0]["external_id"] == "{a1b2c3d4-0000-0000-0000-000000000000}"
        assert responses.calls[0].request.headers["Authorization"].startswith("JWT ")

    def test_another_organizations_integration_is_not_found(self) -> None:
        other_organization = self.create_organization()

        with pytest.raises(InstallationNotFound):
            new_installation(other_organization.id, self.integration.id, referrer="shared")

    def test_disabled_integration_is_inactive(self) -> None:
        integration = self.create_integration(
            organization=self.organization,
            provider="bitbucket",
            external_id="connect:5678",
            metadata={"shared_secret": "secret"},
            status=ObjectStatus.DISABLED,
        )

        with pytest.raises(InstallationInactive):
            new_installation(self.organization.id, integration.id, referrer="shared")
