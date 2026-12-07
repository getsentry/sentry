import responses
from scm.actions import get_repository
from scm.types import GetRepositoryProtocol

from sentry.scm.factory import new, uses_scm_platform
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
