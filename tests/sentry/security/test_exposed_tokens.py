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
from sentry.models.apiauthorization import ApiAuthorization
from sentry.models.apigrant import ApiGrant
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
from sentry.security.models.exposedtokenrevocation import (
    ExposedTokenAction,
    ExposedTokenCredential,
    ExposedTokenKind,
    ExposedTokenNotificationStatus,
    ExposedTokenRevocation,
)
from sentry.sentry_apps.models.sentry_app import SentryApp
from sentry.sentry_apps.models.sentry_app_installation import SentryAppInstallation
from sentry.sentry_apps.models.sentry_app_installation_token import SentryAppInstallationToken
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

    def test_unknown_app_and_integration_prefixes_are_not_found(self) -> None:
        results = self.revoke(
            [
                ExposedToken.from_hashes("sntrya_", [hash_token("sntrya_reported")]),
                ExposedToken.from_hashes("sntryi_", [hash_token("sntryi_reported")]),
            ]
        )

        assert [(r.token_type, r.outcome) for r in results] == [
            ("sntrya_", Outcome.NOT_FOUND),
            ("sntryi_", Outcome.NOT_FOUND),
        ]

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


@control_silo_test
class RevokeExposedAppTokensTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.organization = self.create_organization(owner=self.user)

    def revoke(self, *plaintexts: str, dry_run: bool = False) -> list[TokenResult]:
        # Partners report hashes, so app tokens arrive as unprefixed personal tokens.
        exposed = [ExposedToken.from_hashes("sntryu_", [hash_token(p)]) for p in plaintexts]
        with outbox_runner():
            return revoke_exposed_tokens(
                exposed, reference="partner:truffle:2024-03-01", source="github", dry_run=dry_run
            )

    def create_internal_token(self, provider: str | None = None) -> tuple[SentryApp, ApiToken]:
        app = self.create_internal_integration(organization=self.organization, name="deploy-bot")
        if provider is not None:
            self.create_sentry_app_installation_for_provider(
                sentry_app_id=app.id, organization_id=self.organization.id, provider=provider
            )
        with outbox_runner():
            token = self.create_internal_integration_token(user=self.user, internal_integration=app)
        return app, token

    def create_public_installation(self) -> SentryAppInstallation:
        self.vendor = self.create_organization(name="Vendor")
        app = self.create_sentry_app(organization=self.vendor, name="Vendor App", published=True)
        with outbox_runner():
            install = self.create_sentry_app_installation(
                organization=self.organization, slug=app.slug, user=self.user
            )
        assert install.api_token is not None
        return install

    def create_oauth_token(self, *, public: bool) -> ApiToken:
        kwargs = {"client_secret": None} if public else {}
        application = self.create_api_application(owner=self.create_user(), **kwargs)
        with outbox_runner():
            token = ApiToken.objects.create(
                user=self.user,
                application=application,
                scope_list=["org:read"],
                scoping_organization_id=self.organization.id,
            )
            ApiToken.objects.create(
                user=self.user,
                application=application,
                scoping_organization_id=self.organization.id,
            )
        ApiGrant.objects.create(
            user=self.user,
            application=application,
            redirect_uri="https://example.com/callback",
            organization_id=self.organization.id,
        )
        ApiAuthorization.objects.create(
            user=self.user, application=application, organization_id=self.organization.id
        )
        return token

    def assert_authorization_deleted(self, token: ApiToken) -> None:
        mine = dict(user_id=self.user.id, application_id=token.application_id)
        assert not ApiToken.objects.filter(**mine).exists()
        assert not ApiGrant.objects.filter(**mine).exists()
        assert not ApiAuthorization.objects.filter(**mine).exists()
        with assume_test_silo_mode(SiloMode.CELL):
            assert not ApiTokenReplica.objects.filter(apitoken_id=token.id).exists()

    def test_deletes_internal_integration_token(self) -> None:
        app, token = self.create_internal_token()
        installation = SentryAppInstallation.objects.get(sentry_app=app)

        results = self.revoke(token.token)

        assert results == [
            TokenResult(
                "sntryi_",
                Outcome.REVOKED,
                organization_id=self.organization.id,
                token_kind=ExposedTokenKind.INTERNAL_INTEGRATION,
            )
        ]
        assert not ApiToken.objects.filter(id=token.id).exists()
        assert not SentryAppInstallationToken.objects.filter(api_token_id=token.id).exists()
        with assume_test_silo_mode(SiloMode.CELL):
            assert not ApiTokenReplica.objects.filter(apitoken_id=token.id).exists()
        # Only the exposed token is revoked; the integration stays installed.
        assert SentryAppInstallation.objects.filter(id=installation.id).exists()
        entry = AuditLogEntry.objects.get(
            organization_id=self.organization.id,
            event=audit_log.get_event_id("INTERNAL_INTEGRATION_REMOVE_TOKEN"),
        )
        assert entry.target_object == token.id
        assert entry.data == {
            "sentry_app": "deploy-bot",
            "sentry_app_installation_uuid": installation.uuid,
            "revoked_by": REVOKED_BY_LABEL,
            "reference": "partner:truffle:2024-03-01",
        }
        record = ExposedTokenRevocation.objects.get()
        assert (record.token_type, record.token_kind, record.action, record.credential) == (
            "sntryi_",
            ExposedTokenKind.INTERNAL_INTEGRATION,
            ExposedTokenAction.DELETED,
            ExposedTokenCredential.ACCESS,
        )
        assert (record.organization_id, record.user_id, record.created_by_id) == (
            self.organization.id,
            None,
            None,
        )
        assert (record.sentry_app_id, record.sentry_app_installation_id) == (
            app.id,
            installation.id,
        )
        assert record.token_hash == hash_token(token.token)
        assert record.notification_status == ExposedTokenNotificationStatus.PENDING

    def test_deletes_internal_integration_token_linked_only_from_its_installation(self) -> None:
        app = self.create_internal_integration(organization=self.organization, name="deploy-bot")
        installation = SentryAppInstallation.objects.get(sentry_app=app)
        assert app.proxy_user is not None
        with outbox_runner():
            token = ApiToken.objects.create(user=app.proxy_user, application=app.application)
            installation.update(api_token=token)

        results = self.revoke(token.token)

        assert [(r.outcome, r.token_kind) for r in results] == [
            (Outcome.REVOKED, ExposedTokenKind.INTERNAL_INTEGRATION)
        ]
        assert not ApiToken.objects.filter(id=token.id).exists()
        installation.refresh_from_db()
        assert installation.api_token_id is None

    def test_deletes_scim_token(self) -> None:
        _, token = self.create_internal_token(provider="okta_scim")

        results = self.revoke(token.token)

        assert [(r.token_type, r.outcome, r.token_kind) for r in results] == [
            ("sntryi_", Outcome.REVOKED, ExposedTokenKind.SCIM)
        ]
        assert not ApiToken.objects.filter(id=token.id).exists()
        assert ExposedTokenRevocation.objects.get().token_kind == ExposedTokenKind.SCIM

    def test_partnership_restricted_integration_token_is_skipped(self) -> None:
        app, token = self.create_internal_token()
        app.update(metadata={"partnership_restricted": True})

        results = self.revoke(token.token)

        assert [r.outcome for r in results] == [Outcome.SKIPPED_UNSUPPORTED]
        assert ApiToken.objects.filter(id=token.id).exists()
        assert not ExposedTokenRevocation.objects.exists()

    def test_expires_public_integration_token_without_deleting_it(self) -> None:
        install = self.create_public_installation()
        token = install.api_token
        assert token is not None

        results = self.revoke(token.token)

        assert results == [
            TokenResult(
                "sntryi_",
                Outcome.REVOKED,
                # The vendor that owns the integration, not the installing org.
                organization_id=self.vendor.id,
                token_kind=ExposedTokenKind.PUBLIC_INTEGRATION,
            )
        ]
        token.refresh_from_db()
        assert token.is_expired()
        install.refresh_from_db()
        assert install.api_token_id == token.id
        # Expiring writes the token's outboxes, so the cells' replicas expire it too.
        with assume_test_silo_mode(SiloMode.CELL):
            assert ApiTokenReplica.objects.get(apitoken_id=token.id).is_expired()
        record = ExposedTokenRevocation.objects.get()
        assert (record.token_kind, record.action, record.organization_id) == (
            ExposedTokenKind.PUBLIC_INTEGRATION,
            ExposedTokenAction.EXPIRED,
            self.vendor.id,
        )
        assert record.sentry_app_installation_id == install.id
        assert not AuditLogEntry.objects.filter(
            event=audit_log.get_event_id("INTERNAL_INTEGRATION_REMOVE_TOKEN")
        ).exists()

    def test_expires_confidential_oauth_token(self) -> None:
        token = self.create_oauth_token(public=False)

        results = self.revoke(token.token)

        assert results == [
            TokenResult("sntrya_", Outcome.REVOKED, token_kind=ExposedTokenKind.OAUTH_CONFIDENTIAL)
        ]
        token.refresh_from_db()
        assert token.is_expired()
        with assume_test_silo_mode(SiloMode.CELL):
            assert ApiTokenReplica.objects.get(apitoken_id=token.id).is_expired()
        # The client keeps its authorization and refreshes with its secret.
        assert ApiAuthorization.objects.filter(user_id=self.user.id).exists()
        record = ExposedTokenRevocation.objects.get()
        assert (record.token_type, record.token_kind, record.action) == (
            "sntrya_",
            ExposedTokenKind.OAUTH_CONFIDENTIAL,
            ExposedTokenAction.EXPIRED,
        )
        assert (record.organization_id, record.user_id, record.created_by_id) == (
            None,
            self.user.id,
            self.user.id,
        )
        assert record.application_id == token.application_id
        assert record.scoping_organization_id == self.organization.id

    def test_deletes_public_oauth_authorization(self) -> None:
        token = self.create_oauth_token(public=True)

        results = self.revoke(token.token)

        assert results == [
            TokenResult("sntrya_", Outcome.REVOKED, token_kind=ExposedTokenKind.OAUTH_PUBLIC)
        ]
        self.assert_authorization_deleted(token)
        record = ExposedTokenRevocation.objects.get()
        assert (record.token_kind, record.action, record.credential) == (
            ExposedTokenKind.OAUTH_PUBLIC,
            ExposedTokenAction.DELETED,
            ExposedTokenCredential.ACCESS,
        )

    def test_oauth_refresh_token_deletes_the_authorization(self) -> None:
        for public in (False, True):
            token = self.create_oauth_token(public=public)
            assert token.refresh_token is not None

            results = self.revoke(token.refresh_token)

            assert [r.outcome for r in results] == [Outcome.REVOKED]
            self.assert_authorization_deleted(token)
            record = ExposedTokenRevocation.objects.get(token_id=token.id)
            assert (record.action, record.credential) == (
                ExposedTokenAction.DELETED,
                ExposedTokenCredential.REFRESH,
            )
            assert record.token_hash == hash_token(token.refresh_token)
            assert record.token_last_characters == token.refresh_token[-4:]

    def test_oauth_refresh_token_of_expired_token_still_deletes_the_authorization(self) -> None:
        token = self.create_oauth_token(public=False)
        assert token.refresh_token is not None
        with outbox_runner():
            token.update(expires_at=timezone.now() - timedelta(days=1))

        results = self.revoke(token.refresh_token)

        assert [r.outcome for r in results] == [Outcome.REVOKED]
        self.assert_authorization_deleted(token)

    def test_integration_refresh_token_is_recorded_and_left_alone(self) -> None:
        install = self.create_public_installation()
        token = install.api_token
        assert token is not None and token.refresh_token is not None

        results = self.revoke(token.refresh_token)

        assert [(r.outcome, r.token_kind) for r in results] == [
            (Outcome.ALREADY_INACTIVE, ExposedTokenKind.PUBLIC_INTEGRATION)
        ]
        token.refresh_from_db()
        assert not token.is_expired()
        record = ExposedTokenRevocation.objects.get()
        assert (record.action, record.credential, record.notification_status) == (
            ExposedTokenAction.NONE,
            ExposedTokenCredential.REFRESH,
            ExposedTokenNotificationStatus.NOT_NEEDED,
        )
        assert record.token_hash == hash_token(token.refresh_token)

    def test_rerun_finds_the_recorded_integration_refresh_token(self) -> None:
        install = self.create_public_installation()
        token = install.api_token
        assert token is not None and token.refresh_token is not None
        self.revoke(token.refresh_token)

        results = self.revoke(token.refresh_token)

        assert [(r.outcome, r.token_kind) for r in results] == [
            (Outcome.ALREADY_INACTIVE, ExposedTokenKind.PUBLIC_INTEGRATION)
        ]
        assert ExposedTokenRevocation.objects.count() == 1

    def test_dry_run_changes_nothing(self) -> None:
        _, internal = self.create_internal_token()
        _, scim = self.create_internal_token(provider="okta_scim")
        public = self.create_public_installation().api_token
        assert public is not None
        confidential = self.create_oauth_token(public=False)
        public_client = self.create_oauth_token(public=True)
        tokens = [internal, scim, public, confidential, public_client]

        results = self.revoke(*(t.token for t in tokens), dry_run=True)

        assert [(r.outcome, r.token_kind) for r in results] == [
            (Outcome.REVOKED, ExposedTokenKind.INTERNAL_INTEGRATION),
            (Outcome.REVOKED, ExposedTokenKind.SCIM),
            (Outcome.REVOKED, ExposedTokenKind.PUBLIC_INTEGRATION),
            (Outcome.REVOKED, ExposedTokenKind.OAUTH_CONFIDENTIAL),
            (Outcome.REVOKED, ExposedTokenKind.OAUTH_PUBLIC),
        ]
        for token in tokens:
            token.refresh_from_db()
            assert not token.is_expired()
        assert ApiAuthorization.objects.filter(user_id=self.user.id).count() == 2
        assert not ExposedTokenRevocation.objects.exists()
        assert not AuditLogEntry.objects.filter(
            event=audit_log.get_event_id("INTERNAL_INTEGRATION_REMOVE_TOKEN")
        ).exists()

    def test_expired_tokens_are_left_alone(self) -> None:
        _, internal = self.create_internal_token()
        public = self.create_public_installation().api_token
        assert public is not None
        confidential = self.create_oauth_token(public=False)
        public_client = self.create_oauth_token(public=True)
        tokens = [internal, public, confidential, public_client]
        with outbox_runner():
            for token in tokens:
                token.update(expires_at=timezone.now() - timedelta(days=1))

        results = self.revoke(*(t.token for t in tokens))

        assert [r.outcome for r in results] == [Outcome.ALREADY_INACTIVE] * 4
        assert ApiToken.objects.filter(id__in=[t.id for t in tokens]).count() == 4
        assert ApiAuthorization.objects.filter(user_id=self.user.id).count() == 2
        assert not ExposedTokenRevocation.objects.exists()

    def test_personal_token_refresh_token_is_not_a_match(self) -> None:
        # Legacy personal tokens got a refresh token they never use or show.
        with outbox_runner():
            token = ApiToken.objects.create(user=self.user)
        assert token.refresh_token is not None

        results = self.revoke(token.refresh_token)

        assert [r.outcome for r in results] == [Outcome.NOT_FOUND]
        assert ApiToken.objects.filter(id=token.id).exists()
        assert not ExposedTokenRevocation.objects.exists()

    def test_token_of_deleted_sentry_app_is_skipped(self) -> None:
        install = self.create_public_installation()
        token = install.api_token
        assert token is not None
        with unguarded_write(using=router.db_for_write(SentryApp)):
            SentryAppInstallation.objects.filter(id=install.id).update(date_deleted=timezone.now())
            SentryApp.objects.filter(id=install.sentry_app_id).update(date_deleted=timezone.now())

        results = self.revoke(token.token)

        assert [(r.outcome, r.token_kind) for r in results] == [
            (Outcome.SKIPPED_UNSUPPORTED, ExposedTokenKind.PUBLIC_INTEGRATION)
        ]
        token.refresh_from_db()
        assert not token.is_expired()
