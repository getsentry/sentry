from collections.abc import Callable
from typing import Any
from unittest.mock import patch

import pytest
from django.db import IntegrityError
from django.db.models import Q

import sentry.hybridcloud.rpc.caching as caching_module
from sentry.auth.authenticators.totp import TotpInterface
from sentry.backup.dependencies import (
    NormalizedModelName,
    dependencies,
    get_model_name,
)
from sentry.db.models.base import Model
from sentry.deletions.tasks.hybrid_cloud import schedule_hybrid_cloud_foreign_key_jobs
from sentry.incidents.models.alert_rule import AlertRule
from sentry.models.activity import Activity
from sentry.models.authidentity import AuthIdentity
from sentry.models.custominboundfilter import CustomInboundFilter
from sentry.models.dashboard import (
    Dashboard,
    DashboardFavoriteUser,
    DashboardLastVisited,
    DashboardRevision,
)
from sentry.models.groupassignee import GroupAssignee
from sentry.models.groupbookmark import GroupBookmark
from sentry.models.groupsearchview import GroupSearchView
from sentry.models.groupsearchviewlastvisited import GroupSearchViewLastVisited
from sentry.models.groupsearchviewstarred import GroupSearchViewStarred
from sentry.models.groupseen import GroupSeen
from sentry.models.groupshare import GroupShare
from sentry.models.groupsubscription import GroupSubscription
from sentry.models.organizationaccessrequest import OrganizationAccessRequest
from sentry.models.organizationmember import OrganizationMember
from sentry.models.organizationmemberinvite import OrganizationMemberInvite
from sentry.models.organizationmembermapping import OrganizationMemberMapping
from sentry.models.orgauthtoken import OrgAuthToken
from sentry.models.projectbookmark import ProjectBookmark
from sentry.models.recentsearch import RecentSearch
from sentry.models.rule import Rule
from sentry.models.search_common import SearchType
from sentry.models.tombstone import CellTombstone
from sentry.monitors.models import Monitor
from sentry.service_accounts.models import ServiceAccount
from sentry.silo.base import SiloMode
from sentry.telemetry_classifiers.models import TelemetryClassifier
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.backups import BackupTestCase
from sentry.testutils.hybrid_cloud import HybridCloudTestMixin
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import assume_test_silo_mode, assume_test_silo_mode_of, control_silo_test
from sentry.types.cell import Cell, find_cells_for_user
from sentry.users.models.authenticator import Authenticator
from sentry.users.models.user import EmailTakenError, User
from sentry.users.models.useremail import UserEmail
from tests.sentry.backup import expect_models

_TEST_CELLS = (
    Cell("na", 1, "http://eu.testserver"),
    Cell("eu", 2, "http://na.testserver"),
)


@control_silo_test(cells=_TEST_CELLS)
class UserHybridCloudDeletionTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.user = self.create_user()
        self.user_id = self.user.id

        # Organization membership determines which cells the deletion will cascade to
        self.organization = self.create_organization(cell=_TEST_CELLS[0])
        self.create_member(user=self.user, organization=self.organization)

        self.create_dashboard(organization=self.organization, created_by=self.user)

    @assume_test_silo_mode(SiloMode.CELL)
    def user_tombstone_exists(self, user_id: int) -> bool:
        return CellTombstone.objects.filter(
            table_name="auth_user", object_identifier=user_id
        ).exists()

    @assume_test_silo_mode(SiloMode.CELL)
    def get_user_dashboard_count(self) -> int:
        return Dashboard.objects.filter(created_by_id=self.user_id).count()

    def test_simple(self) -> None:
        assert not self.user_tombstone_exists(user_id=self.user_id)
        with outbox_runner():
            self.user.delete()
        assert not User.objects.filter(id=self.user_id).exists()
        assert self.user_tombstone_exists(user_id=self.user_id)

        # cascade is asynchronous, ensure there is still related dashboard,
        assert self.get_user_dashboard_count() == 1

        with assume_test_silo_mode(SiloMode.CELL), self.tasks():
            schedule_hybrid_cloud_foreign_key_jobs()

        # Ensure they are all now gone.
        assert self.get_user_dashboard_count() == 0

    def test_unrelated_dashboard_is_not_deleted(self) -> None:
        another_user = self.create_user()
        self.create_member(user=another_user, organization=self.organization)
        self.create_dashboard(organization=self.organization, created_by=another_user)

        with outbox_runner():
            self.user.delete()
        with assume_test_silo_mode(SiloMode.CELL), self.tasks():
            schedule_hybrid_cloud_foreign_key_jobs()

        with assume_test_silo_mode(SiloMode.CELL):
            assert Dashboard.objects.filter(created_by_id=another_user.id).exists()

    def test_cascades_to_multiple_cells(self) -> None:
        eu_org = self.create_organization(cell=_TEST_CELLS[1])
        self.create_member(user=self.user, organization=eu_org)
        self.create_dashboard(organization=eu_org, created_by=self.user)

        with outbox_runner():
            self.user.delete()

        assert self.get_user_dashboard_count() == 2
        with assume_test_silo_mode(SiloMode.CELL), self.tasks():
            schedule_hybrid_cloud_foreign_key_jobs()
        assert self.get_user_dashboard_count() == 0

    def test_deletions_create_tombstones_in_cells_for_user_with_no_orgs(self) -> None:
        # Create a user with no org memberships
        user_to_delete = self.create_user("foo@example.com")
        user_id = user_to_delete.id
        with outbox_runner():
            user_to_delete.delete()

        assert self.user_tombstone_exists(user_id=user_id)

    def test_cascades_to_cells_even_if_user_ownership_revoked(self) -> None:
        eu_org = self.create_organization(cell=_TEST_CELLS[1])
        self.create_member(user=self.user, organization=eu_org)
        self.create_dashboard(organization=eu_org, created_by=self.user)
        assert self.get_user_dashboard_count() == 2

        with outbox_runner(), assume_test_silo_mode_of(OrganizationMember):
            for member in OrganizationMember.objects.filter(user_id=self.user.id):
                member.delete()

        assert find_cells_for_user(self.user.id) == set()

        with outbox_runner():
            self.user.delete()

        assert self.get_user_dashboard_count() == 2
        with assume_test_silo_mode(SiloMode.CELL), self.tasks():
            schedule_hybrid_cloud_foreign_key_jobs()
        assert self.get_user_dashboard_count() == 0

    def test_update_purge_cell_cache(self) -> None:
        user = self.create_user()
        na_org = self.create_organization(cell=_TEST_CELLS[0])
        self.create_member(user=user, organization=na_org)

        with patch.object(caching_module, "cell_caching_service") as mock_caching_service:
            with outbox_runner():
                user.username = "bob2"
                user.save()
            mock_caching_service.clear_key.assert_any_call(
                key=f"user_service.get_many_by_id:{user.id}",
                cell_name=_TEST_CELLS[0].name,
            )
            mock_caching_service.clear_key.assert_any_call(
                key=f"user_service.get_user:{user.id}",
                cell_name=_TEST_CELLS[0].name,
            )


@control_silo_test(cells=_TEST_CELLS)
class UserUpdateCellsTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.na_org = self.create_organization(cell=_TEST_CELLS[0])

    def create_na_member(self, **kwargs: Any) -> User:
        user = self.create_user(**kwargs)
        self.create_member(user=user, organization=self.na_org)
        return user

    def cells_cleared_by(self, change: Callable[[], object]) -> set[str]:
        # drain outboxes queued by setup, or their cells count as cleared by the change
        with outbox_runner():
            pass
        with patch.object(caching_module, "cell_caching_service") as mock_caching_service:
            with outbox_runner():
                change()
        calls = mock_caching_service.clear_key.call_args_list
        return {call.kwargs["cell_name"] for call in calls}

    def test_non_staff_changes_reach_member_cells_only(self) -> None:
        user = self.create_na_member()

        def log_out() -> None:
            user.refresh_session_nonce()
            user.save(update_fields=["session_nonce"])

        assert self.cells_cleared_by(log_out) == {"na"}
        assert self.cells_cleared_by(lambda: TotpInterface().enroll(user)) == {"na"}

    def test_staff_changes_reach_every_cell(self) -> None:
        staff = self.create_na_member(is_staff=True)

        def log_out() -> None:
            staff.refresh_session_nonce()
            staff.save(update_fields=["session_nonce"])

        assert self.cells_cleared_by(log_out) == {"na", "eu"}
        assert self.cells_cleared_by(lambda: TotpInterface().enroll(staff)) == {"na", "eu"}
        assert self.cells_cleared_by(lambda: self.add_user_permission(staff, "users.admin")) == {
            "na",
            "eu",
        }
        assert self.cells_cleared_by(
            lambda: self.create_useremail(staff, "staff-alias@example.com")
        ) == {"na", "eu"}
        assert self.cells_cleared_by(lambda: self.create_user_avatar(user=staff)) == {"na", "eu"}

    def test_granting_staff_access_reaches_every_cell(self) -> None:
        promoted = self.create_na_member()

        assert self.cells_cleared_by(lambda: promoted.update(is_staff=True)) == {"na", "eu"}

    def test_losing_staff_access_reaches_every_cell(self) -> None:
        saved = self.create_na_member(is_staff=True)
        saved_fields = self.create_na_member(is_staff=True)
        updated = self.create_na_member(is_staff=True)
        stale = self.create_na_member()
        User.objects.get(id=stale.id).update(is_staff=True)

        def save_without_staff() -> None:
            saved.is_staff = False
            saved.save()

        def save_field_without_staff() -> None:
            saved_fields.is_staff = False
            saved_fields.save(update_fields=["is_staff"])

        assert self.cells_cleared_by(save_without_staff) == {"na", "eu"}
        assert self.cells_cleared_by(save_field_without_staff) == {"na", "eu"}
        assert self.cells_cleared_by(lambda: updated.update(is_staff=False)) == {"na", "eu"}
        assert self.cells_cleared_by(lambda: stale.update(is_staff=False)) == {"na", "eu"}


@control_silo_test
class UserDetailsTest(TestCase):
    def test_get_full_name(self) -> None:
        user = self.create_user(name="foo bar")
        assert user.name == user.get_full_name() == "foo bar"

    def test_salutation(self) -> None:
        user = self.create_user(email="a@example.com", username="a@example.com")
        assert user.get_salutation_name() == "A"

        user.name = "hello world"
        user.email = "b@example.com"
        user.save()
        user = User.objects.get(id=user.id)
        assert user.name == "hello world"
        assert user.email == "b@example.com"
        assert user.get_salutation_name() == "Hello"

    def test_email_unique(self) -> None:
        self.create_user(email="a@example.com", username="123456", is_test_user=False)
        with pytest.raises(IntegrityError):
            self.create_user(email="a@example.com", username="789", is_test_user=False)

    def test_save_sets_email_unique_when_email_changes_to_unused_address(self) -> None:
        user = self.create_user(email="a@example.com", username="123456", is_test_user=False)

        user.email = "b@example.com"
        user.save()

        user.refresh_from_db()
        assert user.email_unique == "b@example.com"

    def test_save_rejects_email_change_to_primary_email_of_another_user(self) -> None:
        self.create_user(email="B@example.com", username="789")
        user = self.create_user(email="a@example.com", username="123456", is_test_user=False)

        user.email = "b@example.com"
        with pytest.raises(IntegrityError):
            user.save()

        user.refresh_from_db()
        assert user.email == "a@example.com"
        assert user.email_unique == "a@example.com"

    def test_save_rejects_email_change_to_email_unique_of_another_user(self) -> None:
        other = self.create_user(email="other@example.com", username="789")
        other.update(email_unique="b@example.com")
        user = self.create_user(email="a@example.com", username="123456", is_test_user=False)

        user.email = "b@example.com"
        with pytest.raises(IntegrityError):
            user.save()

    def test_save_rejects_email_change_to_username_of_another_user(self) -> None:
        self.create_user(email="other@example.com", username="b@example.com")
        user = self.create_user(email="a@example.com", username="123456", is_test_user=False)

        user.email = "b@example.com"
        with pytest.raises(IntegrityError):
            user.save()

    def test_save_rejects_new_user_with_email_of_another_user_in_different_case(self) -> None:
        self.create_user(email="A@example.com", username="123456")

        with pytest.raises(IntegrityError):
            self.create_user(email="a@example.com", username="789", is_test_user=False)

    def test_save_rejects_new_user_with_email_matching_username_of_another_user(self) -> None:
        self.create_user(email="other@example.com", username="a@example.com")

        with pytest.raises(IntegrityError):
            self.create_user(email="a@example.com", username="789", is_test_user=False)

    def test_save_rejects_new_user_without_email(self) -> None:
        with pytest.raises(ValueError):
            self.create_user(email="", username="789", is_test_user=False)

    def test_save_raises_email_taken_error_when_email_unique_constraint_is_violated(self) -> None:
        self.create_user(email="a@example.com", username="123456", is_test_user=False)

        with (
            patch.object(User, "is_email_taken", return_value=False),
            pytest.raises(EmailTakenError),
        ):
            self.create_user(email="a@example.com", username="789", is_test_user=False)

    def test_save_raises_email_taken_error_when_username_constraint_is_violated_by_email(
        self,
    ) -> None:
        self.create_user(email="other@example.com", username="a@example.com")

        with (
            patch.object(User, "is_email_taken", return_value=False),
            pytest.raises(EmailTakenError),
        ):
            self.create_user(email="a@example.com", username="a@example.com", is_test_user=False)

    def test_save_raises_plain_integrity_error_when_username_is_not_the_email(self) -> None:
        self.create_user(email="other@example.com", username="123456")

        with pytest.raises(IntegrityError) as excinfo:
            self.create_user(email="a@example.com", username="123456", is_test_user=False)

        assert not isinstance(excinfo.value, EmailTakenError)

    def test_save_with_update_fields_without_email_skips_email_checks(self) -> None:
        user = self.create_user(email="a@example.com", username="123456", is_test_user=False)

        with patch.object(User, "is_email_taken") as is_email_taken:
            user.save(update_fields=["last_login"])

        assert not is_email_taken.called

    def test_save_with_update_fields_email_also_writes_email_unique(self) -> None:
        user = self.create_user(email="a@example.com", username="123456", is_test_user=False)

        user.email = "b@example.com"
        user.save(update_fields=["email"])

        user.refresh_from_db()
        assert user.email_unique == "b@example.com"

    def test_save_with_update_fields_email_rejects_taken_email(self) -> None:
        self.create_user(email="b@example.com", username="789")
        user = self.create_user(email="a@example.com", username="123456", is_test_user=False)

        user.email = "b@example.com"
        with pytest.raises(EmailTakenError):
            user.save(update_fields=["email"])

    def test_update_rejects_email(self) -> None:
        user = self.create_user(email="a@example.com", username="123456")

        with pytest.raises(ValueError, match=r"save\(\)"):
            user.update(email="b@example.com", email_unique="b@example.com")

    def test_queryset_update_rejects_email(self) -> None:
        user = self.create_user(email="a@example.com", username="123456")

        with pytest.raises(ValueError, match=r"save\(\)"):
            User.objects.filter(id=user.id).update(email="b@example.com")

    def test_bulk_update_rejects_email(self) -> None:
        user = self.create_user(email="a@example.com", username="123456")
        user.email = "b@example.com"

        with pytest.raises(ValueError, match=r"save\(\)"):
            User.objects.bulk_update([user], ["email"])

    def test_save_keeps_email_unique_when_email_is_unchanged(self) -> None:
        user = self.create_user(email="a@example.com", username="123456", is_test_user=False)

        user.name = "new name"
        user.save()

        user.refresh_from_db()
        assert user.email_unique == "a@example.com"

    def test_save_keeps_email_unique_empty_when_email_is_shared(self) -> None:
        self.create_user(email="a@example.com", username="789")
        user = self.create_user(email="a@example.com", username="123456")

        user.name = "new name"
        user.save()

        user.refresh_from_db()
        assert user.email_unique is None

    def test_save_keeps_email_unique_empty_when_email_is_shared_in_different_case(self) -> None:
        self.create_user(email="A@example.com", username="789")
        user = self.create_user(email="a@example.com", username="123456")

        user.name = "new name"
        user.save()

        user.refresh_from_db()
        assert user.email_unique is None

    def test_save_keeps_email_unique_empty_when_email_is_email_unique_of_another_user(
        self,
    ) -> None:
        other = self.create_user(email="other@example.com", username="789")
        other.update(email_unique="a@example.com")
        user = self.create_user(email="a@example.com", username="123456")

        user.name = "new name"
        user.save()

        user.refresh_from_db()
        assert user.email_unique is None


ORG_MEMBER_MERGE_TESTED: set[NormalizedModelName] = set()


@control_silo_test
class UserMergeToTest(BackupTestCase, HybridCloudTestMixin):
    def verify_model_existence_by_user(
        self, models: list[type[Model]], *, present: list[User], absent: list[User]
    ) -> None:
        for model in sorted(models, key=lambda x: get_model_name(x)):
            model_relations = dependencies()[get_model_name(model)]
            user_refs = [k for k, v in model_relations.foreign_keys.items() if v.model == User]
            is_cell_model = SiloMode.CELL in model_relations.silos
            with assume_test_silo_mode(SiloMode.CELL if is_cell_model else SiloMode.CONTROL):
                for present_user in present:
                    q = Q()
                    for ref in user_refs:
                        args = {}
                        args[f"{ref}"] = present_user.id
                        q |= Q(**args)
                    assert model.objects.filter(q).count() > 0, (
                        "There seems to be an issue with merging objects from one user to another. This can be fixed by adding the model to the model_list in merge_users() in src/sentry/organizations/services/organization/impl.py, which then takes care of merging objects that have a foreign key on the user_id. "
                    )
                for absent_user in absent:
                    q = Q()
                    for ref in user_refs:
                        args = {}
                        args[f"{ref}"] = absent_user.id
                        q |= Q(**args)
                    assert not model.objects.filter(q).exists()

    def test_simple(self) -> None:
        from_user = self.create_exhaustive_user("foo@example.com")
        self.create_exhaustive_api_keys_for_user(from_user)
        to_user = self.create_exhaustive_user("bar@example.com")
        self.create_exhaustive_api_keys_for_user(to_user)

        org = self.create_organization(name="simple-org")
        proj = self.create_project(name="simple-proj", organization=org)
        self.create_exhaustive_organization_auth(from_user, org, proj)

        Authenticator.objects.get(user=from_user, type=1)
        to_auth_dup = Authenticator.objects.get(user=to_user, type=1)
        from_auth_uniq = Authenticator.objects.create(user=from_user, type=2, config={})
        to_auth_uniq = Authenticator.objects.create(user=to_user, type=3, config={})

        from_user.merge_to(to_user)

        with assume_test_silo_mode(SiloMode.CELL):
            assert not OrganizationMember.objects.filter(user_id=from_user.id).exists()
            for member in OrganizationMember.objects.filter(user_id=to_user.id):
                self.assert_org_member_mapping(org_member=member)

        assert UserEmail.objects.filter(
            user=to_user, email=to_user.email, is_verified=True
        ).exists()
        assert UserEmail.objects.filter(
            user=to_user, email=from_user.email, is_verified=True
        ).exists()

        # dupes shouldn't get merged.
        assert Authenticator.objects.filter(user=to_user, id=to_auth_dup.id).exists()
        assert Authenticator.objects.filter(user=to_user, id=from_auth_uniq.id).exists()
        assert Authenticator.objects.filter(user=to_user, id=to_auth_uniq.id).exists()

        assert AuthIdentity.objects.filter(user=to_user).count() == 1
        assert not AuthIdentity.objects.filter(user=from_user).exists()

    def test_merge_handles_groupseen_conflicts(self) -> None:
        from_user = self.create_user("from-user@example.com")
        to_user = self.create_user("to-user@example.com")
        org = self.create_organization(name="conflict-org")
        self.create_member(user=from_user, organization=org)
        self.create_member(user=to_user, organization=org)

        with assume_test_silo_mode(SiloMode.CELL):
            project = self.create_project(organization=org)
            group = self.create_group(project=project)
            # Create conflicting GroupSeen entries for both users on the same group
            GroupSeen.objects.create(project=project, group=group, user_id=from_user.id)
            GroupSeen.objects.create(project=project, group=group, user_id=to_user.id)

        # Execute the merge; should not raise and should dedupe GroupSeen
        with outbox_runner():
            from_user.merge_to(to_user)

        with assume_test_silo_mode(SiloMode.CELL):
            assert not GroupSeen.objects.filter(group=group, user_id=from_user.id).exists()
            assert GroupSeen.objects.filter(group=group, user_id=to_user.id).count() == 1

    def test_merge_handles_groupsubscription_conflicts(self) -> None:
        from_user = self.create_user("from-user@example.com")
        to_user = self.create_user("to-user@example.com")
        org = self.create_organization(name="subscription-conflict-org")

        with outbox_runner():
            with assume_test_silo_mode(SiloMode.CELL):
                self.create_member(user=from_user, organization=org)

        with assume_test_silo_mode(SiloMode.CELL):
            project = self.create_project(organization=org)
            group = self.create_group(project=project)
            GroupSubscription.objects.create(
                project=project, group=group, user_id=from_user.id, is_active=True
            )
            GroupSubscription.objects.create(
                project=project, group=group, user_id=to_user.id, is_active=True
            )

        with outbox_runner():
            from_user.merge_to(to_user)

        with assume_test_silo_mode(SiloMode.CELL):
            assert not GroupSubscription.objects.filter(group=group, user_id=from_user.id).exists()
            assert GroupSubscription.objects.filter(group=group, user_id=to_user.id).count() == 1

    def test_merge_to_users_in_same_org_recentsearch_no_collision(self) -> None:
        # from_user and to_user have different queries — no unique constraint conflict.
        from_user = self.create_user("from@example.com")
        to_user = self.create_user("to@example.com")
        org = self.create_organization()
        self.create_member(user=from_user, organization=org)
        self.create_member(user=to_user, organization=org)

        with assume_test_silo_mode(SiloMode.CELL):
            from_search = RecentSearch.objects.create(
                organization=org,
                user_id=from_user.id,
                type=SearchType.ISSUE.value,
                query="from user query",
            )
            to_search = RecentSearch.objects.create(
                organization=org,
                user_id=to_user.id,
                type=SearchType.ISSUE.value,
                query="to user query",
            )

        with outbox_runner():
            from_user.merge_to(to_user)

        with assume_test_silo_mode(SiloMode.CELL):
            assert RecentSearch.objects.filter(id=from_search.id, user_id=to_user.id).exists()
            assert RecentSearch.objects.filter(id=to_search.id, user_id=to_user.id).exists()
            assert not RecentSearch.objects.filter(user_id=from_user.id).exists()

    def test_merge_recentsearch_collision_deletes_from_user_row(self) -> None:
        # from_user and to_user have the same (org, type, query) — the from_user row must be
        # deleted before the update to avoid violating the unique_together constraint.
        from_user = self.create_user("from@example.com")
        to_user = self.create_user("to@example.com")
        org = self.create_organization()
        self.create_member(user=from_user, organization=org)
        self.create_member(user=to_user, organization=org)

        with assume_test_silo_mode(SiloMode.CELL):
            from_search = RecentSearch.objects.create(
                organization=org,
                user_id=from_user.id,
                type=SearchType.ISSUE.value,
                query="duplicate query",
            )
            to_search = RecentSearch.objects.create(
                organization=org,
                user_id=to_user.id,
                type=SearchType.ISSUE.value,
                query="duplicate query",
            )

        with outbox_runner():
            from_user.merge_to(to_user)

        with assume_test_silo_mode(SiloMode.CELL):
            assert not RecentSearch.objects.filter(id=from_search.id).exists()
            assert RecentSearch.objects.filter(id=to_search.id, user_id=to_user.id).exists()
            assert not RecentSearch.objects.filter(user_id=from_user.id).exists()

    @expect_models(
        ORG_MEMBER_MERGE_TESTED,
        OrgAuthToken,
        OrganizationMember,
        OrganizationMemberMapping,
    )
    def test_duplicate_memberships(self, expected_models: list[type[Model]]) -> None:
        from_user = self.create_user("foo@example.com")
        to_user = self.create_user("bar@example.com")
        org_slug = "org-with-duplicate-members-being-merged"
        org = self.create_organization(name=org_slug)
        team_1 = self.create_team(organization=org)
        team_2 = self.create_team(organization=org)
        team_3 = self.create_team(organization=org)
        all_teams = [team_1, team_2, team_3]
        from_user_member = self.create_member(
            organization=org, user=from_user, role="owner", teams=[team_1, team_2]
        )

        # to_user should have less roles
        to_user_member = self.create_member(
            organization=org, user=to_user, role="member", teams=[team_2, team_3]
        )

        OrgAuthToken.objects.create(
            created_by=from_user,
            organization_id=org.id,
            name=f"token 1 for {org.slug}",
            token_hashed=f"ABCDEF{org.slug}{from_user.id}",
            token_last_characters="xyz1",
            scope_list=["org:ci"],
            date_last_used=None,
        )
        OrgAuthToken.objects.create(
            created_by=to_user,
            organization_id=org.id,
            name=f"token 1 for {org.slug}",
            token_hashed=f"ABCDEF{org.slug}{to_user.id}",
            token_last_characters="xyz1",
            scope_list=["org:ci"],
            date_last_used=None,
        )

        # Access requests should cancel out once users are merged.
        with assume_test_silo_mode(SiloMode.CELL):
            OrganizationAccessRequest.objects.create(
                team=team_1, member=from_user_member, requester_id=to_user.id
            )
            OrganizationAccessRequest.objects.create(
                team=team_3, member=to_user_member, requester_id=from_user.id
            )
            assert OrganizationAccessRequest.objects.filter(team__in=all_teams).count() == 2

        self.verify_model_existence_by_user(
            expected_models, present=[from_user, to_user], absent=[]
        )
        with outbox_runner():
            from_user.merge_to(to_user)

        self.verify_model_existence_by_user(expected_models, present=[to_user], absent=[from_user])
        with assume_test_silo_mode(SiloMode.CELL):
            for member in OrganizationMember.objects.filter(user_id__in=[from_user.id, to_user.id]):
                self.assert_org_member_mapping(org_member=member)
            member = OrganizationMember.objects.get(user_id=to_user.id)

        assert member.role == "owner"
        assert list(member.teams.all().order_by("pk")) == all_teams

        with assume_test_silo_mode(SiloMode.CELL):
            assert not OrganizationAccessRequest.objects.filter(team__in=all_teams).exists()

    def test_membership_mapping_inviter(self) -> None:
        from_user = self.create_user("foo@example.com")
        to_user = self.create_user("bar@example.com")
        other_user = self.create_user("other@example.com")
        org_slug = "org-with-duplicate-members-being-merged"
        org = self.create_organization(name=org_slug, owner=self.user)
        team = self.create_team(organization=org)

        self.create_member(
            organization=org, user=other_user, role="owner", teams=[team], inviter=from_user
        )
        assert OrganizationMemberMapping.objects.filter(
            organization_id=org.id, inviter_id=from_user.id
        ).exists()

        with outbox_runner():
            from_user.merge_to(to_user)

        # member mapping should be updated too
        assert OrganizationMemberMapping.objects.filter(
            organization_id=org.id, inviter_id=to_user.id
        ).exists()
        assert not OrganizationMemberMapping.objects.filter(
            organization_id=org.id, inviter_id=from_user.id
        ).exists()

    @expect_models(
        ORG_MEMBER_MERGE_TESTED,
        Activity,
        AlertRule,
        CustomInboundFilter,
        Dashboard,
        DashboardFavoriteUser,
        DashboardLastVisited,
        DashboardRevision,
        GroupAssignee,
        GroupBookmark,
        GroupSeen,
        GroupShare,
        GroupSearchView,
        GroupSearchViewLastVisited,
        GroupSearchViewStarred,
        GroupSubscription,
        Monitor,
        OrganizationAccessRequest,
        OrganizationMember,
        OrgAuthToken,
        ProjectBookmark,
        RecentSearch,
        Rule,
        ServiceAccount,
        TelemetryClassifier,
    )
    def test_only_source_user_is_member_of_organization(
        self, expected_models: list[type[Model]]
    ) -> None:
        from_user = self.create_exhaustive_user("foo@example.com")
        to_user = self.create_exhaustive_user("bar@example.com")
        org_slug = "org-only-from-user-is-member-of"
        self.create_exhaustive_organization(
            slug=org_slug, owner=from_user, member=self.create_user("random@example.com")
        )

        self.verify_model_existence_by_user(expected_models, present=[from_user], absent=[to_user])
        with outbox_runner():
            from_user.merge_to(to_user)

        self.verify_model_existence_by_user(expected_models, present=[to_user], absent=[from_user])

    @expect_models(
        ORG_MEMBER_MERGE_TESTED,
        Activity,
        AlertRule,
        CustomInboundFilter,
        Dashboard,
        DashboardFavoriteUser,
        DashboardLastVisited,
        DashboardRevision,
        GroupAssignee,
        GroupBookmark,
        GroupSeen,
        GroupShare,
        GroupSearchView,
        GroupSearchViewLastVisited,
        GroupSearchViewStarred,
        GroupSubscription,
        Monitor,
        OrganizationAccessRequest,
        OrganizationMember,
        OrgAuthToken,
        ProjectBookmark,
        RecentSearch,
        Rule,
        ServiceAccount,
        TelemetryClassifier,
    )
    def test_both_users_are_members_of_organization(
        self, expected_models: list[type[Model]]
    ) -> None:
        from_user = self.create_exhaustive_user("foo@example.com")
        to_user = self.create_exhaustive_user("bar@example.com")
        random_user = self.create_user("random@example.com")
        org_slug = "org-both-users-are-member-of"
        org = self.create_exhaustive_organization(
            slug=org_slug, owner=from_user, member=to_user, other_members=[random_user]
        )
        with assume_test_silo_mode(SiloMode.CELL):
            from_member = OrganizationMember.objects.get(organization=org, user_id=from_user.id)
            rand_member = OrganizationMember.objects.get(organization=org, user_id=random_user.id)
            team_1 = self.create_team(organization=org, members=[from_member])
            team_2 = self.create_team(organization=org, members=[rand_member])
            OrganizationAccessRequest.objects.create(
                member=from_member,
                team=team_1,
                requester_id=random_user.id,
            )
            OrganizationAccessRequest.objects.create(
                member=rand_member,
                team=team_2,
                requester_id=from_user.id,
            )

        self.verify_model_existence_by_user(expected_models, present=[from_user], absent=[])
        with outbox_runner():
            from_user.merge_to(to_user)

        self.verify_model_existence_by_user(expected_models, present=[to_user], absent=[from_user])

        with assume_test_silo_mode(SiloMode.CELL):
            to_member = OrganizationMember.objects.get(organization=org, user_id=to_user.id)
            assert OrganizationAccessRequest.objects.filter(
                member=to_member,
                requester_id=random_user.id,
            ).exists()
            assert OrganizationAccessRequest.objects.filter(
                requester_id=to_user.id,
            ).exists()

    @expect_models(ORG_MEMBER_MERGE_TESTED, OrganizationMemberInvite)
    def test_member_invite(self, expected_models: list[type[Model]]) -> None:
        """
        Member invite only depends on email and thus should not be transferred to the to user.
        """
        from_user = self.create_exhaustive_user("foo@example.com")
        to_user = self.create_exhaustive_user("bar@example.com")
        org_slug = "hojicha"
        org = self.create_organization(name=org_slug)

        with assume_test_silo_mode(SiloMode.CELL):
            self.create_member_invite(organization=org, email=from_user.email)
        with outbox_runner():
            from_user.merge_to(to_user)

        with assume_test_silo_mode(SiloMode.CELL):
            assert OrganizationMemberInvite.objects.filter(
                organization=org, email=from_user.email
            ).exists()
            assert not OrganizationMemberInvite.objects.filter(
                organization=org, email=to_user.email
            ).exists()
