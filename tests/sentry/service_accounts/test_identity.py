from collections.abc import Mapping
from typing import Any
from unittest.mock import patch

from django.db import router

from sentry.service_accounts.identity import get_service_account
from sentry.service_accounts.models import ServiceAccount, reserve_public_user_id
from sentry.service_accounts.tokens import generate_token, stored_token_fields
from sentry.testutils.cases import APITestCase, TestCase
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
        assert data["id"] == str(self.service_account.public_user_id)
        assert data["kind"] == "service_account"
        assert data["name"] == "Claude via MCP"
        assert data["email"] == (
            f"service-account-{self.service_account.public_user_id}@service-accounts.sentry.invalid"
        )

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
        response = self.get(f"/api/0/users/{self.service_account.public_user_id}/")
        assert response.status_code == 200, response.content
        self.assert_is_account(response.data)

    def test_users_by_another_accounts_id(self) -> None:
        other = self.create_service_account(organization=self.organization, scope_list=[])
        assert self.get(f"/api/0/users/{other.public_user_id}/").status_code == 403

    def test_users_by_an_unused_public_id(self) -> None:
        # Nobody has a reserved id, so neither a user nor an account is found.
        unused = reserve_public_user_id(router.db_for_write(ServiceAccount))
        assert self.get(f"/api/0/users/{unused}/").status_code == 404

    def test_users_by_the_accounts_own_id(self) -> None:
        # Only the public id names the account in the user API: this finds no one, or a person.
        assert self.get(f"/api/0/users/{self.service_account.id}/").status_code in (403, 404)

    def test_person_cannot_read_an_account(self) -> None:
        self.login_as(self.user)
        url = f"/api/0/users/{self.service_account.public_user_id}/"
        assert self.client.get(url).status_code == 403

    @override_options({"staff.ga-rollout": True})
    def test_users_by_out_of_range_id(self) -> None:
        assert self.get(f"/api/0/users/{2**63 + 1}/").status_code == 404

    def test_staff_cannot_write_to_an_account(self) -> None:
        staff = self.create_user(is_staff=True)
        self.login_as(staff, staff=True)
        url = f"/api/0/users/{self.service_account.public_user_id}/"
        assert self.client.put(url, {"name": "renamed"}).status_code == 404
        assert self.client.delete(url).status_code == 404

    @override_options({"staff.ga-rollout": True})
    def test_superuser_reads_an_account(self) -> None:
        superuser = self.create_user(is_superuser=True)
        self.login_as(superuser, superuser=True)
        response = self.client.get(f"/api/0/users/{self.service_account.public_user_id}/")
        assert response.status_code == 200, response.content
        self.assert_is_account(response.data)

    @override_options({"staff.ga-rollout": True})
    def test_staff_reads_an_account(self) -> None:
        staff = self.create_user(is_staff=True)
        self.login_as(staff, staff=True)
        response = self.client.get(f"/api/0/users/{self.service_account.public_user_id}/")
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
        assert data["id"] == str(self.service_account.public_user_id)
        assert data["kind"] == "service_account"
        assert data["name"] == "Claude via MCP"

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


@control_silo_test
class GetServiceAccountTest(TestCase):
    def test_only_the_public_id_finds_the_account(self) -> None:
        account = self.create_service_account(organization=self.organization)
        assert get_service_account(self.organization.id, str(account.public_user_id)) == account
        assert account.id != account.public_user_id
        assert get_service_account(self.organization.id, str(account.id)) is None

    def test_only_the_orgs_active_accounts(self) -> None:
        account = self.create_service_account(organization=self.organization)
        other = self.create_organization()
        assert get_service_account(other.id, account.public_user_id) is None
        account.deactivate()
        assert get_service_account(self.organization.id, account.public_user_id) is None
        assert get_service_account(self.organization.id, "me") is None
        assert get_service_account(self.organization.id, 2**63 + 1) is None
