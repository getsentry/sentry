from collections.abc import Mapping
from typing import Any
from unittest.mock import patch

from sentry.api.serializers.creator import serialize_creators
from sentry.models.dashboard import Dashboard
from sentry.service_accounts.identity import (
    SERVICE_ACCOUNT_USER_ID_OFFSET,
    public_user_id,
    service_account_email,
)
from sentry.service_accounts.models import ServiceAccount
from sentry.service_accounts.tokens import generate_token, stored_token_fields
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.options import override_options
from sentry.testutils.silo import cell_silo_test, control_silo_test


def create_account_with_token(test: APITestCase, scopes: list[str]) -> tuple[ServiceAccount, str]:
    account = test.create_service_account(
        organization=test.organization, name="Claude via MCP", scope_list=scopes
    )
    token = generate_token(test.organization.slug, "https://test-region.sentry.io")
    stored = stored_token_fields(token)
    test.create_service_account_token(
        service_account=account,
        organization_id=test.organization.id,
        name="mcp",
        token_hashed=stored.token_hashed,
        token_last_characters=stored.token_last_characters,
        scope_list=scopes,
        created_by=test.user,
    )
    return account, token


@control_silo_test
class WhoAmITest(APITestCase):
    """The "who am I" calls the Sentry MCP and CLI make, with a service account token."""

    def setUp(self) -> None:
        super().setUp()
        self.service_account, self.token = create_account_with_token(self, ["org:read"])

    def get(self, path: str) -> Any:
        return self.client.get(path, HTTP_AUTHORIZATION=f"Bearer {self.token}")

    def assert_is_account(self, data: Mapping[str, Any]) -> None:
        assert data["id"] == public_user_id(self.service_account.id)
        assert data["kind"] == "service_account"
        assert data["name"] == "Claude via MCP"
        assert data["email"] == service_account_email(self.service_account.id)

    def test_auth_index(self) -> None:
        response = self.get("/api/0/auth/")
        assert response.status_code == 200, response.content
        self.assert_is_account(response.data)

    def test_account_deleted_after_authentication(self) -> None:
        with patch(
            "sentry.service_accounts.identity.viewer_service_account_id",
            return_value=self.service_account.id + 1,
        ):
            assert self.get("/api/0/auth/").status_code == 401

    def test_index(self) -> None:
        response = self.get("/api/0/")
        assert response.status_code == 200, response.content
        self.assert_is_account(response.data["user"])

    def test_users_me(self) -> None:
        response = self.get("/api/0/users/me/")
        assert response.status_code == 200, response.content
        self.assert_is_account(response.data)

    def test_personal_endpoints_still_need_a_user(self) -> None:
        assert self.get("/api/0/users/me/emails/").status_code == 403
        assert self.get(f"/api/0/users/{self.user.id}/").status_code == 403

    def test_users_by_own_id(self) -> None:
        response = self.get(f"/api/0/users/{public_user_id(self.service_account.id)}/")
        assert response.status_code == 200, response.content
        self.assert_is_account(response.data)

    def test_users_by_another_accounts_id(self) -> None:
        other = self.create_service_account(organization=self.organization, scope_list=[])
        assert self.get(f"/api/0/users/{public_user_id(other.id)}/").status_code == 403

    def test_users_by_unknown_account_id(self) -> None:
        assert self.get(f"/api/0/users/{public_user_id(10**9)}/").status_code == 404

    def test_person_cannot_read_an_account(self) -> None:
        self.login_as(self.user)
        url = f"/api/0/users/{public_user_id(self.service_account.id)}/"
        assert self.client.get(url).status_code == 403

    @override_options({"staff.ga-rollout": True})
    def test_users_by_out_of_range_id(self) -> None:
        assert (
            self.get(f"/api/0/users/{SERVICE_ACCOUNT_USER_ID_OFFSET + 2**63}/").status_code == 403
        )

    def test_staff_cannot_write_to_an_account(self) -> None:
        staff = self.create_user(is_staff=True)
        self.login_as(staff, staff=True)
        url = f"/api/0/users/{public_user_id(self.service_account.id)}/"
        assert self.client.put(url, {"name": "renamed"}).status_code == 404
        assert self.client.delete(url).status_code == 404

    @override_options({"staff.ga-rollout": True})
    def test_superuser_reads_an_account(self) -> None:
        superuser = self.create_user(is_superuser=True)
        self.login_as(superuser, superuser=True)
        response = self.client.get(f"/api/0/users/{public_user_id(self.service_account.id)}/")
        assert response.status_code == 200, response.content
        self.assert_is_account(response.data)

    @override_options({"staff.ga-rollout": True})
    def test_staff_reads_an_account(self) -> None:
        staff = self.create_user(is_staff=True)
        self.login_as(staff, staff=True)
        response = self.client.get(f"/api/0/users/{public_user_id(self.service_account.id)}/")
        assert response.status_code == 200, response.content
        self.assert_is_account(response.data)


@cell_silo_test
class CreatedByTest(APITestCase):
    """Rows a service account creates name it as their creator, in the user shape."""

    def setUp(self) -> None:
        super().setUp()
        self.service_account, self.token = create_account_with_token(
            self, ["org:read", "org:write"]
        )

    def assert_is_account(self, data: Mapping[str, Any]) -> None:
        assert data["id"] == public_user_id(self.service_account.id)
        assert data["kind"] == "service_account"
        assert data["name"] == "Claude via MCP"

    def test_mixed_creators(self) -> None:
        human = Dashboard(id=1, created_by_id=self.user.id)
        account = Dashboard(id=2, created_by_service_account_id=self.service_account.id)
        token = Dashboard(id=3, created_by_org_auth_token_id=1)
        unowned = Dashboard(id=4)

        creators = serialize_creators([human, account, token, unowned], as_user=self.user)

        person = creators[human]
        assert person is not None
        assert person["kind"] == "user"
        assert person["id"] == str(self.user.id)
        agent = creators[account]
        assert agent is not None
        self.assert_is_account(agent)
        assert creators[token] is None
        assert creators[unowned] is None

    def test_service_account_creators_skip_user_rpc(self) -> None:
        dashboard = Dashboard(id=1, created_by_service_account_id=self.service_account.id)
        with patch("sentry.api.serializers.creator.user_service") as service:
            creator = serialize_creators([dashboard])[dashboard]
        service.serialize_many.assert_not_called()
        assert creator is not None
        self.assert_is_account(creator)

    def test_human_creators_skip_replica_query(self) -> None:
        dashboard = Dashboard(id=1, created_by_id=self.user.id)
        with patch(
            "sentry.service_accounts.identity.ServiceAccountReplica.objects.filter"
        ) as lookup:
            creator = serialize_creators([dashboard])[dashboard]
        lookup.assert_not_called()
        assert creator is not None
        assert creator["id"] == str(self.user.id)

    def test_dashboard(self) -> None:
        path = f"/api/0/organizations/{self.organization.slug}/dashboards/"
        response = self.client.post(
            path, {"title": "Errors"}, format="json", HTTP_AUTHORIZATION=f"Bearer {self.token}"
        )
        assert response.status_code == 201, response.content
        self.assert_is_account(response.data["createdBy"])

        self.login_as(self.user)
        listed = self.client.get(path)
        assert listed.status_code == 200, listed.content
        (dashboard,) = [d for d in listed.data if d["title"] == "Errors"]
        self.assert_is_account(dashboard["createdBy"])
        details = self.client.get(f"{path}{response.data['id']}/")
        self.assert_is_account(details.data["createdBy"])
