from collections.abc import Generator
from contextlib import contextmanager
from datetime import timedelta
from typing import Any
from unittest.mock import Mock, patch

import pytest
from django.db import router
from django.utils import timezone

from sentry import audit_log
from sentry.hybridcloud.models import ApiTokenReplica, OrgAuthTokenReplica
from sentry.hybridcloud.models.outbox import OutboxFlushError, outbox_context
from sentry.models.apitoken import ApiToken
from sentry.models.auditlogentry import AuditLogEntry
from sentry.models.orgauthtoken import OrgAuthToken
from sentry.security.exposed_tokens import (
    REVOKED_BY_LABEL,
    ExposedToken,
    Outcome,
    TokenResult,
    revoke_exposed_tokens,
)
from sentry.security.models.exposedtokenrevocation import ExposedTokenRevocation
from sentry.service_accounts.models import ServiceAccountToken, ServiceAccountTokenReplica
from sentry.service_accounts.tokens import generate_token as generate_service_account_token
from sentry.service_accounts.tokens import stored_token_fields
from sentry.silo.base import SiloMode
from sentry.silo.safety import unguarded_write
from sentry.testutils.cases import TestCase
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import assume_test_silo_mode, control_silo_test
from sentry.utils.security.orgauthtoken_token import generate_token, hash_token

REGION_URL = "https://us.sentry.io"


@control_silo_test
class RevokeExposedTokensTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.organization = self.create_organization(owner=self.user)

    def create_org_token(self, **kwargs: object) -> tuple[str, OrgAuthToken]:
        plaintext = generate_token(self.organization.slug, REGION_URL)
        with outbox_runner():
            token = self.create_org_auth_token(
                organization_id=self.organization.id,
                name="ci",
                token_hashed=hash_token(plaintext),
                token_last_characters=plaintext[-4:],
                scope_list=["org:ci"],
                **kwargs,
            )
        return plaintext, token

    def create_sa_token(self) -> tuple[str, ServiceAccountToken]:
        service_account = self.create_service_account(organization=self.organization)
        plaintext = generate_service_account_token(self.organization.slug, REGION_URL)
        stored = stored_token_fields(plaintext)
        with outbox_runner():
            token = self.create_service_account_token(
                service_account=service_account,
                organization_id=self.organization.id,
                name="deploys",
                token_hashed=stored.token_hashed,
                token_last_characters=stored.token_last_characters,
                scope_list=["org:read"],
            )
        return plaintext, token

    def create_user_token(self) -> tuple[str, ApiToken]:
        with outbox_runner():
            token = self.create_user_auth_token(self.user, scope_list=["org:read"])
        return token.plaintext_token, token

    def revoke(
        self, tokens: list[str | ExposedToken], *, dry_run: bool = False
    ) -> list[TokenResult]:
        exposed = [ExposedToken.from_plaintext(t) if isinstance(t, str) else t for t in tokens]
        with outbox_runner():
            return revoke_exposed_tokens(
                exposed, reference="SEC-1234", source="scanner report", dry_run=dry_run
            )

    def test_revokes_org_token_everywhere(self) -> None:
        plaintext, token = self.create_org_token()

        results = self.revoke([plaintext])

        assert results == [
            TokenResult("sntrys_", Outcome.REVOKED, organization_id=self.organization.id)
        ]
        token.refresh_from_db()
        assert token.date_deactivated is not None
        with assume_test_silo_mode(SiloMode.CELL):
            replica = OrgAuthTokenReplica.objects.get(orgauthtoken_id=token.id)
        entry = AuditLogEntry.objects.get(
            organization_id=self.organization.id,
            event=audit_log.get_event_id("ORGAUTHTOKEN_REMOVE"),
        )
        assert replica.date_deactivated is not None
        assert entry.target_object == token.id
        assert entry.data["revoked_by"] == REVOKED_BY_LABEL
        assert entry.data["reference"] == "SEC-1234"

        record = ExposedTokenRevocation.objects.get()
        assert record.token_hash == token.token_hashed
        assert record.token_type == "sntrys_"
        assert record.token_id == token.id
        assert record.organization_id == self.organization.id
        assert record.source == "scanner report"
        assert record.token_name == "ci"
        assert record.scopes == ["org:ci"]
        assert record.token_date_added == token.date_added

    def test_revokes_service_account_token_everywhere(self) -> None:
        plaintext, token = self.create_sa_token()

        results = self.revoke([plaintext])

        assert results == [
            TokenResult("sntrym_", Outcome.REVOKED, organization_id=self.organization.id)
        ]
        token.refresh_from_db()
        assert token.date_deactivated is not None
        with assume_test_silo_mode(SiloMode.CELL):
            replica = ServiceAccountTokenReplica.objects.get(token_id=token.id)
        entry = AuditLogEntry.objects.get(
            organization_id=self.organization.id,
            event=audit_log.get_event_id("SERVICE_ACCOUNT_TOKEN_REMOVE"),
        )
        assert replica.date_deactivated is not None
        assert entry.data["revoked_by"] == REVOKED_BY_LABEL
        assert ExposedTokenRevocation.objects.get().token_id == token.id

    def create_sa_oauth_token(self, **kwargs: object) -> tuple[str, str, ServiceAccountToken]:
        service_account = self.create_service_account(organization=self.organization)
        access_token = generate_service_account_token(self.organization.slug, REGION_URL)
        refresh_token = generate_service_account_token(self.organization.slug, REGION_URL)
        stored = stored_token_fields(access_token)
        with outbox_runner():
            token = self.create_service_account_token(
                service_account=service_account,
                organization_id=self.organization.id,
                name="Sentry MCP",
                token_hashed=stored.token_hashed,
                token_last_characters=stored.token_last_characters,
                scope_list=["org:read"],
                application=self.create_api_application(),
                refresh_token_hashed=hash_token(refresh_token),
                **kwargs,
            )
        return access_token, refresh_token, token

    def test_revokes_service_account_oauth_token_from_its_refresh_token(self) -> None:
        _, refresh_token, token = self.create_sa_oauth_token()

        results = self.revoke([refresh_token])

        assert results == [
            TokenResult("sntrym_", Outcome.REVOKED, organization_id=self.organization.id)
        ]
        token.refresh_from_db()
        assert token.date_deactivated is not None
        with assume_test_silo_mode(SiloMode.CELL):
            replica = ServiceAccountTokenReplica.objects.get(token_id=token.id)
        assert replica.date_deactivated is not None
        assert ExposedTokenRevocation.objects.get().token_hash == hash_token(refresh_token)

    def test_revokes_expired_service_account_oauth_token(self) -> None:
        # The access token expired, but the refresh token can still mint a new one.
        access_token, _, token = self.create_sa_oauth_token(
            date_expires=timezone.now() - timedelta(days=1)
        )

        results = self.revoke([access_token])

        assert results == [
            TokenResult("sntrym_", Outcome.REVOKED, organization_id=self.organization.id)
        ]
        token.refresh_from_db()
        assert token.date_deactivated is not None

    def test_token_of_deactivated_service_account_is_left_alone(self) -> None:
        plaintext, token = self.create_sa_token()
        with outbox_runner():
            token.service_account.update(is_active=False)

        results = self.revoke([plaintext])

        assert [r.outcome for r in results] == [Outcome.ALREADY_INACTIVE]
        assert not ExposedTokenRevocation.objects.exists()

    def test_deletes_user_token_everywhere(self) -> None:
        plaintext, token = self.create_user_token()

        results = self.revoke([plaintext])

        assert results == [TokenResult("sntryu_", Outcome.REVOKED)]
        assert not ApiToken.objects.filter(id=token.id).exists()
        with assume_test_silo_mode(SiloMode.CELL):
            assert not ApiTokenReplica.objects.filter(apitoken_id=token.id).exists()
        record = ExposedTokenRevocation.objects.get()
        assert record.token_id == token.id
        assert record.user_id == self.user.id
        assert record.organization_id is None

    def test_matches_user_token_reported_without_prefix(self) -> None:
        plaintext, token = self.create_user_token()

        results = self.revoke([plaintext.removeprefix("sntryu_")])

        assert [r.outcome for r in results] == [Outcome.REVOKED]
        assert not ApiToken.objects.filter(id=token.id).exists()

    def test_dry_run_changes_nothing(self) -> None:
        org_plaintext, org_token = self.create_org_token()
        user_plaintext, user_token = self.create_user_token()

        results = self.revoke([org_plaintext, user_plaintext], dry_run=True)

        assert [r.outcome for r in results] == [Outcome.REVOKED, Outcome.REVOKED]
        org_token.refresh_from_db()
        assert org_token.date_deactivated is None
        assert ApiToken.objects.filter(id=user_token.id).exists()
        assert not ExposedTokenRevocation.objects.exists()
        assert not AuditLogEntry.objects.filter(organization_id=self.organization.id).exists()

    def test_inactive_and_unknown_tokens_are_left_alone(self) -> None:
        deactivated, _ = self.create_org_token(date_deactivated=timezone.now())
        unknown = generate_token(self.organization.slug, REGION_URL)

        results = self.revoke([deactivated, unknown])

        assert [r.outcome for r in results] == [Outcome.ALREADY_INACTIVE, Outcome.NOT_FOUND]
        assert not ExposedTokenRevocation.objects.exists()

    def test_app_and_integration_tokens_are_skipped(self) -> None:
        application = self.create_api_application(owner=self.user)
        with outbox_runner():
            app_token = self.create_user_auth_token(self.user, application=application)
        internal_integration = self.create_internal_integration(
            organization=self.organization, name="deploy-bot"
        )
        integration_token = self.create_internal_integration_token(
            user=self.user, internal_integration=internal_integration
        )
        app_plaintext = app_token.plaintext_token
        integration_plaintext = integration_token.plaintext_token

        results = self.revoke(
            [app_plaintext, integration_plaintext, "sntrya_reported", "sntryi_reported"]
        )

        assert [r.outcome for r in results] == [Outcome.SKIPPED_UNSUPPORTED] * 4
        assert ApiToken.objects.filter(id__in=[app_token.id, integration_token.id]).count() == 2
        assert not ExposedTokenRevocation.objects.exists()

    def test_rerun_is_idempotent(self) -> None:
        plaintext, _ = self.create_org_token()

        first = self.revoke([plaintext])
        second = self.revoke([plaintext])

        assert [r.outcome for r in first] == [Outcome.REVOKED]
        assert [r.outcome for r in second] == [Outcome.ALREADY_INACTIVE]
        assert ExposedTokenRevocation.objects.count() == 1
        assert (
            AuditLogEntry.objects.filter(
                event=audit_log.get_event_id("ORGAUTHTOKEN_REMOVE")
            ).count()
            == 1
        )

    def test_deletes_legacy_user_token_without_hash(self) -> None:
        plaintext, token = self.create_user_token()
        with outbox_runner():
            ApiToken.objects.filter(id=token.id).update(hashed_token=None)

        results = self.revoke([plaintext])

        assert [r.outcome for r in results] == [Outcome.REVOKED]
        assert not ApiToken.objects.filter(id=token.id).exists()
        assert ExposedTokenRevocation.objects.get().token_hash == hash_token(plaintext)

    def test_deletes_both_forms_of_a_legacy_user_token(self) -> None:
        _, unprefixed_token = self.create_user_token()
        prefixed_plaintext, prefixed_token = self.create_user_token()
        secret = prefixed_plaintext.removeprefix("sntryu_")
        with outbox_runner():
            ApiToken.objects.filter(id=unprefixed_token.id).update(token=secret, hashed_token=None)

        results = self.revoke([prefixed_plaintext])

        assert [r.outcome for r in results] == [Outcome.REVOKED]
        assert not ApiToken.objects.filter(id__in=[unprefixed_token.id, prefixed_token.id]).exists()
        assert ExposedTokenRevocation.objects.count() == 2

    def test_surrounding_whitespace_is_ignored(self) -> None:
        plaintext, _ = self.create_org_token()

        results = self.revoke([f"  {plaintext}\n"])

        assert [r.outcome for r in results] == [Outcome.REVOKED]

    def test_both_forms_of_a_user_token_are_equal(self) -> None:
        assert ExposedToken.from_plaintext(" sntryu_abc ") == ExposedToken.from_plaintext("abc")
        assert ExposedToken.from_plaintext("sntrys_abc") != ExposedToken.from_plaintext(
            "sntrys_abd"
        )

    def test_revokes_org_token_from_its_hash(self) -> None:
        plaintext, token = self.create_org_token()

        results = self.revoke([ExposedToken.from_hashes("sntrys_", [hash_token(plaintext)])])

        assert results == [
            TokenResult("sntrys_", Outcome.REVOKED, organization_id=self.organization.id)
        ]
        token.refresh_from_db()
        assert token.date_deactivated is not None
        assert ExposedTokenRevocation.objects.get().token_hash == token.token_hashed

    def test_revokes_service_account_token_from_its_hash(self) -> None:
        plaintext, token = self.create_sa_token()

        results = self.revoke([ExposedToken.from_hashes("sntrym_", [hash_token(plaintext)])])

        assert [r.outcome for r in results] == [Outcome.REVOKED]
        token.refresh_from_db()
        assert token.date_deactivated is not None

    def test_deletes_user_token_from_the_hashes_of_both_forms(self) -> None:
        plaintext, token = self.create_user_token()
        secret = plaintext.removeprefix("sntryu_")

        results = self.revoke(
            [ExposedToken.from_hashes("sntryu_", [hash_token(secret), hash_token(plaintext)])]
        )

        assert [r.outcome for r in results] == [Outcome.REVOKED]
        assert not ApiToken.objects.filter(id=token.id).exists()

    def test_hashes_miss_legacy_user_token_without_hash(self) -> None:
        # Only the plaintext can match a token stored before hashing.
        plaintext, token = self.create_user_token()
        # Stands in for a token stored before hashing; replicas don't matter here.
        with unguarded_write(using=router.db_for_write(ApiToken)):
            ApiToken.objects.filter(id=token.id).update(hashed_token=None)

        results = self.revoke([ExposedToken.from_hashes("sntryu_", [hash_token(plaintext)])])

        assert [r.outcome for r in results] == [Outcome.NOT_FOUND]
        assert ApiToken.objects.filter(id=token.id).exists()

    def test_hashed_app_and_integration_tokens_are_skipped(self) -> None:
        results = self.revoke(
            [
                ExposedToken.from_hashes("sntrya_", [hash_token("sntrya_reported")]),
                ExposedToken.from_hashes("sntryi_", [hash_token("sntryi_reported")]),
            ]
        )

        assert [r.outcome for r in results] == [Outcome.SKIPPED_UNSUPPORTED] * 2

    def test_from_hashes_rejects_malformed_input(self) -> None:
        digest = hash_token("x")
        for token_type, hashes in (
            ("sntryx_", [digest]),
            ("sntrys_", []),
            ("sntrys_", [digest, hash_token("y")]),
            ("sntryu_", [digest, hash_token("y"), hash_token("z")]),
            ("sntrys_", [digest.upper()]),
            ("sntrys_", ["sntrys_plaintext"]),
        ):
            with pytest.raises(ValueError):
                ExposedToken.from_hashes(token_type, hashes)

    def test_expired_user_token_is_left_alone(self) -> None:
        plaintext, token = self.create_user_token()
        with outbox_runner():
            token.update(expires_at=timezone.now() - timedelta(days=1))

        results = self.revoke([plaintext])

        assert [r.outcome for r in results] == [Outcome.ALREADY_INACTIVE]
        assert ApiToken.objects.filter(id=token.id).exists()
        assert not ExposedTokenRevocation.objects.exists()

    def test_revocation_stands_when_outbox_flush_fails(self) -> None:
        plaintext, token = self.create_org_token()

        @contextmanager
        def flush_fails(inner: Any) -> Generator[None]:
            with outbox_context(inner, flush=False):
                yield
            raise OutboxFlushError("flush failed", outbox=Mock())

        with patch("sentry.security.exposed_tokens.outbox_context", flush_fails):
            results = self.revoke([plaintext])

        assert [r.outcome for r in results] == [Outcome.REVOKED]
        token.refresh_from_db()
        assert token.date_deactivated is not None
        assert ExposedTokenRevocation.objects.filter(token_id=token.id).exists()
