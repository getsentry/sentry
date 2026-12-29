from django.test import override_settings
from rest_framework.test import APIClient

from sentry.seer import agent_token
from sentry.silo.base import SiloMode
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.helpers.roles import granular_roles_granting
from sentry.testutils.silo import assume_test_silo_mode

SECRET = "test-seer-api-shared-secret-thirty-two-bytes!"
FLAG = "organizations:seer-agent-token-flow"


class OrganizationUserDetailsTest(APITestCase):
    endpoint = "sentry-api-0-organization-user-details"

    def setUp(self) -> None:
        self.owner_user = self.create_user("foo@localhost", username="foo")
        self.user = self.create_user("bar@localhost", username="bar")

        self.org = self.create_organization(owner=self.owner_user)
        self.member = self.create_member(organization=self.org, user=self.user)

        self.login_as(user=self.owner_user)

    def test_gets_info_for_user_in_org(self) -> None:
        response = self.get_success_response(self.org.slug, self.user.id)

        assert response.data["id"] == str(self.user.id)
        assert response.data["email"] == self.user.email

    @override_settings(SEER_API_SHARED_SECRET=SECRET)
    def test_agent_token_gets_info_for_user_in_org(self) -> None:
        token, _ = agent_token.encode_agent_token(
            user_id=self.owner_user.id,
            organization_id=self.org.id,
            scopes=["member:read", "org:read"],
            session_id="s1",
        )
        client = APIClient()

        with self.feature(FLAG):
            response = client.get(
                f"/api/0/organizations/{self.org.slug}/users/{self.user.id}/",
                HTTP_AUTHORIZATION=f"Bearer {token}",
            )

        assert response.status_code == 200, response.content
        assert response.data["id"] == str(self.user.id)
        assert response.data["email"] == self.user.email

    def test_cannot_access_info_if_user_not_in_org(self) -> None:
        user = self.create_user("meep@localhost", username="meep")

        self.get_error_response(self.org.slug, user.id, status_code=404)

    def test_bad_user_id(self) -> None:
        # A hardcoded ID can match a user created in setUp, since user IDs come from a
        # sequence shared by every test. setUp creates the newest users, so the next ID
        # is unused.
        missing_user_id = max(self.owner_user.id, self.user.id) + 1
        self.get_error_response(self.org.slug, missing_user_id, status_code=404)
        self.get_error_response(self.org.slug, "not_valid", status_code=400)

    def test_does_not_expose_secondary_emails(self) -> None:
        """VULN-720: secondary emails should not be visible to other org members."""
        self.create_useremail(self.owner_user, email="secondary@example.com", is_verified=True)

        # Request as a regular member, not the owner themselves
        self.login_as(user=self.user)
        response = self.get_success_response(self.org.slug, self.owner_user.id)

        assert response.data["email"] == self.owner_user.email
        assert response.data["emails"] == []


class OrganizationUserDetailsMembershipScopeTest(APITestCase):
    endpoint = "sentry-api-0-organization-user-details"

    def setUp(self) -> None:
        self.other_user = self.create_user("other@localhost")
        self.create_member(organization=self.organization, user=self.other_user)

    def _use_token(self, scope_list: list[str]) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.client.logout()
            token = self.create_user_auth_token(user=self.user, scope_list=scope_list)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token.token}")

    @with_feature("organizations:granular-permission-scopes")
    @granular_roles_granting("membership:read")
    def test_membership_read_can_get_user(self) -> None:
        self._use_token(["membership:read"])
        response = self.get_success_response(self.organization.slug, self.other_user.id)
        assert response.data["id"] == str(self.other_user.id)
