from collections.abc import Callable
from dataclasses import replace
from unittest.mock import MagicMock, patch

import orjson
from django.core import mail
from django.test import override_settings
from django.urls import reverse
from rest_framework.response import Response

from sentry import roles
from sentry.api.endpoints.accept_organization_invite import get_invite_state
from sentry.api.invite_helper import ApiInviteHelper
from sentry.core.endpoints.organization_member_index import OrganizationMemberRequestSerializer
from sentry.core.endpoints.organization_member_utils import TeamAssignment
from sentry.models.apikey import ApiKey
from sentry.models.organizationmember import InviteStatus, OrganizationMember
from sentry.models.organizationmemberteam import OrganizationMemberTeam
from sentry.models.team import TeamStatus
from sentry.roles import organization_roles
from sentry.roles.manager import OrganizationRole
from sentry.silo.base import SiloMode
from sentry.testutils.cases import APITestCase, TestCase
from sentry.testutils.helpers import Feature, with_feature
from sentry.testutils.helpers.roles import granular_roles_granting
from sentry.testutils.hybrid_cloud import HybridCloudTestMixin
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import assume_test_silo_mode, assume_test_silo_mode_of
from sentry.users.models.authenticator import Authenticator
from sentry.users.models.user import User
from sentry.users.models.useremail import UserEmail
from sentry.viewer_context import Actor, ActorType, ViewerContext, encode_viewer_context


def mock_organization_roles_get_factory(
    original_organization_roles_get: Callable[[str], OrganizationRole],
) -> Callable[[str], OrganizationRole]:
    def wrapped_method(role: str) -> OrganizationRole:
        # emulate the 'member' role not having team-level permissions
        role_obj = original_organization_roles_get(role)
        if role == "member":
            return replace(role_obj, is_team_roles_allowed=False)
        return role_obj

    return wrapped_method


class OrganizationMemberRequestSerializerTest(TestCase):
    def test_valid(self) -> None:
        context = {"organization": self.organization, "allowed_roles": [roles.get("member")]}
        data = {
            "email": "eric@localhost",
            "orgRole": "member",
            "teamRoles": [{"teamSlug": self.team.slug, "role": None}],
        }

        serializer = OrganizationMemberRequestSerializer(context=context, data=data)
        assert serializer.is_valid()
        assert serializer.validated_data["teamRoles"] == (TeamAssignment(self.team, None),)

    def test_valid_deprecated_fields(self) -> None:
        context = {"organization": self.organization, "allowed_roles": [roles.get("member")]}
        data = {"email": "eric@localhost", "role": "member", "teams": [self.team.slug]}

        serializer = OrganizationMemberRequestSerializer(context=context, data=data)
        assert serializer.is_valid()

    def test_gets_team_objects(self) -> None:
        context = {"organization": self.organization, "allowed_roles": [roles.get("member")]}
        data = {
            "email": "eric@localhost",
            "orgRole": "member",
            "teamRoles": [{"teamSlug": self.team.slug, "role": "admin"}],
        }

        serializer = OrganizationMemberRequestSerializer(context=context, data=data)
        assert serializer.is_valid()
        assert serializer.validated_data["teamRoles"] == (
            TeamAssignment(self.team, roles.team_roles.get("admin")),
        )

    def test_gets_team_objects_with_deprecated_field(self) -> None:
        context = {"organization": self.organization, "allowed_roles": [roles.get("member")]}
        data = {"email": "eric@localhost", "orgRole": "member", "teams": [self.team.slug]}

        serializer = OrganizationMemberRequestSerializer(context=context, data=data)
        assert serializer.is_valid()
        assert serializer.validated_data["teams"][0] == self.team

    def test_team_roles_reject_unavailable_teams(self) -> None:
        foreign_team = self.create_team(
            organization=self.create_organization(), slug="foreign-team"
        )
        inactive_team = self.create_team(
            organization=self.organization, status=TeamStatus.PENDING_DELETION
        )
        context = {"organization": self.organization, "allowed_roles": [roles.get("member")]}

        for slugs in [[foreign_team.slug], [inactive_team.slug], [self.team.slug, self.team.slug]]:
            serializer = OrganizationMemberRequestSerializer(
                context=context,
                data={
                    "email": "invitee@example.com",
                    "orgRole": "member",
                    "teamRoles": [{"teamSlug": slug, "role": None} for slug in slugs],
                },
            )

            assert not serializer.is_valid()
            assert serializer.errors == {"teamRoles": ["Invalid teams"]}

    def test_invalid_email(self) -> None:
        org = self.create_organization()
        user = self.create_user()
        member = self.create_member(organization=org, email=user.email)

        context = {"organization": org, "allowed_roles": [roles.get("member")]}
        data = {"email": user.email, "orgRole": "member", "teamRoles": []}

        serializer = OrganizationMemberRequestSerializer(context=context, data=data)
        assert not serializer.is_valid()
        assert serializer.errors == {"email": [f"The user {user.email} has already been invited"]}

        request = self.make_request(user=user)

        with assume_test_silo_mode(SiloMode.CONTROL):
            UserEmail.objects.filter(user=user, email=user.email).update(is_verified=False)

            invite_state = get_invite_state(member.id, org.slug, user.id)
            assert invite_state, "Expected invite state, logic bug?"
            invite_helper = ApiInviteHelper(
                request=request, invite_context=invite_state, token=None
            )
            invite_helper.accept_invite(user)

        serializer = OrganizationMemberRequestSerializer(context=context, data=data)
        assert not serializer.is_valid()
        assert serializer.errors == {"email": [f"The user {user.email} is already a member"]}

    def test_invalid_team_invites(self) -> None:
        context = {"organization": self.organization, "allowed_roles": [roles.get("member")]}
        data = {"email": "eric@localhost", "orgRole": "member", "teams": ["faketeam"]}

        serializer = OrganizationMemberRequestSerializer(context=context, data=data)

        assert not serializer.is_valid()
        assert serializer.errors == {"teams": ["Invalid teams"]}

    def test_invalid_org_role(self) -> None:
        context = {"organization": self.organization, "allowed_roles": [roles.get("member")]}
        data = {"email": "eric@localhost", "orgRole": "owner", "teamRoles": []}

        serializer = OrganizationMemberRequestSerializer(context=context, data=data)

        assert not serializer.is_valid()
        assert serializer.errors == {
            "orgRole": ["You do not have permission to set that org-level role"]
        }

    @with_feature({"organizations:team-roles": False})
    def test_deprecated_org_role_without_flag(self) -> None:
        context = {
            "organization": self.organization,
            "allowed_roles": [roles.get("admin"), roles.get("member")],
        }
        data = {"email": "eric@localhost", "orgRole": "admin", "teamRoles": []}

        serializer = OrganizationMemberRequestSerializer(context=context, data=data)
        assert serializer.is_valid()

    @with_feature("organizations:team-roles")
    def test_deprecated_org_role_with_flag(self) -> None:
        context = {
            "organization": self.organization,
            "allowed_roles": [roles.get("admin"), roles.get("member")],
        }
        data = {"email": "eric@localhost", "orgRole": "admin", "teamRoles": []}

        serializer = OrganizationMemberRequestSerializer(context=context, data=data)

        assert serializer.is_valid()

    def test_invalid_team_role(self) -> None:
        context = {"organization": self.organization, "allowed_roles": [roles.get("member")]}
        data = {
            "email": "eric@localhost",
            "orgRole": "member",
            "teamRoles": [{"teamSlug": self.team.slug, "role": "no-such-team-role"}],
        }

        serializer = OrganizationMemberRequestSerializer(context=context, data=data)

        assert not serializer.is_valid()
        assert serializer.errors == {
            "teamRoles": [{"role": ['"no-such-team-role" is not a valid choice.']}]
        }

    @with_feature("organizations:invite-billing")
    def test_valid_invite_billing_member(self) -> None:
        context = {"organization": self.organization, "allowed_roles": [roles.get("member")]}
        data = {
            "email": "bill@localhost",
            "orgRole": "billing",
            "teamRoles": [],
        }

        serializer = OrganizationMemberRequestSerializer(context=context, data=data)
        assert serializer.is_valid()

    def test_invalid_invite_billing_member(self) -> None:
        context = {"organization": self.organization, "allowed_roles": [roles.get("member")]}
        data = {
            "email": "bill@localhost",
            "orgRole": "billing",
            "teamRoles": [],
        }

        serializer = OrganizationMemberRequestSerializer(context=context, data=data)
        assert not serializer.is_valid()


class OrganizationMemberListTestBase(APITestCase):
    endpoint = "sentry-api-0-organization-member-index"

    def setUp(self) -> None:
        self.user2 = self.create_user("bar@localhost", username="bar")
        self.create_member(organization=self.organization, user=self.user2)
        self.external_user = self.create_external_user(self.user2, self.organization)

        self.create_user("baz@localhost", username="baz")

        self.login_as(self.user)


class OrganizationMemberListTest(OrganizationMemberListTestBase, HybridCloudTestMixin):
    def test_simple(self) -> None:
        response = self.get_success_response(self.organization.slug)

        assert len(response.data) == 2
        assert response.data[0]["email"] == self.user.email
        assert response.data[1]["email"] == self.user2.email
        assert not response.data[0]["pending"]
        assert not response.data[0]["expired"]

    def test_staff_simple(self) -> None:
        staff_user = self.create_user("staff@localhost", is_staff=True)
        self.login_as(user=staff_user, staff=True)
        response = self.get_success_response(self.organization.slug)

        assert len(response.data) == 2
        assert response.data[0]["email"] == self.user.email
        assert response.data[1]["email"] == self.user2.email
        assert not response.data[0]["pending"]
        assert not response.data[0]["expired"]

    def test_empty_query(self) -> None:
        response = self.get_success_response(self.organization.slug, qs_params={"query": ""})

        assert len(response.data) == 2
        assert response.data[0]["email"] == self.user.email
        assert response.data[1]["email"] == self.user2.email

    def test_query(self) -> None:
        response = self.get_success_response(self.organization.slug, qs_params={"query": "bar"})

        assert len(response.data) == 1
        assert response.data[0]["email"] == self.user2.email

    def test_id_query(self) -> None:
        member = OrganizationMember.objects.create(
            email="billy@localhost", organization=self.organization
        )
        response = self.get_success_response(
            self.organization.slug, qs_params={"query": f"id:{member.id}"}
        )

        assert len(response.data) == 1
        assert response.data[0]["email"] == "billy@localhost"

    def test_id_query_with_invalid_value(self) -> None:
        response = self.get_success_response(
            self.organization.slug, qs_params={"query": "id:not-a-number"}
        )
        assert len(response.data) == 0

    def test_user_id_query(self) -> None:
        user = self.create_user("zoo@localhost", username="zoo")
        OrganizationMember.objects.create(user_id=user.id, organization=self.organization)
        response = self.get_success_response(
            self.organization.slug, qs_params={"query": f"user.id:{user.id}"}
        )

        assert len(response.data) == 1
        assert response.data[0]["email"] == "zoo@localhost"

    def test_user_id_query_with_invalid_value(self) -> None:
        response = self.get_success_response(
            self.organization.slug, qs_params={"query": "user.id:undefined"}
        )
        assert len(response.data) == 0

    def test_query_null_user(self) -> None:
        OrganizationMember.objects.create(email="billy@localhost", organization=self.organization)
        response = self.get_success_response(self.organization.slug, qs_params={"query": "bill"})

        assert len(response.data) == 1
        assert response.data[0]["email"] == "billy@localhost"

    def test_list_with_missing_user(self) -> None:
        # We can't guarantee that a user will always exist, due to tombstone
        # deletions, so we need to ensure we can still serialize the org member.
        secondary_user = self.create_user("secondary@localhost", username="dos")
        OrganizationMember.objects.create(
            user_id=secondary_user.id, email=None, organization=self.organization
        )
        user_id = secondary_user.id
        with assume_test_silo_mode_of(User):
            secondary_user.delete()

        response = self.get_success_response(
            self.organization.slug, qs_params={"query": f"user.id:{user_id}"}
        )
        assert len(response.data) == 1
        assert response.data[0]["email"] == ""

    def test_email_query(self) -> None:
        response = self.get_success_response(
            self.organization.slug, qs_params={"query": self.user.email}
        )

        assert len(response.data) == 1
        assert response.data[0]["email"] == self.user.email

    def test_user_email_email_query(self) -> None:
        self.create_useremail(self.user, "baz@localhost")
        response = self.get_success_response(
            self.organization.slug, qs_params={"query": "email:baz@localhost"}
        )

        assert len(response.data) == 1
        assert response.data[0]["email"] == self.user.email

    def test_scope_query(self) -> None:
        response = self.get_success_response(
            self.organization.slug, qs_params={"query": 'scope:"invalid:scope"'}
        )
        assert len(response.data) == 0

        response = self.get_success_response(
            self.organization.slug, qs_params={"query": 'scope:"org:admin"'}
        )
        assert len(response.data) == 1
        assert response.data[0]["email"] == self.user.email

    def test_scope_query_granular_scope(self) -> None:
        response = self.get_success_response(
            self.organization.slug, qs_params={"query": 'scope:"dashboard:read"'}
        )
        assert len(response.data) == 0

    @with_feature("organizations:granular-permission-scopes")
    def test_scope_query_granular_scope_with_feature(self) -> None:
        response = self.get_success_response(
            self.organization.slug, qs_params={"query": 'scope:"dashboard:read"'}
        )
        assert len(response.data) == 2
        assert {member["email"] for member in response.data} == {
            self.user.email,
            self.user2.email,
        }

    def test_role_query(self) -> None:
        response = self.get_success_response(
            self.organization.slug, qs_params={"query": "role:member"}
        )
        assert len(response.data) == 1
        assert response.data[0]["email"] == self.user2.email

        response = self.get_success_response(
            self.organization.slug, qs_params={"query": "role:owner"}
        )
        assert len(response.data) == 1
        assert response.data[0]["email"] == self.user.email

    def test_is_invited_query(self) -> None:
        response = self.get_success_response(
            self.organization.slug, qs_params={"query": "isInvited:true"}
        )
        assert len(response.data) == 0

        invited_member = self.create_member(
            organization=self.organization,
            email="invited-member@example.com",
            invite_status=InviteStatus.APPROVED.value,
        )

        response = self.get_success_response(
            self.organization.slug, qs_params={"query": "isInvited:true"}
        )
        assert len(response.data) == 1
        assert response.data[0]["email"] == invited_member.email

        response = self.get_success_response(
            self.organization.slug, qs_params={"query": "isInvited:false"}
        )
        assert len(response.data) == 2

    def test_sso_linked_query(self) -> None:
        response = self.get_success_response(
            self.organization.slug, qs_params={"query": "ssoLinked:true"}
        )
        assert len(response.data) == 0

        user = self.create_user("morty@localhost", username="morty")
        sso_member = self.create_member(
            organization=self.organization,
            user=user,
            invite_status=InviteStatus.APPROVED.value,
            flags=OrganizationMember.flags["sso:linked"],
        )

        response = self.get_success_response(
            self.organization.slug, qs_params={"query": "ssoLinked:true"}
        )
        assert len(response.data) == 1
        assert sso_member.email is None
        assert response.data[0]["name"] == response.data[0]["user"]["email"] == user.email

        response = self.get_success_response(
            self.organization.slug, qs_params={"query": "ssoLinked:false"}
        )
        assert len(response.data) == 2

    def test_2fa_enabled_query(self) -> None:
        response = self.get_success_response(
            self.organization.slug, qs_params={"query": "has2fa:true"}
        )
        assert len(response.data) == 0

        user = self.create_user("morty@localhost", username="morty")
        member_2fa = self.create_member(
            organization=self.organization,
            user=user,
            invite_status=InviteStatus.APPROVED.value,
        )

        # Two authenticators to ensure the user list is distinct
        with assume_test_silo_mode(SiloMode.CONTROL):
            Authenticator.objects.create(user_id=user.id, type=1, config={})
            Authenticator.objects.create(user_id=user.id, type=2, config={})

        response = self.get_success_response(
            self.organization.slug, qs_params={"query": "has2fa:true"}
        )
        assert len(response.data) == 1
        assert member_2fa.email is None
        assert response.data[0]["name"] == response.data[0]["user"]["email"] == user.email

        response = self.get_success_response(
            self.organization.slug, qs_params={"query": "has2fa:false"}
        )
        assert len(response.data) == 2

    def test_has_external_users_query(self) -> None:
        response = self.get_success_response(
            self.organization.slug, qs_params={"query": "hasExternalUsers:true"}
        )
        assert len(response.data) == 1
        assert response.data[0]["email"] == self.user2.email

        response = self.get_success_response(
            self.organization.slug, qs_params={"query": "hasExternalUsers:false"}
        )
        assert len(response.data) == 1
        assert response.data[0]["email"] == self.user.email

    def test_cannot_get_unapproved_invites(self) -> None:
        join_request = "test@email.com"
        invite_request = "test@gmail.com"

        self.create_member(
            organization=self.organization,
            email=join_request,
            invite_status=InviteStatus.REQUESTED_TO_JOIN.value,
        )

        self.create_member(
            organization=self.organization,
            email=invite_request,
            invite_status=InviteStatus.REQUESTED_TO_BE_INVITED.value,
        )

        response = self.get_success_response(self.organization.slug)
        assert len(response.data) == 2
        assert response.data[0]["email"] == self.user.email
        assert response.data[1]["email"] == self.user2.email

        response = self.get_success_response(
            self.organization.slug, qs_params={"query": f"email:{join_request}"}
        )
        assert response.data == []

        response = self.get_success_response(
            self.organization.slug, qs_params={"query": f"email:{invite_request}"}
        )
        assert response.data == []

    def test_owner_invites(self) -> None:
        data = {"email": "eric@localhost", "role": "owner", "teams": [self.team.slug]}
        response = self.get_success_response(self.organization.slug, method="post", **data)
        assert response.data["email"] == "eric@localhost"

    def test_valid_for_invites(self) -> None:
        data = {"email": "foo@example.com", "orgRole": "manager", "teams": [self.team.slug]}
        with self.settings(SENTRY_ENABLE_INVITES=True), self.tasks():
            self.get_success_response(self.organization.slug, method="post", **data)

        member = OrganizationMember.objects.get(
            organization=self.organization, email="foo@example.com"
        )

        assert member.user_id is None
        assert member.role == "manager"
        self.assert_org_member_mapping(org_member=member)

        om_teams = OrganizationMemberTeam.objects.filter(organizationmember=member.id)

        assert len(om_teams) == 1
        assert om_teams[0].team_id == self.team.id

        assert len(mail.outbox) == 1
        assert mail.outbox[0].to == ["foo@example.com"]
        assert mail.outbox[0].subject == f"Join {self.organization.name} in using Sentry"

    def test_existing_user_for_invite(self) -> None:
        user = self.create_user("foobar@example.com")
        member = OrganizationMember.objects.create(
            organization=self.organization, user_id=user.id, role="member"
        )

        data = {"email": user.email, "role": "member", "teams": [self.team.slug]}
        with self.settings(SENTRY_ENABLE_INVITES=True):
            self.get_error_response(self.organization.slug, method="post", **data, status_code=400)

        member = OrganizationMember.objects.get(id=member.id)
        assert member.email is None
        assert member.role == "member"

    def test_cannot_invite_when_already_invited(self) -> None:
        user = self.create_user("foobar@example.com")
        member = OrganizationMember.objects.create(
            organization=self.organization,
            invite_status=InviteStatus.APPROVED.value,
            role="member",
            email=user.email,
        )

        data = {"email": user.email, "role": "member", "teams": [self.team.slug]}
        with self.settings(SENTRY_ENABLE_INVITES=True):
            self.get_error_response(self.organization.slug, method="post", **data, status_code=400)

        member = OrganizationMember.objects.get(id=member.id)
        assert member.email == user.email  # email is not cleared until user accepts invite
        assert member.role == "member"

    def test_can_invite_with_invites_to_other_orgs(self) -> None:
        email = "test@gmail.com"
        org = self.create_organization(slug="diff-org")
        OrganizationMember.objects.create(email=email, organization=org)

        data = {"email": email, "role": "member", "teams": [self.team.slug]}
        with self.settings(SENTRY_ENABLE_INVITES=True), self.tasks():
            self.get_success_response(self.organization.slug, method="post", **data)

        member = OrganizationMember.objects.get(organization=self.organization, email=email)
        assert len(mail.outbox) == 1
        assert member.role == "member"
        self.assert_org_member_mapping(org_member=member)

    def test_valid_for_direct_add(self) -> None:
        user = self.create_user("baz@example.com")

        data = {"email": user.email, "role": "member", "teams": [self.team.slug]}
        with self.settings(SENTRY_ENABLE_INVITES=False):
            self.get_success_response(self.organization.slug, method="post", **data)

        member = OrganizationMember.objects.get(organization=self.organization, email=user.email)
        assert len(mail.outbox) == 0
        assert member.role == "member"
        self.assert_org_member_mapping(org_member=member)

    def test_invalid_user_for_direct_add(self) -> None:
        data = {"email": "notexisting@example.com", "role": "manager", "teams": [self.team.slug]}
        with self.settings(SENTRY_ENABLE_INVITES=False):
            self.get_success_response(self.organization.slug, method="post", **data)

        member = OrganizationMember.objects.get(
            organization=self.organization, email="notexisting@example.com"
        )
        assert len(mail.outbox) == 0
        assert member.role == "manager"
        self.assert_org_member_mapping(org_member=member)

    @with_feature({"organizations:team-roles": False})
    def test_can_invite_retired_role_without_flag(self) -> None:
        data = {"email": "baz@example.com", "role": "admin", "teams": [self.team.slug]}

        with self.settings(SENTRY_ENABLE_INVITES=True):
            self.get_success_response(self.organization.slug, method="post", **data)

    @with_feature("organizations:team-roles")
    def test_cannot_invite_retired_role_with_flag(self) -> None:
        data = {"email": "baz@example.com", "role": "admin", "teams": [self.team.slug]}

        with self.settings(SENTRY_ENABLE_INVITES=True):
            response = self.get_error_response(
                self.organization.slug, method="post", **data, status_code=400
            )
        assert (
            response.data["role"][0]
            == "The role 'admin' is deprecated and may no longer be assigned."
        )

    def test_does_not_include_secondary_emails(self) -> None:
        # Create a user with multiple email addresses
        user3 = self.create_user("primary@example.com", username="multi_email_user")
        self.create_useremail(user3, "secondary1@example.com")
        self.create_useremail(user3, "secondary2@example.com")

        # Add user to organization
        self.create_member(organization=self.organization, user=user3)

        response = self.get_success_response(self.organization.slug)

        # Find the member in the response
        member_data = next(m for m in response.data if m["email"] == "primary@example.com")

        # Check that only primary email is present and no other email addresses are exposed
        assert member_data["email"] == "primary@example.com"
        assert member_data["user"]["emails"] == []
        assert all("email" not in team for team in member_data.get("teams", []))
        assert all("email" not in role for role in member_data.get("teamRoles", []))

    def test_does_not_include_placeholder_org_members(self) -> None:
        # do not list the placeholder org members created for OrganizationMemberInvite objects
        user = self.create_user("real@member.com")
        self.create_member(organization=self.organization, user=user)
        invite = self.create_member_invite(organization=self.organization)
        placeholder_member = invite.organization_member

        response = self.get_success_response(self.organization.slug)

        # check that the placeholder org member is not serialized
        member_ids = [m["id"] for m in response.data]
        assert str(placeholder_member.id) not in member_ids


class OrganizationMemberPermissionRoleTest(OrganizationMemberListTestBase, HybridCloudTestMixin):
    method = "post"

    def invite_all_helper(self, role: str) -> None:
        invite_roles = ["owner", "manager", "member"]

        user = self.create_user("user@localhost")
        member = self.create_member(user=user, organization=self.organization, role=role)
        self.login_as(user=user)

        self.organization.flags.disable_member_invite = True
        self.organization.save()

        allowed_roles = member.get_allowed_org_roles_to_invite()

        for invite_role in invite_roles:
            data = {
                "email": f"{invite_role}_1@localhost",
                "role": invite_role,
                "teamRoles": [
                    {"teamSlug": self.team.slug, "role": "contributor"},
                ],
            }
            if role == "member" or role == "admin":
                self.get_error_response(self.organization.slug, **data, status_code=403)
            elif any(invite_role == allowed_role.id for allowed_role in allowed_roles):
                self.get_success_response(self.organization.slug, **data, status_code=201)
            else:
                self.get_error_response(self.organization.slug, **data, status_code=400)

        self.organization.flags.disable_member_invite = False
        self.organization.save()

        for invite_role in invite_roles:
            data = {
                "email": f"{invite_role}_2@localhost",
                "role": invite_role,
                "teamRoles": [
                    {"teamSlug": self.team.slug, "role": "contributor"},
                ],
            }
            if any(invite_role == allowed_role.id for allowed_role in allowed_roles):
                self.get_success_response(self.organization.slug, **data, status_code=201)
            else:
                self.get_error_response(self.organization.slug, **data, status_code=400)

    def invite_to_other_team_helper(self, role: str) -> None:
        user = self.create_user("inviter@localhost")
        self.create_member(user=user, organization=self.organization, role=role, teams=[self.team])
        self.login_as(user=user)

        other_team = self.create_team(organization=self.organization, name="Moo Deng's Team")

        def get_data(
            email: str, other_team_invite: bool = False, use_team_roles: bool = True
        ) -> dict[str, str | list[dict[str, str]] | list[str]]:
            team_slug = other_team.slug if other_team_invite else self.team.slug
            data: dict[str, str | list[dict[str, str]] | list[str]] = {
                "email": f"{email}@localhost",
                "role": "member",
            }

            if use_team_roles:
                data["teamRoles"] = [{"teamSlug": team_slug, "role": "contributor"}]
            else:
                data["teams"] = [team_slug]

            return data

        # members can never invite members if disable_member_invite = True
        self.organization.flags.allow_joinleave = True
        self.organization.flags.disable_member_invite = True
        self.organization.save()
        response = self.get_error_response(
            self.organization.slug, **get_data("foo1"), status_code=403
        )
        assert response.data.get("detail") == "You do not have permission to perform this action."

        self.organization.flags.allow_joinleave = False
        self.organization.flags.disable_member_invite = True
        self.organization.save()
        response = self.get_error_response(
            self.organization.slug, **get_data("foo2"), status_code=403
        )
        assert response.data.get("detail") == "You do not have permission to perform this action."

        # members can only invite members to teams they are in if allow_joinleave = False
        self.organization.flags.allow_joinleave = False
        self.organization.flags.disable_member_invite = False
        self.organization.save()
        self.get_success_response(self.organization.slug, **get_data("foo3"), status_code=201)
        response = self.get_error_response(
            self.organization.slug, **get_data("foo4", True), status_code=400
        )
        assert (
            response.data.get("detail")
            == "You cannot assign members to teams you are not a member of."
        )
        # also test with teams instead of teamRoles
        self.get_success_response(
            self.organization.slug, **get_data("foo5", use_team_roles=False), status_code=201
        )
        response = self.get_error_response(
            self.organization.slug,
            **get_data("foo6", other_team_invite=True, use_team_roles=False),
            status_code=400,
        )
        assert (
            response.data.get("detail")
            == "You cannot assign members to teams you are not a member of."
        )

        # members can invite member to any team if allow_joinleave = True
        self.organization.flags.allow_joinleave = True
        self.organization.flags.disable_member_invite = False
        self.organization.save()
        self.get_success_response(self.organization.slug, **get_data("foo7"), status_code=201)
        self.get_success_response(self.organization.slug, **get_data("foo8", True), status_code=201)
        # also test with teams instead of teamRoles
        self.get_success_response(
            self.organization.slug, **get_data("foo9", use_team_roles=False), status_code=201
        )
        self.get_success_response(
            self.organization.slug,
            **get_data("foo10", other_team_invite=True, use_team_roles=False),
            status_code=201,
        )

    def test_owner_invites(self) -> None:
        self.invite_all_helper("owner")

    def test_manager_invites(self) -> None:
        self.invite_all_helper("manager")

    def test_admin_invites(self) -> None:
        self.invite_all_helper("admin")
        self.invite_to_other_team_helper("admin")

    def test_member_invites(self) -> None:
        self.invite_all_helper("member")
        self.invite_to_other_team_helper("member")

    def test_respects_feature_flag(self) -> None:
        user = self.create_user("baz@example.com")

        with Feature({"organizations:invite-members": False}):
            data = {"email": user.email, "role": "member", "teams": [self.team.slug]}
            self.get_error_response(self.organization.slug, **data, status_code=403)

    def test_no_team_invites(self) -> None:
        data = {"email": "eric@localhost", "role": "owner", "teams": []}
        response = self.get_success_response(self.organization.slug, **data)
        assert response.data["email"] == "eric@localhost"

    def test_can_invite_member_with_pending_invite_request(self) -> None:
        email = "test@gmail.com"

        invite_request = OrganizationMember.objects.create(
            email=email,
            organization=self.organization,
            invite_status=InviteStatus.REQUESTED_TO_BE_INVITED.value,
        )

        data = {"email": email, "role": "member", "teams": [self.team.slug]}
        with self.settings(SENTRY_ENABLE_INVITES=True), self.tasks():
            self.get_success_response(self.organization.slug, **data)

        assert not OrganizationMember.objects.filter(id=invite_request.id).exists()
        org_member = OrganizationMember.objects.filter(
            organization=self.organization, email=email
        ).get()
        self.assert_org_member_mapping(org_member=org_member)
        assert len(mail.outbox) == 1

    def test_can_invite_member_with_pending_join_request(self) -> None:
        email = "test@gmail.com"
        join_request = self.create_member(
            email=email,
            organization=self.organization,
            invite_status=InviteStatus.REQUESTED_TO_JOIN.value,
        )
        self.assert_org_member_mapping(org_member=join_request)

        data = {"email": email, "role": "member", "teams": [self.team.slug]}
        with self.settings(SENTRY_ENABLE_INVITES=True), self.tasks(), outbox_runner():
            self.get_success_response(self.organization.slug, **data)

        assert not OrganizationMember.objects.filter(id=join_request.id).exists()
        self.assert_org_member_mapping_not_exists(org_member=join_request)
        org_member = OrganizationMember.objects.filter(
            organization=self.organization, email=email
        ).get()
        self.assert_org_member_mapping(org_member=org_member)
        assert len(mail.outbox) == 1

    def test_user_has_external_user_association(self) -> None:
        response = self.get_success_response(
            self.organization.slug, method="get", qs_params={"expand": "externalUsers"}
        )
        assert len(response.data) == 2
        organization_member = next(
            filter(lambda x: x["user"]["id"] == str(self.user2.id), response.data)
        )
        assert organization_member
        assert len(organization_member["externalUsers"]) == 1
        assert organization_member["externalUsers"][0]["id"] == str(self.external_user.id)
        assert (
            organization_member["externalUsers"][0]["userId"] == organization_member["user"]["id"]
        )

    def test_user_has_external_user_associations_across_multiple_orgs(self) -> None:
        organization = self.create_organization(owner=self.user2)
        integration = self.create_integration(
            organization=self.organization, external_id="github:2", name="GitHub", provider="github"
        )
        self.create_external_user(self.user2, organization, integration=integration)

        response = self.get_success_response(
            self.organization.slug, method="get", qs_params={"expand": "externalUsers"}
        )
        assert len(response.data) == 2
        organization_member = next(
            filter(lambda x: x["user"]["id"] == str(self.user2.id), response.data)
        )
        assert organization_member
        assert len(organization_member["externalUsers"]) == 1
        assert organization_member["externalUsers"][0]["id"] == str(self.external_user.id)
        assert (
            organization_member["externalUsers"][0]["userId"] == organization_member["user"]["id"]
        )


class OrganizationMemberListPostTest(OrganizationMemberListTestBase, HybridCloudTestMixin):
    method = "post"

    def test_nonobject_request_body(self) -> None:
        for body in [None, [], ["member"], "member", 1, True]:
            response = self.client.generic(
                "POST",
                reverse(self.endpoint, args=[self.organization.slug]),
                orjson.dumps(body),
                content_type="application/json",
            )
            assert response.status_code == 400, response.data
            assert "non_field_errors" in response.data

    def test_malformed_json(self) -> None:
        response = self.client.generic(
            "POST",
            reverse(self.endpoint, args=[self.organization.slug]),
            b'{"email":',
            content_type="application/json",
        )
        assert response.status_code == 400
        assert "detail" in response.data

    @patch(
        "sentry.core.endpoints.organization_member_index.resolve_active_teams",
        side_effect=RuntimeError("resolver failed"),
    )
    def test_unexpected_resolver_failure_is_server_error(self, resolver: MagicMock) -> None:
        self.get_error_response(
            self.organization.slug,
            email="invitee@example.com",
            orgRole="member",
            teamRoles=[{"teamSlug": self.team.slug, "role": None}],
            status_code=500,
        )
        assert not OrganizationMember.objects.filter(
            organization=self.organization, email="invitee@example.com"
        ).exists()

    @with_feature({"organizations:invite-members": False})
    @patch.object(OrganizationMemberRequestSerializer, "validate_email")
    def test_invitation_policy_precedes_contextual_validation(
        self, validate_email: MagicMock
    ) -> None:
        self.get_error_response(
            self.organization.slug,
            email="invitee@example.com",
            orgRole="member",
            teamRoles=[None],
            status_code=403,
        )
        validate_email.assert_not_called()

    def test_form_invite_uses_legacy_role(self) -> None:
        response = self.client.post(
            reverse(self.endpoint, args=[self.organization.slug]),
            {"email": "invitee@example.com", "role": "manager", "sendInvite": False},
            format="multipart",
        )
        assert response.status_code == 201, response.data
        assert OrganizationMember.objects.get(id=response.data["id"]).role == "manager"

    def test_role_alias_precedence(self) -> None:
        role_inputs = [{"role": "manager"}, {"orgRole": "manager", "role": "member"}]
        for index, role_input in enumerate(role_inputs):
            response = self.get_success_response(
                self.organization.slug,
                email=f"invitee-{index}@example.com",
                sendInvite=False,
                status_code=201,
                **role_input,
            )
            assert OrganizationMember.objects.get(id=response.data["id"]).role == "manager"

    def test_invalid_legacy_teams(self) -> None:
        invalid_teams: list[object] = [[None], [{}], [[]], [True], ["\x00"]]
        for teams in invalid_teams:
            response = self.get_error_response(
                self.organization.slug,
                email="invitee@example.com",
                role="member",
                teams=teams,
                status_code=400,
            )
            assert "teams" in response.data
        assert not OrganizationMember.objects.filter(
            organization=self.organization, email="invitee@example.com"
        ).exists()

    @patch.object(OrganizationMember, "send_invite_email")
    def test_invalid_referrer_does_not_create_invitation(self, send_email: MagicMock) -> None:
        response = self.get_error_response(
            self.organization.slug,
            email="invitee@example.com",
            orgRole="member",
            referrer={},
            status_code=400,
        )
        assert "referrer" in response.data
        assert not OrganizationMember.objects.filter(
            organization=self.organization, email="invitee@example.com"
        ).exists()
        send_email.assert_not_called()

    def test_invalid_team_roles(self) -> None:
        invalid_team_roles: list[object] = [None, [None], [{}], [{"role": "admin"}]]
        for team_roles in invalid_team_roles:
            response = self.get_error_response(
                self.organization.slug,
                email="invitee@example.com",
                orgRole="member",
                teamRoles=team_roles,
                status_code=400,
            )

            assert "teamRoles" in response.data
        assert not OrganizationMember.objects.filter(
            organization=self.organization, email="invitee@example.com"
        ).exists()

    def test_team_roles(self) -> None:
        other_team = self.create_team(organization=self.organization)
        response = self.get_success_response(
            self.organization.slug,
            email="invitee@example.com",
            orgRole="member",
            teamRoles=[
                {"teamSlug": self.team.slug, "role": None, "extra": "ignored"},
                {"teamSlug": other_team.slug, "role": "admin"},
            ],
            sendInvite=False,
            status_code=201,
        )

        assert dict(
            OrganizationMemberTeam.objects.filter(
                organizationmember_id=response.data["id"]
            ).values_list("team_id", "role")
        ) == {self.team.id: None, other_team.id: None}

    def _service_account_context(self) -> str:
        service_account = self.create_service_account(
            organization=self.organization, scope_list=["member:admin", "org:read"]
        )
        return encode_viewer_context(
            ViewerContext(
                actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=service_account.id),
                organization_id=self.organization.id,
            ),
            key="service-account-secret",
        )

    @override_settings(SEER_API_SHARED_SECRET="service-account-secret")
    @with_feature("organizations:service-accounts")
    def test_service_account_cannot_invite(self) -> None:
        response = self.client.post(
            reverse(self.endpoint, args=[self.organization.slug]),
            {"email": "jane@gmail.com", "role": "member"},
            HTTP_X_VIEWER_CONTEXT=self._service_account_context(),
        )

        assert response.status_code == 403, response.content
        assert response.data["detail"]["code"] == "user-required"
        assert not OrganizationMember.objects.filter(email="jane@gmail.com").exists()

    def test_forbid_qq(self) -> None:
        data = {"email": "1234@qq.com", "role": "member", "teams": [self.team.slug]}
        response = self.get_error_response(self.organization.slug, **data, status_code=400)
        assert response.data["email"][0] == "Enter a valid email address."

    @patch.object(OrganizationMember, "send_invite_email")
    def test_simple(self, mock_send_invite_email: MagicMock) -> None:
        data = {"email": "jane@gmail.com", "role": "member", "teams": [self.team.slug]}
        response = self.get_success_response(self.organization.slug, **data)

        om = OrganizationMember.objects.get(id=response.data["id"])
        assert om.user_id is None
        assert om.email == "jane@gmail.com"
        assert om.role == "member"
        assert list(om.teams.all()) == [self.team]
        assert om.inviter_id == self.user.id
        self.assert_org_member_mapping(org_member=om)

        mock_send_invite_email.assert_called_once()

    def test_no_teams(self) -> None:
        data = {"email": "jane@gmail.com", "role": "member"}
        response = self.get_success_response(self.organization.slug, **data)

        om = OrganizationMember.objects.get(id=response.data["id"])
        assert om.user_id is None
        assert om.email == "jane@gmail.com"
        assert om.role == "member"
        assert list(om.teams.all()) == []
        assert om.inviter_id == self.user.id
        self.assert_org_member_mapping(org_member=om)

    @patch.object(OrganizationMember, "send_invite_email")
    def test_no_email(self, mock_send_invite_email: MagicMock) -> None:
        data = {
            "email": "jane@gmail.com",
            "role": "member",
            "teams": [self.team.slug],
            "sendInvite": False,
        }
        response = self.get_success_response(self.organization.slug, **data)
        om = OrganizationMember.objects.get(id=response.data["id"])
        assert om.user_id is None
        assert om.email == "jane@gmail.com"
        assert om.role == "member"
        assert list(om.teams.all()) == [self.team]
        assert om.inviter_id == self.user.id
        self.assert_org_member_mapping(org_member=om)

        assert not mock_send_invite_email.mock_calls

    @patch("sentry.core.endpoints.organization_member_index.member_invited.send_robust")
    @patch.object(OrganizationMember, "send_invite_email")
    def test_referrer_param(
        self, mock_send_invite_email: MagicMock, send_signal: MagicMock
    ) -> None:
        data = {
            "email": "jane@gmail.com",
            "role": "member",
            "teams": [self.team.slug],
            "referrer": "  member-settings  ",
        }
        response = self.get_success_response(
            self.organization.slug, **data, qs_params={"referrer": "test_referrer"}
        )

        om = OrganizationMember.objects.get(id=response.data["id"])
        assert om.user_id is None
        assert om.email == "jane@gmail.com"
        assert om.role == "member"
        assert list(om.teams.all()) == [self.team]
        assert om.inviter_id == self.user.id
        self.assert_org_member_mapping(org_member=om)

        mock_send_invite_email.assert_called_with("test_referrer")
        assert send_signal.call_args.kwargs["referrer"] == "  member-settings  "

    @patch.object(OrganizationMember, "send_invite_email")
    def test_internal_integration_token_can_only_invite_member_role(
        self, mock_send_invite_email: MagicMock
    ) -> None:
        internal_integration = self.create_internal_integration(
            name="Internal App", organization=self.organization, scopes=["member:write"]
        )
        token = self.create_internal_integration_token(
            user=self.user, internal_integration=internal_integration
        )
        err_message = (
            "Integration tokens are restricted to inviting new members with the member role only."
        )

        data = {"email": "jane@gmail.com", "role": "owner", "teams": [self.team.slug]}
        response = self.get_error_response(
            self.organization.slug,
            **data,
            extra_headers={"HTTP_AUTHORIZATION": f"Bearer {token.token}"},
            status_code=400,
        )
        assert response.data[0] == err_message

        data = {"email": "jane@gmail.com", "role": "manager", "teams": [self.team.slug]}
        response = self.get_error_response(
            self.organization.slug,
            **data,
            extra_headers={"HTTP_AUTHORIZATION": f"Bearer {token.token}"},
            status_code=400,
        )
        assert response.data[0] == err_message

        data = {"email": "jane@gmail.com", "role": "member", "teams": [self.team.slug]}
        response = self.get_success_response(
            self.organization.slug,
            **data,
            extra_headers={"HTTP_AUTHORIZATION": f"Bearer {token.token}"},
            status_code=201,
        )

        om = OrganizationMember.objects.get(id=response.data["id"])
        assert om.user_id is None
        assert om.email == "jane@gmail.com"
        assert om.role == "member"
        assert list(om.teams.all()) == [self.team]
        self.assert_org_member_mapping(org_member=om)

        mock_send_invite_email.assert_called_once()

    def _api_key_invite(self, role: str) -> Response:
        with assume_test_silo_mode(SiloMode.CONTROL):
            key = ApiKey.objects.create(
                organization_id=self.organization.id, scope_list=["member:admin"]
            )
        return self.client.post(
            reverse(self.endpoint, args=[self.organization.slug]),
            {"email": "jane@gmail.com", "role": role},
            HTTP_AUTHORIZATION=self.create_basic_auth_header(key.key),
        )

    def test_api_key_does_not_get_a_pending_invites_roles(self) -> None:
        self.create_member(organization=self.organization, email="owner@example.com", role="owner")

        response = self._api_key_invite("owner")

        # Inviting needs a user; an API key never had an org role to invite with.
        assert response.status_code == 401, response.content
        assert not OrganizationMember.objects.filter(email="jane@gmail.com").exists()

    def test_api_key_with_several_pending_invites(self) -> None:
        self.create_member(organization=self.organization, email="a@example.com")
        self.create_member(organization=self.organization, email="b@example.com")

        response = self._api_key_invite("member")

        # Inviting needs a user; an API key never had an org role to invite with.
        assert response.status_code == 401, response.content
        assert not OrganizationMember.objects.filter(email="jane@gmail.com").exists()

    @patch("sentry.ratelimits.for_organization_member_invite")
    def test_rate_limited(self, mock_rate_limit: MagicMock) -> None:
        mock_rate_limit.return_value = True

        data = {"email": "jane@gmail.com", "role": "member"}
        self.get_error_response(self.organization.slug, **data, status_code=429)
        assert not OrganizationMember.objects.filter(email="jane@gmail.com").exists()

    @patch(
        "sentry.roles.organization_roles.get",
        wraps=mock_organization_roles_get_factory(organization_roles.get),
    )
    def test_cannot_add_to_team_when_team_roles_disabled(self, mock_get: MagicMock) -> None:
        owner_user = self.create_user("owner@localhost")
        self.owner = self.create_member(
            user=owner_user, organization=self.organization, role="owner"
        )
        self.login_as(user=owner_user)

        data = {
            "email": "eric@localhost",
            "orgRole": "member",
            "teamRoles": [{"teamSlug": self.team.slug, "role": None}],
        }
        response = self.get_error_response(self.organization.slug, **data, status_code=400)
        assert (
            response.data["email"]
            == "The user with a 'member' role cannot have team-level permissions."
        )


class OrganizationMemberListMembershipScopeTest(OrganizationMemberListTestBase):
    def _use_token(self, scope_list: list[str]) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.client.logout()
            token = self.create_user_auth_token(user=self.user, scope_list=scope_list)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token.token}")

    @with_feature("organizations:granular-permission-scopes")
    @granular_roles_granting("membership:read")
    def test_membership_read_can_list_members(self) -> None:
        self._use_token(["membership:read"])
        response = self.get_success_response(self.organization.slug)
        assert {m["email"] for m in response.data} >= {self.user.email, self.user2.email}

    @with_feature("organizations:granular-permission-scopes")
    @granular_roles_granting("membership:read")
    def test_membership_read_cannot_invite_members(self) -> None:
        self._use_token(["membership:read"])
        self.get_error_response(
            self.organization.slug, method="post", email="new@example.com", status_code=403
        )

    @with_feature("organizations:granular-permission-scopes")
    @granular_roles_granting("membership:invite")
    def test_membership_invite_can_only_invite_to_own_teams(self) -> None:
        self.organization.flags.allow_joinleave = False
        self.organization.flags.disable_member_invite = False
        self.organization.save()
        member_user = self.create_user()
        self.create_member(organization=self.organization, user=member_user, role="member")
        team = self.create_team(organization=self.organization)
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.client.logout()
            token = self.create_user_auth_token(user=member_user, scope_list=["membership:invite"])
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token.token}")

        response = self.get_error_response(
            self.organization.slug,
            method="post",
            email="new@example.com",
            teams=[team.slug],
            status_code=400,
        )
        assert (
            response.data["detail"] == "You cannot assign members to teams you are not a member of."
        )

    @with_feature("organizations:granular-permission-scopes")
    @granular_roles_granting("membership:invite", "membership:write")
    def test_membership_write_can_invite_members(self) -> None:
        # Inviting needs membership:invite, which member:write translates to alongside
        # membership:write. membership:write alone can't invite.
        self._use_token(["membership:write"])
        self.get_error_response(
            self.organization.slug, method="post", email="new@example.com", status_code=403
        )
        self._use_token(["membership:invite", "membership:write"])
        self.get_success_response(
            self.organization.slug,
            method="post",
            email="new@example.com",
            orgRole="member",
            status_code=201,
        )
