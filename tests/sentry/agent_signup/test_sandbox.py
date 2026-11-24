from sentry.agent_signup.sandbox import SANDBOX_OPTION
from sentry.testutils.cases import APITestCase


class SandboxRestrictionTest(APITestCase):
    def setUp(self) -> None:
        self.login_as(self.user)
        self.url = f"/api/0/projects/{self.organization.slug}/{self.project.slug}/keys/"

    def test_normal_org_unaffected(self) -> None:
        response = self.client.post(self.url, {"name": "k"})
        assert response.status_code == 201

    def test_sandbox_blocks_writes(self) -> None:
        self.organization.update_option(SANDBOX_OPTION, True)
        response = self.client.post(self.url, {"name": "k"})
        assert response.status_code == 403
        assert "sandbox" in response.data["detail"]

    def test_sandbox_allows_reads(self) -> None:
        self.organization.update_option(SANDBOX_OPTION, True)
        assert self.client.get(self.url).status_code == 200

    def test_sandbox_blocks_member_invites(self) -> None:
        self.organization.update_option(SANDBOX_OPTION, True)
        response = self.client.post(
            f"/api/0/organizations/{self.organization.slug}/members/",
            {"email": "invitee@example.com", "orgRole": "member"},
        )
        assert response.status_code == 403
