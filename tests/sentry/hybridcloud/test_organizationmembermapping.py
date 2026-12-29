import pytest
from django.core.cache import cache
from django.db import close_old_connections, router, transaction

from sentry.auth.authenticators.totp import TotpInterface
from sentry.hybridcloud.models import ApiTokenReplica
from sentry.hybridcloud.models.outbox import ControlOutbox
from sentry.hybridcloud.outbox.category import OutboxCategory
from sentry.hybridcloud.services.organizationmember_mapping import (
    RpcOrganizationMemberMappingUpdate,
    organizationmember_mapping_service,
)
from sentry.models.apiapplication import ApiApplication
from sentry.models.apiauthorization import ApiAuthorization
from sentry.models.apiauthorizationorganization import ApiAuthorizationOrganization
from sentry.models.apitoken import ApiToken
from sentry.models.apitokenorganization import ApiTokenOrganization
from sentry.models.organization import Organization
from sentry.models.organizationmember import InviteStatus, OrganizationMember
from sentry.models.organizationmembermapping import OrganizationMemberMapping
from sentry.silo.base import SiloMode
from sentry.testutils.cases import TestCase, TransactionTestCase
from sentry.testutils.hybrid_cloud import HybridCloudTestMixin
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import assume_test_silo_mode, control_silo_test
from sentry.users.services.user.service import user_service
from sentry.utils.concurrent import ContextPropagatingThreadPoolExecutor


@control_silo_test
class OrganizationMappingTest(TransactionTestCase, HybridCloudTestMixin):
    def test_upsert_stale_user_id(self) -> None:
        organizationmember_mapping_service.upsert_mapping(
            organization_id=self.organization.id,
            organizationmember_id=111111,
            mapping=RpcOrganizationMemberMappingUpdate(
                role=self.organization.default_role,
                user_id=10001,
                email=None,
                inviter_id=self.user.id,
                invite_status=None,
            ),
        )

        omm = OrganizationMemberMapping.objects.get(
            organization_id=self.organization.id, organizationmember_id=111111
        )
        assert not omm.user_id
        assert omm.inviter_id == self.user.id

    def test_upsert_stale_inviter_id(self) -> None:
        self.user
        self.organization

        with transaction.atomic(router.db_for_write(OrganizationMemberMapping)):
            organizationmember_mapping_service.upsert_mapping(
                organization_id=self.organization.id,
                organizationmember_id=111111,
                mapping=RpcOrganizationMemberMappingUpdate(
                    role=self.organization.default_role,
                    user_id=self.user.id,
                    email=None,
                    inviter_id=1000001,
                    invite_status=None,
                ),
            )

            omm = OrganizationMemberMapping.objects.get(
                organization_id=self.organization.id, organizationmember_id=111111
            )
            assert omm.user_id == self.user.id
            assert omm.inviter_id is None

    def test_upsert_email_invite(self) -> None:
        om = OrganizationMember(
            role="member",
            email="foo@example.com",
            organization_id=self.organization.id,
        )
        rpc_orgmember_mapping = organizationmember_mapping_service.upsert_mapping(
            organization_id=self.organization.id,
            organizationmember_id=111111,
            mapping=RpcOrganizationMemberMappingUpdate.from_orm(om),
        )

        assert rpc_orgmember_mapping is not None
        assert rpc_orgmember_mapping.email == "foo@example.com"
        assert rpc_orgmember_mapping.user_id is None
        assert rpc_orgmember_mapping.organization_id == self.organization.id

        om.user_id = self.create_user().id
        om.email = None

        rpc_orgmember_mapping = organizationmember_mapping_service.upsert_mapping(
            organization_id=self.organization.id,
            organizationmember_id=111111,
            mapping=RpcOrganizationMemberMappingUpdate.from_orm(om),
        )

        assert rpc_orgmember_mapping is not None
        assert rpc_orgmember_mapping.user_id == om.user_id

    def test_upsert_happy_path(self) -> None:
        inviter = self.create_user("foo@example.com")
        with assume_test_silo_mode(SiloMode.CELL):
            om_id = OrganizationMember.objects.get(
                organization_id=self.organization.id, user_id=self.user.id
            ).id

        rpc_orgmember_mapping = organizationmember_mapping_service.upsert_mapping(
            organization_id=self.organization.id,
            organizationmember_id=om_id,
            mapping=RpcOrganizationMemberMappingUpdate(
                role="member",
                user_id=self.user.id,
                email=None,
                inviter_id=inviter.id,
                invite_status=InviteStatus.REQUESTED_TO_BE_INVITED.value,
            ),
        )
        orgmember_mapping = OrganizationMemberMapping.objects.get(
            organization_id=self.organization.id
        )

        assert rpc_orgmember_mapping is not None
        assert (
            rpc_orgmember_mapping.organizationmember_id == orgmember_mapping.organizationmember_id
        )
        assert rpc_orgmember_mapping.date_added == orgmember_mapping.date_added
        assert (
            rpc_orgmember_mapping.organization_id
            == orgmember_mapping.organization_id
            == self.organization.id
        )
        assert rpc_orgmember_mapping.role == orgmember_mapping.role == "member"
        assert rpc_orgmember_mapping.user_id == orgmember_mapping.user_id == self.user.id
        assert rpc_orgmember_mapping.email is orgmember_mapping.email is None
        assert rpc_orgmember_mapping.inviter_id == orgmember_mapping.inviter_id == inviter.id
        assert (
            rpc_orgmember_mapping.invite_status
            == orgmember_mapping.invite_status
            == InviteStatus.REQUESTED_TO_BE_INVITED.value
        )

    def test_upsert_leaves_user_update_outboxes_pending(self) -> None:
        user = self.create_user()

        organizationmember_mapping_service.upsert_mapping(
            organization_id=self.organization.id,
            organizationmember_id=111111,
            mapping=RpcOrganizationMemberMappingUpdate(
                role=self.organization.default_role,
                user_id=user.id,
                email=None,
                inviter_id=None,
                invite_status=None,
            ),
        )

        assert ControlOutbox.objects.filter(
            category=OutboxCategory.USER_UPDATE, object_identifier=user.id
        ).exists()

    def test_attaching_user_clears_cached_user_on_cell(self) -> None:
        cache.clear()
        user = self.create_user()
        member = self.create_member(organization=self.organization, email=user.email)
        with assume_test_silo_mode(SiloMode.CELL):
            cached_user = user_service.get_user(user_id=user.id)
            cached_users = user_service.get_many_by_id(ids=[user.id])
        assert cached_user is not None
        assert not cached_user.has_2fa()
        assert not cached_users[0].has_2fa()

        # The user has no mapping yet, so this update is not sent to the cell
        TotpInterface().enroll(user)

        with assume_test_silo_mode(SiloMode.CELL):
            member.set_user(user.id)
            member.save()

            current_user = user_service.get_user(user_id=user.id)
            current_users = user_service.get_many_by_id(ids=[user.id])
        assert current_user is not None
        assert current_user.has_2fa()
        assert current_users[0].has_2fa()

    def test_create_mapping_updates_org_members(self) -> None:
        assert self.user.is_active
        self.user.is_active = False
        self.user.save()

        with outbox_runner():
            org = self.create_organization("test", owner=self.user)
        with assume_test_silo_mode(SiloMode.CELL):
            om = OrganizationMember.objects.get(organization_id=org.id, user_id=self.user.id)
        assert not om.user_is_active

    def test_save_user_pushes_is_active(self) -> None:
        with outbox_runner():
            org = self.create_organization("test", owner=self.user)
        with assume_test_silo_mode(SiloMode.CELL):
            om = OrganizationMember.objects.get(organization_id=org.id, user_id=self.user.id)
        assert om.user_is_active

        with outbox_runner():
            self.user.is_active = False
            self.user.save()

        with assume_test_silo_mode(SiloMode.CELL):
            om.refresh_from_db()
        assert not om.user_is_active

    def test_update_user_pushes_is_active(self) -> None:
        with outbox_runner():
            org = self.create_organization("test", owner=self.user)
        with assume_test_silo_mode(SiloMode.CELL):
            om = OrganizationMember.objects.get(organization_id=org.id, user_id=self.user.id)
        assert om.user_is_active

        with outbox_runner():
            self.user.update(is_active=False)

        om.refresh_from_db()
        assert not om.user_is_active


class ReceiverTest(TransactionTestCase, HybridCloudTestMixin):
    def test_process_organization_member_update_receiver(self) -> None:
        inviter = self.create_user("foo@example.com")
        assert OrganizationMember.objects.all().count() == 0

        with assume_test_silo_mode(SiloMode.CONTROL):
            assert OrganizationMemberMapping.objects.all().count() == 0

        fields = {
            "organization_id": self.organization.id,
            "role": "member",
            "email": "mail@testserver.com",
            "inviter_id": inviter.id,
            "invite_status": InviteStatus.REQUESTED_TO_JOIN.value,
        }

        # Creation step of receiver
        org_member = OrganizationMember.objects.create(**fields)

        assert OrganizationMember.objects.all().count() == 2
        with assume_test_silo_mode(SiloMode.CONTROL):
            # rows are created for owner, and invited member.
            assert OrganizationMemberMapping.objects.all().count() == 2

        for org_member in OrganizationMember.objects.all().iterator():
            self.assert_org_member_mapping(org_member=org_member)

        # Update step of receiver
        org_member.update(role="owner")

        assert OrganizationMember.objects.all().count() == 2
        with assume_test_silo_mode(SiloMode.CONTROL):
            assert OrganizationMemberMapping.objects.all().count() == 2

        for org_member in OrganizationMember.objects.all().iterator():
            self.assert_org_member_mapping(org_member=org_member)

    def test_process_organization_member_deletes_receiver(self) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            inviter = self.create_user("foo@example.com")
            assert OrganizationMemberMapping.objects.all().count() == 0
        fields = {
            "organization_id": self.organization.id,
            "role": "member",
            "email": "mail@testserver.com",
            "inviter_id": inviter.id,
            "invite_status": InviteStatus.REQUESTED_TO_JOIN.value,
        }
        org_member = OrganizationMember.objects.create(**fields)

        assert OrganizationMember.objects.all().count() == 2
        with assume_test_silo_mode(SiloMode.CONTROL):
            # rows are created for owner, and invited member.
            assert OrganizationMemberMapping.objects.all().count() == 2

        for om in OrganizationMember.objects.all().iterator():
            self.assert_org_member_mapping(org_member=om)

        with outbox_runner():
            org_member.delete()

        assert OrganizationMember.objects.all().count() == 1
        with assume_test_silo_mode(SiloMode.CONTROL):
            assert OrganizationMemberMapping.objects.all().count() == 1
            self.assert_org_member_mapping_not_exists(org_member=org_member)


@control_silo_test
class RemoveOrganizationFromTokensTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.member = self.create_user()
        self.first = self.create_organization(owner=self.member)
        self.second = self.create_organization(owner=self.member)

    def create_token(self, *organizations: Organization) -> ApiToken:
        token = ApiToken.objects.create(user=self.member, all_organizations=False)
        for organization in organizations:
            ApiTokenOrganization.objects.create(api_token=token, organization_id=organization.id)
        return token

    def get_replicated_organization_ids(self, token: ApiToken) -> list[int] | None:
        with assume_test_silo_mode(SiloMode.CELL):
            return ApiTokenReplica.objects.get(apitoken_id=token.id).organization_ids

    def test_leaving_an_organization(self) -> None:
        personal = self.create_token(self.first, self.second)
        application = ApiApplication.objects.create(owner=self.member, name="app")
        authorization = ApiAuthorization.objects.create(
            user=self.member, application=application, all_organizations=False
        )
        for organization in (self.first, self.second):
            ApiAuthorizationOrganization.objects.create(
                api_authorization=authorization, organization_id=organization.id
            )
        app_token = ApiToken.objects.create(user=self.member, application=application)

        with assume_test_silo_mode(SiloMode.CELL), outbox_runner():
            OrganizationMember.objects.get(
                organization_id=self.first.id, user_id=self.member.id
            ).delete()

        for token in (personal, app_token):
            assert token.organization_ids == [self.second.id]
            assert self.get_replicated_organization_ids(token) == [self.second.id]

    def test_member_who_becomes_a_pending_invite(self) -> None:
        token = self.create_token(self.first, self.second)

        with assume_test_silo_mode(SiloMode.CELL), outbox_runner():
            member = OrganizationMember.objects.get(
                organization_id=self.first.id, user_id=self.member.id
            )
            member.remove_user()
            member.save()

        assert token.organization_ids == [self.second.id]
        assert self.get_replicated_organization_ids(token) == [self.second.id]

    def test_merging_another_member_keeps_the_organization(self) -> None:
        token = self.create_token(self.first)
        duplicate = self.create_user()
        self.create_member(organization=self.first, user=duplicate)

        with assume_test_silo_mode(SiloMode.MONOLITH), outbox_runner():
            duplicate.merge_to(self.member)

        assert token.organization_ids == [self.first.id]

    def test_other_tokens_stay_the_same(self) -> None:
        unlimited = ApiToken.objects.create(user=self.member)
        other_user = self.create_user()
        self.create_member(organization=self.first, user=other_user)
        other = ApiToken.objects.create(user=other_user, all_organizations=False)
        ApiTokenOrganization.objects.create(api_token=other, organization_id=self.first.id)

        with assume_test_silo_mode(SiloMode.CELL), outbox_runner():
            OrganizationMember.objects.get(
                organization_id=self.first.id, user_id=self.member.id
            ).delete()

        assert unlimited.organization_ids is None
        assert other.organization_ids == [self.first.id]


@control_silo_test
class ConcurrentRemoveOrganizationFromTokensTest(TransactionTestCase):
    def test_takes_an_organization_that_is_being_added(self) -> None:
        organization = self.create_organization(owner=self.user)
        token = ApiToken.objects.create(user=self.user, all_organizations=False)
        mapping = OrganizationMemberMapping.objects.get(
            organization_id=organization.id, user_id=self.user.id
        )
        assert mapping.organizationmember_id is not None
        organizationmember_id = mapping.organizationmember_id

        def leave() -> None:
            close_old_connections()
            try:
                organizationmember_mapping_service.delete(
                    organization_id=organization.id, organizationmember_id=organizationmember_id
                )
            finally:
                close_old_connections()

        with ContextPropagatingThreadPoolExecutor(max_workers=1) as executor:
            with transaction.atomic(router.db_for_write(ApiToken)):
                # What an edit of the token does: lock the membership, then add the organization.
                OrganizationMemberMapping.objects.select_for_update().get(id=mapping.id)
                ApiTokenOrganization.objects.create(
                    api_token=token, organization_id=organization.id
                )
                future = executor.submit(leave)
                with pytest.raises(TimeoutError):
                    future.result(timeout=1)
            future.result(timeout=10)

        assert token.organization_ids == []
