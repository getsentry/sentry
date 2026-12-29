from datetime import UTC, datetime

import pytest
from django.core.exceptions import ValidationError

from sentry.hybridcloud.models.outbox import CellOutbox
from sentry.hybridcloud.outbox.category import OutboxCategory, OutboxScope
from sentry.models.organization import Organization
from sentry.models.orgauthtoken import OrgAuthToken, update_org_auth_token_last_used
from sentry.silo.base import SiloMode
from sentry.testutils.cases import TestCase
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import assume_test_silo_mode


class OrgAuthTokenTest(TestCase):
    def test_get_scopes(self) -> None:
        token = OrgAuthToken(scope_list=["project:read", "project:releases"])
        assert token.get_scopes() == ["project:read", "project:releases"]

    def test_has_scope(self) -> None:
        token = OrgAuthToken(scope_list=["project:read", "project:releases"])
        assert token.has_scope("project:read")
        assert token.has_scope("project:releases")
        assert not token.has_scope("project:write")

    def test_validate_scope(self) -> None:
        org = Organization(name="Test org", slug="test-org")
        token = OrgAuthToken(
            organization_id=org.id,
            name="test token",
            token_hashed="test-token",
            scope_list=["project:xxxx"],
        )

        with pytest.raises(
            ValidationError,
            match="project:xxxx is not a valid scope.",
        ):
            token.full_clean()

    def test_validate_scope_rejects_org_tokens(self) -> None:
        token = OrgAuthToken(
            organization_id=self.organization.id,
            name="test token",
            token_hashed="test-token",
            scope_list=["org:ci", "org:tokens"],
        )

        with pytest.raises(
            ValidationError,
            match="org:tokens cannot be granted to an org auth token.",
        ):
            token.full_clean()


class UpdateOrgAuthTokenLastUsed(TestCase):
    def test_creates_outboxes(self) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            token = OrgAuthToken.objects.create(
                organization_id=self.organization.id,
                name="test token",
                token_hashed="test-token",
                scope_list=["org:ci"],
            )
        update_org_auth_token_last_used(token, [])
        outbox = CellOutbox.objects.first()
        assert outbox
        assert outbox.category == OutboxCategory.ORGAUTHTOKEN_UPDATE_USED
        assert outbox.object_identifier == token.id
        assert outbox.shard_scope == OutboxScope.ORG_AUTH_TOKEN_SCOPE
        assert outbox.shard_identifier == token.id
        assert outbox.payload is not None
        assert outbox.payload["organization_id"] == self.organization.id
        assert outbox.payload["org_auth_token_id"] == token.id
        assert "date_last_used" in outbox.payload
        assert "project_last_used_id" in outbox.payload

    def test_create_outbox_debounce(self) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            token = OrgAuthToken.objects.create(
                organization_id=self.organization.id,
                name="test token",
                token_hashed="test-token",
                scope_list=["org:ci"],
            )
        update_org_auth_token_last_used(token, [])
        update_org_auth_token_last_used(token, [])
        assert CellOutbox.objects.count() == 1, "Should be debounced"

        update_org_auth_token_last_used(token, [123])
        assert CellOutbox.objects.count() == 2, "Different project ids create new outboxes"

    def _create_token(self, name: str) -> OrgAuthToken:
        with assume_test_silo_mode(SiloMode.CONTROL):
            return OrgAuthToken.objects.create(
                organization_id=self.organization.id,
                name=name,
                token_hashed=name,
                scope_list=["org:ci"],
            )

    def test_tokens_in_same_org_use_separate_shards(self) -> None:
        token1 = self._create_token("token-1")
        token2 = self._create_token("token-2")
        update_org_auth_token_last_used(token1, [])
        update_org_auth_token_last_used(token2, [])

        outboxes = list(CellOutbox.objects.all())
        assert len(outboxes) == 2
        assert {o.shard_identifier for o in outboxes} == {token1.id, token2.id}

    def test_legacy_org_scope_row_still_drains(self) -> None:
        token = self._create_token("token-legacy")
        last_used = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)
        # bulk_create skips save(), which would reject the old scope for this category.
        CellOutbox.objects.bulk_create(
            [
                CellOutbox(
                    shard_scope=OutboxScope.ORGANIZATION_SCOPE,
                    shard_identifier=self.organization.id,
                    category=OutboxCategory.ORGAUTHTOKEN_UPDATE_USED,
                    object_identifier=token.id,
                    payload={
                        "organization_id": self.organization.id,
                        "org_auth_token_id": token.id,
                        "date_last_used": last_used.isoformat(),
                        "project_last_used_id": None,
                    },
                )
            ]
        )

        with outbox_runner():
            pass

        assert not CellOutbox.objects.exists()
        with assume_test_silo_mode(SiloMode.CONTROL):
            token.refresh_from_db()
        assert token.date_last_used == last_used
