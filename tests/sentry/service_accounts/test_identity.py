from collections.abc import Mapping
from typing import Any
from unittest.mock import patch

from sentry.service_accounts.tokens import generate_token, stored_token_fields
from sentry.testutils.cases import APITestCase
from sentry.testutils.silo import control_silo_test


@control_silo_test
class WhoAmITest(APITestCase):
    """The "who am I" calls the Sentry MCP and CLI make, with a service account token."""

    def setUp(self) -> None:
        super().setUp()
        self.service_account = self.create_service_account(
            organization=self.organization, name="Claude via MCP", scope_list=["org:read"]
        )
        self.token = generate_token(self.organization.slug, "https://test-region.sentry.io")
        stored = stored_token_fields(self.token)
        self.create_service_account_token(
            service_account=self.service_account,
            organization_id=self.organization.id,
            name="mcp",
            token_hashed=stored.token_hashed,
            token_last_characters=stored.token_last_characters,
            scope_list=["org:read"],
            created_by=self.user,
        )

    def get(self, path: str) -> Any:
        return self.client.get(path, HTTP_AUTHORIZATION=f"Bearer {self.token}")

    def assert_is_account(self, data: Mapping[str, Any]) -> None:
        assert data["id"] == str(self.service_account.public_user_id)
        assert data["kind"] == "service_account"
        assert data["name"] == "Claude via MCP"
        assert data["email"] == (
            f"service-account-{self.service_account.public_user_id}@service-accounts.sentry.invalid"
        )
        # The account's own id never shows.
        assert str(self.service_account.id) not in data["email"]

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

    def test_personal_endpoints_still_need_a_user(self) -> None:
        # The CLI's whoami falls back from `/users/me/` to `/auth/` on this 403.
        assert self.get("/api/0/users/me/").status_code == 403
        assert self.get("/api/0/users/me/emails/").status_code == 403
        assert self.get(f"/api/0/users/{self.user.id}/").status_code == 403
