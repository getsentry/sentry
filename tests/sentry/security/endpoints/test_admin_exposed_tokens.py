from typing import Any

from django.core import mail

from sentry.models.organizationmapping import OrganizationMapping
from sentry.models.orgauthtoken import OrgAuthToken
from sentry.security.endpoints.admin_exposed_tokens import MAX_TOKENS_PER_REQUEST
from sentry.security.models.exposedtokenrevocation import (
    ExposedTokenNotificationStatus,
    ExposedTokenRevocation,
)
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.options import override_options
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import control_silo_test
from sentry.utils.security.orgauthtoken_token import generate_token, hash_token

REFERENCE = "SEC-1234"


@control_silo_test
class AdminExposedTokensTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.staff_user = self.create_user(is_staff=True)
        self.enterContext(
            override_options(
                {
                    "security.exposed-tokens.admin-user-ids": [self.staff_user.id],
                    "system.security-email": "support@sentry.io",
                }
            )
        )
        self.login_as(self.staff_user, staff=True)
        self.owner = self.create_user(email="owner@example.com")
        self.organization = self.create_organization(owner=self.owner)
        plaintext = generate_token(self.organization.slug, "https://us.sentry.io")
        self.digest = hash_token(plaintext)
        with outbox_runner():
            self.token = self.create_org_auth_token(
                organization_id=self.organization.id,
                name="ci",
                token_hashed=self.digest,
                token_last_characters=plaintext[-4:],
                scope_list=["org:ci"],
            )

    def revoke(self, *, dry_run: bool, status_code: int = 200, **data: object) -> Any:
        body = {
            "reference": REFERENCE,
            "dry_run": dry_run,
            "tokens": [{"type": "sntrys_", "hashes": [self.digest]}],
            **data,
        }
        with outbox_runner():
            response = self.client.post(
                "/api/0/internal/security/exposed-tokens/revoke/", data=body, format="json"
            )
        assert response.status_code == status_code, response.content
        return response.data

    def test_dry_run_then_revoke_then_notify(self) -> None:
        dry = self.revoke(dry_run=True)
        assert dry["results"] == [
            {
                "outcome": "revoked",
                "tokenType": "sntrys_",
                "organizationId": self.organization.id,
                "cell": OrganizationMapping.objects.get(
                    organization_id=self.organization.id
                ).cell_name,
            }
        ]
        assert OrgAuthToken.objects.get(id=self.token.id).date_deactivated is None

        self.revoke(dry_run=False, source_note="scanner")
        assert OrgAuthToken.objects.get(id=self.token.id).date_deactivated is not None
        record = ExposedTokenRevocation.objects.get()
        assert record.token_hash == self.digest
        assert record.source == "scanner"
        assert not mail.outbox

        again = self.revoke(dry_run=False)
        assert [r["outcome"] for r in again["results"]] == ["already_inactive"]

        with self.tasks():
            response = self.client.post(
                "/api/0/internal/security/exposed-tokens/notices/",
                data={"reference": REFERENCE, "dry_run": False},
                format="json",
            )
        assert response.status_code == 200
        assert response.data == {"sent": 1, "noRecipients": 0, "failed": 0}
        assert [m.to for m in mail.outbox] == [["owner@example.com"]]
        assert (
            ExposedTokenRevocation.objects.get().notification_status
            == ExposedTokenNotificationStatus.SENT
        )

    def test_rejects_malformed_tokens_without_changing_anything(self) -> None:
        data = self.revoke(
            dry_run=False,
            status_code=400,
            tokens=[
                {"type": "sntrys_", "hashes": [self.digest]},
                {"type": "sntrys_", "hashes": ["sntrys_not-a-hash"]},
            ],
        )
        assert "tokens" in data
        assert OrgAuthToken.objects.get(id=self.token.id).date_deactivated is None

    def test_limits_tokens_per_request(self) -> None:
        tokens = [
            {"type": "sntrys_", "hashes": [hash_token(str(i))]}
            for i in range(MAX_TOKENS_PER_REQUEST + 1)
        ]
        self.revoke(dry_run=True, status_code=400, tokens=tokens)

    def test_staff_outside_the_allowlist_is_denied(self) -> None:
        other_staff = self.create_user(is_staff=True)
        self.login_as(other_staff, staff=True)
        self.revoke(dry_run=False, status_code=403)
        assert OrgAuthToken.objects.get(id=self.token.id).date_deactivated is None

    def test_allowlisted_user_without_active_staff_is_denied(self) -> None:
        self.login_as(self.staff_user)
        self.revoke(dry_run=False, status_code=403)
        assert OrgAuthToken.objects.get(id=self.token.id).date_deactivated is None
