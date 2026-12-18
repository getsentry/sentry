from unittest.mock import patch

import pytest
from django.db import IntegrityError
from django.test import override_settings

from sentry.conf.types.sentry_config import SentryMode
from sentry.locks import locks
from sentry.models.team import Team, TeamStatus
from sentry.silo.base import SiloMode
from sentry.tasks.scim.privilege_sync import (
    FULL_SYNC_DEADLINE_SECONDS,
    full_sync_scim_team_privileges,
    sync_scim_team_privileges,
    update_privilege,
)
from sentry.testutils.cases import TestCase
from sentry.testutils.silo import assume_test_silo_mode, cell_silo_test
from sentry.users.models.user import User
from sentry.users.models.userpermission import UserPermission
from sentry.users.services.user.impl import DatabaseBackedUserService
from sentry.users.services.user.model import RpcUser, UserFilterArgs, UserUpdateArgs
from sentry.users.services.user.service import user_service


@cell_silo_test
class UpdatePrivilegeGrantTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.user = self.create_user(email="test@example.com")

    def test_grant_staff(self) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            assert not User.objects.get(id=self.user.id).is_staff

        update_privilege(self.user.id, {"is_staff": True}, grant=True, managed_permission=None)

        with assume_test_silo_mode(SiloMode.CONTROL):
            assert User.objects.get(id=self.user.id).is_staff

    def test_grant_superuser(self) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            assert not User.objects.get(id=self.user.id).is_superuser

        update_privilege(self.user.id, {"is_superuser": True}, grant=True, managed_permission=None)

        with assume_test_silo_mode(SiloMode.CONTROL):
            assert User.objects.get(id=self.user.id).is_superuser

    def test_grant_superuser_write_sets_superuser_and_permission(self) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            assert not UserPermission.objects.filter(
                user_id=self.user.id, permission="superuser.write"
            ).exists()

        update_privilege(
            self.user.id, {"is_superuser": True}, grant=True, managed_permission="superuser.write"
        )

        user = user_service.get_user(user_id=self.user.id)
        assert user is not None
        assert user.is_superuser

        with assume_test_silo_mode(SiloMode.CONTROL):
            assert UserPermission.objects.filter(
                user_id=self.user.id, permission="superuser.write"
            ).exists()

    def test_grant_superuser_write_rolls_back_permission_on_failure(self) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            assert not UserPermission.objects.filter(
                user_id=self.user.id, permission="superuser.write"
            ).exists()

        with patch("sentry.tasks.scim.privilege_sync.user_service.update_user") as mock_update:
            mock_update.side_effect = Exception("RPC failure")

            with pytest.raises(Exception, match="RPC failure"):
                update_privilege(
                    self.user.id,
                    {"is_superuser": True},
                    grant=True,
                    managed_permission="superuser.write",
                )

        with assume_test_silo_mode(SiloMode.CONTROL):
            assert not UserPermission.objects.filter(
                user_id=self.user.id, permission="superuser.write"
            ).exists()

    def test_grant_superuser_write_integrity_error_removes_permission_without_raising(self) -> None:
        with patch("sentry.tasks.scim.privilege_sync.user_service.update_user") as mock_update:
            mock_update.side_effect = IntegrityError("user deleted")

            update_privilege(
                self.user.id,
                {"is_superuser": True},
                grant=True,
                managed_permission="superuser.write",
            )

        with assume_test_silo_mode(SiloMode.CONTROL):
            assert not UserPermission.objects.filter(
                user_id=self.user.id, permission="superuser.write"
            ).exists()


@cell_silo_test
class UpdatePrivilegeRevokeTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.user = self.create_user(email="test@example.com")

    def test_revoke_staff(self) -> None:
        user_service.update_user(user_id=self.user.id, attrs={"is_staff": True})

        update_privilege(self.user.id, {"is_staff": False}, grant=False, managed_permission=None)

        user = user_service.get_user(user_id=self.user.id)
        assert user is not None
        assert not user.is_staff

    def test_revoke_superuser(self) -> None:
        user_service.update_user(user_id=self.user.id, attrs={"is_superuser": True})

        update_privilege(
            self.user.id, {"is_superuser": False}, grant=False, managed_permission=None
        )

        user = user_service.get_user(user_id=self.user.id)
        assert user is not None
        assert not user.is_superuser

    def test_revoke_superuser_write_removes_permission_and_superuser(self) -> None:
        user_service.update_user(user_id=self.user.id, attrs={"is_superuser": True})
        with assume_test_silo_mode(SiloMode.CONTROL):
            UserPermission.objects.create(user_id=self.user.id, permission="superuser.write")

        update_privilege(
            self.user.id, {"is_superuser": False}, grant=False, managed_permission="superuser.write"
        )

        user = user_service.get_user(user_id=self.user.id)
        assert user is not None
        assert not user.is_superuser

        with assume_test_silo_mode(SiloMode.CONTROL):
            assert not UserPermission.objects.filter(
                user_id=self.user.id, permission="superuser.write"
            ).exists()

    def test_revoke_superuser_write_failure_keeps_permission_removed(self) -> None:
        user_service.update_user(
            user_id=self.user.id, attrs={"is_staff": True, "is_superuser": True}
        )
        with assume_test_silo_mode(SiloMode.CONTROL):
            UserPermission.objects.create(user_id=self.user.id, permission="superuser.write")

        with patch("sentry.tasks.scim.privilege_sync.user_service.update_user") as mock_update:
            mock_update.side_effect = Exception("RPC failure")

            with pytest.raises(Exception, match="RPC failure"):
                update_privilege(
                    self.user.id,
                    {"is_superuser": False},
                    grant=False,
                    managed_permission="superuser.write",
                )

        with assume_test_silo_mode(SiloMode.CONTROL):
            assert not UserPermission.objects.filter(
                user_id=self.user.id, permission="superuser.write"
            ).exists()


@cell_silo_test
@override_settings(
    SENTRY_MODE=SentryMode.SAAS,
    SENTRY_SCIM_STAFF_TEAM_SLUG="snty-staff",
    SENTRY_SCIM_SUPERUSER_READ_TEAM_SLUG="snty-superuser-read",
    SENTRY_SCIM_SUPERUSER_WRITE_TEAM_SLUG="snty-superuser-write",
    SENTRY_SCIM_PERMISSION_TEAM_SLUGS={"broadcasts.admin": "snty-broadcasts-admin"},
)
class SyncScimTeamPrivilegesTaskTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.user_one = self.create_user(email="user1@example.com")
        self.user_two = self.create_user(email="user2@example.com")
        self.organization = self.create_organization(name="Test Org")

    def add_to_team(self, user: User, team_slug: str) -> Team:
        team = Team.objects.filter(organization=self.organization, slug=team_slug).first()
        if team is None:
            team = self.create_team(organization=self.organization, slug=team_slug)
        self.create_member(organization=self.organization, user=user, teams=[team])
        return team

    @override_settings(SENTRY_MODE=SentryMode.SELF_HOSTED)
    def test_non_saas_mode_is_noop(self) -> None:
        with override_settings(SUPERUSER_ORG_ID=self.organization.id):
            sync_scim_team_privileges(
                team_slug="snty-staff",
                organization_id=self.organization.id,
                user_ids_to_grant=[self.user_one.id],
                user_ids_to_revoke=[],
            )

        user = user_service.get_user(user_id=self.user_one.id)
        assert user is not None
        assert not user.is_staff

    def test_wrong_org_is_noop(self) -> None:
        other_org = self.create_organization(name="Other Org")
        with override_settings(SUPERUSER_ORG_ID=other_org.id):
            sync_scim_team_privileges(
                team_slug="snty-staff",
                organization_id=self.organization.id,
                user_ids_to_grant=[self.user_one.id],
                user_ids_to_revoke=[],
            )

        user = user_service.get_user(user_id=self.user_one.id)
        assert user is not None
        assert not user.is_staff

    def test_batch_grant_and_revoke(self) -> None:
        self.add_to_team(self.user_one, "snty-staff")
        user_service.update_user(user_id=self.user_two.id, attrs={"is_staff": True})

        with override_settings(SUPERUSER_ORG_ID=self.organization.id):
            sync_scim_team_privileges(
                team_slug="snty-staff",
                organization_id=self.organization.id,
                user_ids_to_grant=[self.user_one.id],
                user_ids_to_revoke=[self.user_two.id],
            )

        user_one = user_service.get_user(user_id=self.user_one.id)
        assert user_one is not None
        assert user_one.is_staff

        user_two = user_service.get_user(user_id=self.user_two.id)
        assert user_two is not None
        assert not user_two.is_staff

    def test_grant_failure_raises(self) -> None:
        self.add_to_team(self.user_one, "snty-staff")
        with override_settings(SUPERUSER_ORG_ID=self.organization.id):
            with patch("sentry.tasks.scim.privilege_sync.update_privilege") as mock_update:
                mock_update.side_effect = Exception("grant failure")

                with pytest.raises(Exception, match="grant failure"):
                    sync_scim_team_privileges(
                        team_slug="snty-staff",
                        organization_id=self.organization.id,
                        user_ids_to_grant=[self.user_one.id],
                        user_ids_to_revoke=[],
                    )

    def test_revoke_failure_raises(self) -> None:
        with override_settings(SUPERUSER_ORG_ID=self.organization.id):
            with patch("sentry.tasks.scim.privilege_sync.update_privilege") as mock_update:
                mock_update.side_effect = Exception("revoke failure")

                with pytest.raises(Exception, match="revoke failure"):
                    sync_scim_team_privileges(
                        team_slug="snty-staff",
                        organization_id=self.organization.id,
                        user_ids_to_grant=[],
                        user_ids_to_revoke=[self.user_one.id],
                    )

    def test_unknown_team_slug_is_noop(self) -> None:
        with override_settings(SUPERUSER_ORG_ID=self.organization.id):
            sync_scim_team_privileges(
                team_slug="some-random-team",
                organization_id=self.organization.id,
                user_ids_to_grant=[self.user_one.id],
                user_ids_to_revoke=[],
            )

        user = user_service.get_user(user_id=self.user_one.id)
        assert user is not None
        assert not user.is_staff
        assert not user.is_superuser

    def test_empty_lists_is_noop(self) -> None:
        with override_settings(SUPERUSER_ORG_ID=self.organization.id):
            sync_scim_team_privileges(
                team_slug="snty-staff",
                organization_id=self.organization.id,
                user_ids_to_grant=[],
                user_ids_to_revoke=[],
            )

        user_one = user_service.get_user(user_id=self.user_one.id)
        assert user_one is not None
        assert not user_one.is_staff

    def test_superuser_write_grant_sets_superuser_and_permission(self) -> None:
        self.add_to_team(self.user_one, "snty-superuser-write")
        with override_settings(SUPERUSER_ORG_ID=self.organization.id):
            sync_scim_team_privileges(
                team_slug="snty-superuser-write",
                organization_id=self.organization.id,
                user_ids_to_grant=[self.user_one.id],
                user_ids_to_revoke=[],
            )

        user = user_service.get_user(user_id=self.user_one.id)
        assert user is not None
        assert user.is_superuser

        with assume_test_silo_mode(SiloMode.CONTROL):
            assert UserPermission.objects.filter(
                user_id=self.user_one.id, permission="superuser.write"
            ).exists()

    def test_superuser_write_revoke_removes_superuser_and_permission(self) -> None:
        user_service.update_user(user_id=self.user_one.id, attrs={"is_superuser": True})
        with assume_test_silo_mode(SiloMode.CONTROL):
            UserPermission.objects.create(user_id=self.user_one.id, permission="superuser.write")

        with override_settings(SUPERUSER_ORG_ID=self.organization.id):
            sync_scim_team_privileges(
                team_slug="snty-superuser-write",
                organization_id=self.organization.id,
                user_ids_to_grant=[],
                user_ids_to_revoke=[self.user_one.id],
            )

        user = user_service.get_user(user_id=self.user_one.id)
        assert user is not None
        assert not user.is_superuser

        with assume_test_silo_mode(SiloMode.CONTROL):
            assert not UserPermission.objects.filter(
                user_id=self.user_one.id, permission="superuser.write"
            ).exists()

    def test_permission_team_grant_adds_permission_only(self) -> None:
        self.add_to_team(self.user_one, "snty-broadcasts-admin")
        with override_settings(SUPERUSER_ORG_ID=self.organization.id):
            sync_scim_team_privileges(
                team_slug="snty-broadcasts-admin",
                organization_id=self.organization.id,
                user_ids_to_grant=[self.user_one.id],
                user_ids_to_revoke=[],
            )

        user = user_service.get_user(user_id=self.user_one.id)
        assert user is not None
        assert not user.is_staff
        assert not user.is_superuser

        with assume_test_silo_mode(SiloMode.CONTROL):
            assert UserPermission.objects.filter(
                user_id=self.user_one.id, permission="broadcasts.admin"
            ).exists()

    def test_permission_team_revoke_removes_permission_only(self) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            UserPermission.objects.create(user_id=self.user_one.id, permission="broadcasts.admin")

        with override_settings(SUPERUSER_ORG_ID=self.organization.id):
            sync_scim_team_privileges(
                team_slug="snty-broadcasts-admin",
                organization_id=self.organization.id,
                user_ids_to_grant=[],
                user_ids_to_revoke=[self.user_one.id],
            )

        with assume_test_silo_mode(SiloMode.CONTROL):
            assert not UserPermission.objects.filter(
                user_id=self.user_one.id, permission="broadcasts.admin"
            ).exists()

    def test_grant_for_non_member_revokes(self) -> None:
        user_service.update_user(user_id=self.user_one.id, attrs={"is_staff": True})

        with override_settings(SUPERUSER_ORG_ID=self.organization.id):
            sync_scim_team_privileges(
                team_slug="snty-staff",
                organization_id=self.organization.id,
                user_ids_to_grant=[self.user_one.id],
                user_ids_to_revoke=[],
            )

        user = user_service.get_user(user_id=self.user_one.id)
        assert user is not None
        assert not user.is_staff

    def test_stale_revoke_after_re_add_keeps_privilege(self) -> None:
        # An Okta push removes all members and re-adds them in separate PATCH requests.
        # The revoke task can run after the grant task; it must not strip the privilege.
        self.add_to_team(self.user_one, "snty-staff")

        with override_settings(SUPERUSER_ORG_ID=self.organization.id):
            sync_scim_team_privileges(
                team_slug="snty-staff",
                organization_id=self.organization.id,
                user_ids_to_grant=[self.user_one.id],
                user_ids_to_revoke=[],
            )
            sync_scim_team_privileges(
                team_slug="snty-staff",
                organization_id=self.organization.id,
                user_ids_to_grant=[],
                user_ids_to_revoke=[self.user_one.id],
            )

        user = user_service.get_user(user_id=self.user_one.id)
        assert user is not None
        assert user.is_staff

    def test_removed_from_superuser_write_keeps_superuser_from_read(self) -> None:
        self.add_to_team(self.user_one, "snty-superuser-read")
        user_service.update_user(user_id=self.user_one.id, attrs={"is_superuser": True})
        with assume_test_silo_mode(SiloMode.CONTROL):
            UserPermission.objects.create(user_id=self.user_one.id, permission="superuser.write")

        with override_settings(SUPERUSER_ORG_ID=self.organization.id):
            sync_scim_team_privileges(
                team_slug="snty-superuser-write",
                organization_id=self.organization.id,
                user_ids_to_grant=[],
                user_ids_to_revoke=[self.user_one.id],
            )

        user = user_service.get_user(user_id=self.user_one.id)
        assert user is not None
        assert user.is_superuser

        with assume_test_silo_mode(SiloMode.CONTROL):
            assert not UserPermission.objects.filter(
                user_id=self.user_one.id, permission="superuser.write"
            ).exists()

    def test_team_pending_deletion_revokes(self) -> None:
        team = self.add_to_team(self.user_one, "snty-staff")
        user_service.update_user(user_id=self.user_one.id, attrs={"is_staff": True})
        team.update(status=TeamStatus.PENDING_DELETION)

        with override_settings(SUPERUSER_ORG_ID=self.organization.id):
            sync_scim_team_privileges(
                team_slug="snty-staff",
                organization_id=self.organization.id,
                user_ids_to_grant=[],
                user_ids_to_revoke=[self.user_one.id],
            )

        user = user_service.get_user(user_id=self.user_one.id)
        assert user is not None
        assert not user.is_staff


@cell_silo_test
@override_settings(
    SENTRY_MODE=SentryMode.SAAS,
    SENTRY_SCIM_STAFF_TEAM_SLUG="snty-staff",
    SENTRY_SCIM_SUPERUSER_READ_TEAM_SLUG="snty-superuser-read",
    SENTRY_SCIM_SUPERUSER_WRITE_TEAM_SLUG="snty-superuser-write",
    SENTRY_SCIM_PERMISSION_TEAM_SLUGS={"broadcasts.admin": "snty-broadcasts-admin"},
)
class FullSyncScimTeamPrivilegesTaskTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.organization = self.create_organization(name="Test Org")
        self.staff_team = self.create_team(organization=self.organization, slug="snty-staff")
        self.superuser_read_team = self.create_team(
            organization=self.organization, slug="snty-superuser-read"
        )
        self.superuser_write_team = self.create_team(
            organization=self.organization, slug="snty-superuser-write"
        )
        self.broadcasts_team = self.create_team(
            organization=self.organization, slug="snty-broadcasts-admin"
        )
        self.user_one = self.create_user(email="user1@example.com")
        self.user_two = self.create_user(email="user2@example.com")

    def run_full_sync(self) -> None:
        with override_settings(SUPERUSER_ORG_ID=self.organization.id):
            full_sync_scim_team_privileges(organization_id=self.organization.id, actor_id=1)

    def permissions(self, user: User) -> set[str]:
        with assume_test_silo_mode(SiloMode.CONTROL):
            return set(
                UserPermission.objects.filter(user_id=user.id).values_list("permission", flat=True)
            )

    def test_grants_missing_privileges_from_teams(self) -> None:
        self.create_member(
            organization=self.organization,
            user=self.user_one,
            teams=[self.staff_team, self.superuser_write_team, self.broadcasts_team],
        )

        self.run_full_sync()

        user = user_service.get_user(user_id=self.user_one.id)
        assert user is not None
        assert user.is_staff
        assert user.is_superuser
        assert self.permissions(self.user_one) == {"superuser.write", "broadcasts.admin"}

    def test_revokes_privileges_without_team(self) -> None:
        self.create_member(organization=self.organization, user=self.user_one, teams=[])
        user_service.update_user(
            user_id=self.user_one.id, attrs={"is_staff": True, "is_superuser": True}
        )
        with assume_test_silo_mode(SiloMode.CONTROL):
            UserPermission.objects.create(user_id=self.user_one.id, permission="superuser.write")
            UserPermission.objects.create(user_id=self.user_one.id, permission="broadcasts.admin")

        self.run_full_sync()

        user = user_service.get_user(user_id=self.user_one.id)
        assert user is not None
        assert not user.is_staff
        assert not user.is_superuser
        assert self.permissions(self.user_one) == set()

    def test_superuser_read_keeps_superuser_but_drops_write(self) -> None:
        self.create_member(
            organization=self.organization, user=self.user_one, teams=[self.superuser_read_team]
        )
        user_service.update_user(user_id=self.user_one.id, attrs={"is_superuser": True})
        with assume_test_silo_mode(SiloMode.CONTROL):
            UserPermission.objects.create(user_id=self.user_one.id, permission="superuser.write")

        self.run_full_sync()

        user = user_service.get_user(user_id=self.user_one.id)
        assert user is not None
        assert user.is_superuser
        assert self.permissions(self.user_one) == set()

    def test_keeps_unmanaged_permissions(self) -> None:
        self.create_member(organization=self.organization, user=self.user_one, teams=[])
        with assume_test_silo_mode(SiloMode.CONTROL):
            UserPermission.objects.create(user_id=self.user_one.id, permission="users.admin")

        self.run_full_sync()

        assert self.permissions(self.user_one) == {"users.admin"}

    def test_missing_team_does_not_revoke(self) -> None:
        self.broadcasts_team.update(status=TeamStatus.PENDING_DELETION)
        self.create_member(organization=self.organization, user=self.user_one, teams=[])
        with assume_test_silo_mode(SiloMode.CONTROL):
            UserPermission.objects.create(user_id=self.user_one.id, permission="broadcasts.admin")

        self.run_full_sync()

        assert self.permissions(self.user_one) == {"broadcasts.admin"}

    def test_reads_uncached_permissions(self) -> None:
        self.create_member(
            organization=self.organization, user=self.user_one, teams=[self.broadcasts_team]
        )
        with assume_test_silo_mode(SiloMode.CONTROL):
            UserPermission.objects.create(user_id=self.user_one.id, permission="broadcasts.admin")
        assert (
            "broadcasts.admin" in user_service.get_many_by_id(ids=[self.user_one.id])[0].permissions
        )
        with assume_test_silo_mode(SiloMode.CONTROL):
            UserPermission.objects.filter(user_id=self.user_one.id).delete()

        self.run_full_sync()

        assert self.permissions(self.user_one) == {"broadcasts.admin"}

    def test_ignores_users_outside_organization(self) -> None:
        user_service.update_user(user_id=self.user_two.id, attrs={"is_staff": True})

        self.run_full_sync()

        user = user_service.get_user(user_id=self.user_two.id)
        assert user is not None
        assert user.is_staff

    def test_failure_for_one_user_continues_with_others(self) -> None:
        self.create_member(
            organization=self.organization, user=self.user_one, teams=[self.staff_team]
        )
        self.create_member(
            organization=self.organization, user=self.user_two, teams=[self.staff_team]
        )

        def update_user(*, user_id: int, attrs: UserUpdateArgs) -> object:
            if user_id == self.user_one.id:
                raise Exception("RPC failure")
            with assume_test_silo_mode(SiloMode.CONTROL):
                return DatabaseBackedUserService().update_user(user_id=user_id, attrs=attrs)

        with patch(
            "sentry.tasks.scim.privilege_sync.user_service.update_user", side_effect=update_user
        ):
            self.run_full_sync()

        user_one = user_service.get_user(user_id=self.user_one.id)
        assert user_one is not None
        assert not user_one.is_staff
        user_two = user_service.get_user(user_id=self.user_two.id)
        assert user_two is not None
        assert user_two.is_staff

    def test_member_removed_during_sync_is_not_granted(self) -> None:
        member = self.create_member(
            organization=self.organization, user=self.user_one, teams=[self.staff_team]
        )

        def get_many(*, filter: UserFilterArgs) -> list[RpcUser]:
            member.delete()
            with assume_test_silo_mode(SiloMode.CONTROL):
                return DatabaseBackedUserService().get_many(filter=filter)

        with patch("sentry.tasks.scim.privilege_sync.user_service.get_many", side_effect=get_many):
            self.run_full_sync()

        user = user_service.get_user(user_id=self.user_one.id)
        assert user is not None
        assert not user.is_staff

    def test_holds_lock_for_the_whole_deadline(self) -> None:
        with patch("sentry.tasks.scim.privilege_sync.locks.get", wraps=locks.get) as mock_get:
            self.run_full_sync()

        assert mock_get.call_args.kwargs["duration"] == FULL_SYNC_DEADLINE_SECONDS

    def test_wrong_org_is_noop(self) -> None:
        self.create_member(
            organization=self.organization, user=self.user_one, teams=[self.staff_team]
        )
        other_org = self.create_organization(name="Other Org")

        with override_settings(SUPERUSER_ORG_ID=other_org.id):
            full_sync_scim_team_privileges(organization_id=self.organization.id)

        user = user_service.get_user(user_id=self.user_one.id)
        assert user is not None
        assert not user.is_staff

    @override_settings(SENTRY_MODE=SentryMode.SELF_HOSTED)
    def test_non_saas_mode_is_noop(self) -> None:
        self.create_member(
            organization=self.organization, user=self.user_one, teams=[self.staff_team]
        )

        self.run_full_sync()

        user = user_service.get_user(user_id=self.user_one.id)
        assert user is not None
        assert not user.is_staff
