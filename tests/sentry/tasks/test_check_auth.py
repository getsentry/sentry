from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

from django.utils import timezone

from sentry.auth.exceptions import IdentityNotValid
from sentry.auth.providers.dummy import DummyProvider
from sentry.auth.services.access.service import access_service
from sentry.hybridcloud.models.outbox import ControlOutbox
from sentry.hybridcloud.outbox.category import OutboxCategory
from sentry.models.authidentity import AuthIdentity
from sentry.models.authprovider import AuthProvider
from sentry.models.organizationmember import OrganizationMember
from sentry.organizations.services.organization.serial import summarize_member
from sentry.silo.base import SiloMode
from sentry.tasks.auth.check_auth import (
    AUTH_CHECK_INTERVAL,
    AUTH_CHECK_SKEW,
    check_auth,
    check_auth_identity,
)
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.silo import assume_test_silo_mode, control_silo_test

FROZEN_NOW = datetime(2025, 1, 15, 12, tzinfo=UTC)


@control_silo_test
class CheckAuthTest(TestCase):
    @patch("sentry.tasks.auth.check_auth.check_auth_identities")
    def test_simple(self, mock_check_auth_identities: MagicMock) -> None:
        organization = self.create_organization(name="Test")
        user = self.create_user(email="bar@example.com")
        auth_provider = AuthProvider.objects.create(
            organization_id=organization.id, provider="dummy"
        )
        self.create_member(
            user_id=user.id, organization=organization, flags=OrganizationMember.flags["sso:linked"]
        )
        ai = AuthIdentity.objects.create(
            auth_provider=auth_provider, user=user, last_synced=timezone.now() - timedelta(days=1)
        )

        check_auth()

        updated_ai = AuthIdentity.objects.get(id=ai.id)
        assert updated_ai.last_synced != ai.last_synced
        assert updated_ai.last_verified == ai.last_verified

        mock_check_auth_identities.apply_async.assert_called_once_with(
            kwargs={"auth_identity_ids": [ai.id], "chunk_size": 100},
            expires=AUTH_CHECK_INTERVAL - AUTH_CHECK_SKEW,
        )

    def test_processes_recursively(self) -> None:
        organization = self.create_organization(name="Test")
        auth_provider = AuthProvider.objects.create(
            organization_id=organization.id, provider="dummy"
        )

        orig_timing = timezone.now() - timedelta(days=1)
        ais = [
            AuthIdentity.objects.create(
                auth_provider=auth_provider,
                user=self.create_user(),
                ident=f"user_{i}",
                last_synced=orig_timing,
                last_verified=orig_timing,
            )
            for i in range(10)
        ]

        for ai in ais:
            self.create_member(
                user_id=ai.user_id,
                organization=organization,
                flags=OrganizationMember.flags["sso:linked"],
            )

        with self.tasks():
            check_auth(chunk_size=3)

        for ai in ais:
            ai.refresh_from_db()
            assert ai.last_verified > orig_timing


@control_silo_test
class CheckAuthIdentityTest(TestCase):
    @patch("sentry.tasks.auth.check_auth.check_auth_identity")
    def test_simple(self, mock_check_auth_identity: MagicMock) -> None:
        organization = self.create_organization(name="Test")
        user = self.create_user(email="bar@example.com")
        auth_provider = AuthProvider.objects.create(
            organization_id=organization.id, provider="dummy"
        )
        om = self.create_member(
            user_id=user.id, organization=organization, flags=OrganizationMember.flags["sso:linked"]
        )

        ai = AuthIdentity.objects.create(
            auth_provider=auth_provider, user=user, last_verified=timezone.now() - timedelta(days=1)
        )

        with patch.object(DummyProvider, "refresh_identity") as mock_refresh_identity:
            mock_refresh_identity.side_effect = IdentityNotValid()
            check_auth_identity(auth_identity_id=ai.id)
            mock_refresh_identity.assert_called_once_with(ai)

        # because of an error, it should become inactive
        with assume_test_silo_mode(SiloMode.CELL):
            om.refresh_from_db()
        assert not om.flags["sso:linked"]
        assert om.flags["sso:invalid"]

        updated_ai = AuthIdentity.objects.get(id=ai.id)
        assert updated_ai.last_synced != ai.last_synced
        assert updated_ai.last_verified != ai.last_verified

    def _create_identity(
        self, flags: int, last_verified: datetime
    ) -> tuple[AuthIdentity, OrganizationMember]:
        organization = self.create_organization(name="Test")
        user = self.create_user(email="bar@example.com")
        auth_provider = AuthProvider.objects.create(
            organization_id=organization.id, provider="dummy"
        )
        member = self.create_member(user_id=user.id, organization=organization, flags=flags)
        identity = AuthIdentity.objects.create(
            auth_provider=auth_provider,
            user=user,
            last_verified=last_verified,
            last_synced=last_verified,
        )
        return identity, member

    def _is_sso_valid(self, identity: AuthIdentity, member: OrganizationMember) -> bool:
        with assume_test_silo_mode(SiloMode.CELL):
            member.refresh_from_db()
            summary = summarize_member(member)
        state = access_service.query_sso_state(
            organization_id=member.organization_id, is_super_user=False, member=summary
        )
        return state.is_valid

    def test_failed_check_expires_identity_after_a_week(self) -> None:
        with freeze_time(FROZEN_NOW) as frozen_time:
            identity, member = self._create_identity(
                OrganizationMember.flags["sso:linked"], last_verified=FROZEN_NOW
            )

            with patch.object(DummyProvider, "refresh_identity", side_effect=Exception("timeout")):
                frozen_time.shift(timedelta(days=1))
                check_auth_identity(auth_identity_id=identity.id)
                assert self._is_sso_valid(identity, member)

                frozen_time.shift(timedelta(days=6, minutes=1))
                check_auth_identity(auth_identity_id=identity.id)
                assert not self._is_sso_valid(identity, member)

            identity.refresh_from_db()
            assert identity.last_verified == FROZEN_NOW
            assert identity.last_synced == timezone.now()

            check_auth_identity(auth_identity_id=identity.id)
            assert self._is_sso_valid(identity, member)

    def test_failed_check_does_not_restore_invalid_identity(self) -> None:
        with freeze_time(FROZEN_NOW):
            identity, member = self._create_identity(
                OrganizationMember.flags["sso:invalid"], last_verified=FROZEN_NOW
            )

            with patch.object(DummyProvider, "refresh_identity", side_effect=Exception("timeout")):
                check_auth_identity(auth_identity_id=identity.id)

            assert not self._is_sso_valid(identity, member)
            assert not member.flags["sso:linked"]
            assert member.flags["sso:invalid"]

    def test_successful_check_clears_invalid_flag(self) -> None:
        with freeze_time(FROZEN_NOW):
            identity, member = self._create_identity(
                OrganizationMember.flags["sso:linked"] | OrganizationMember.flags["sso:invalid"],
                last_verified=FROZEN_NOW,
            )
            assert not self._is_sso_valid(identity, member)

            check_auth_identity(auth_identity_id=identity.id)

            assert self._is_sso_valid(identity, member)

    def test_skips_provider_that_does_not_require_refresh(self) -> None:
        organization = self.create_organization(name="Test")
        user = self.create_user(email="bar@example.com")
        auth_provider = AuthProvider.objects.create(
            organization_id=organization.id, provider="dummy"
        )
        ai = AuthIdentity.objects.create(
            auth_provider=auth_provider,
            user=user,
            last_verified=timezone.now() - timedelta(days=1),
            last_synced=timezone.now() - timedelta(days=1),
        )

        with patch.object(DummyProvider, "requires_refresh", False):
            check_auth_identity(auth_identity_id=ai.id)

        updated_ai = AuthIdentity.objects.get(id=ai.id)
        assert updated_ai.last_synced == ai.last_synced
        assert updated_ai.last_verified == ai.last_verified

    def test_refreshed_identity_does_not_drain_outboxes_inline(self) -> None:
        organization = self.create_organization(name="Test")
        user = self.create_user(email="bar@example.com")
        auth_provider = AuthProvider.objects.create(
            organization_id=organization.id, provider="dummy"
        )
        self.create_member(
            user_id=user.id, organization=organization, flags=OrganizationMember.flags["sso:linked"]
        )
        ai = AuthIdentity.objects.create(
            auth_provider=auth_provider, user=user, last_verified=timezone.now() - timedelta(days=1)
        )
        ControlOutbox.objects.all().delete()
        pending_after_refresh: list[bool] = []

        def refresh(auth_identity: AuthIdentity) -> None:
            auth_identity.update(data={"access_token": "new"})
            pending_after_refresh.append(
                ControlOutbox.objects.filter(
                    category=OutboxCategory.AUTH_IDENTITY_UPDATE, object_identifier=ai.id
                ).exists()
            )

        with patch.object(DummyProvider, "refresh_identity", side_effect=refresh):
            check_auth_identity(auth_identity_id=ai.id)

        assert pending_after_refresh == [True]
        assert AuthIdentity.objects.get(id=ai.id).data == {"access_token": "new"}
