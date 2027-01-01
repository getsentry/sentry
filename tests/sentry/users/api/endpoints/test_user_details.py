from collections.abc import Generator
from typing import Any
from unittest.mock import MagicMock, patch

from django.test import override_settings
from django.urls import reverse
from pytest import fixture

import sentry.hybridcloud.rpc.caching as caching_module
from sentry import audit_log
from sentry.conf.types.sentry_config import SentryMode
from sentry.deletions.tasks.hybrid_cloud import schedule_hybrid_cloud_foreign_key_jobs
from sentry.interfaces.stacktrace import StacktraceOrder
from sentry.models.auditlogentry import AuditLogEntry
from sentry.models.deletedorganization import DeletedOrganization
from sentry.models.organization import Organization, OrganizationStatus
from sentry.models.organizationmember import OrganizationMember
from sentry.seer import agent_token
from sentry.silo.base import SiloMode
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.options import override_options
from sentry.testutils.hybrid_cloud import HybridCloudTestMixin
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import assume_test_silo_mode, control_silo_test, create_test_cells
from sentry.users.api.endpoints.user_details import UserOptionsSerializer
from sentry.users.api.parsers.display_preference import (
    DISPLAY_PREFERENCE_OPTION_KEYS,
    DisplayPreferencesData,
)
from sentry.users.models.user import User
from sentry.users.models.user_option import UserOption
from sentry.users.models.userpermission import UserPermission
from sentry.viewer_context import Actor, ActorType, ViewerContext, encode_viewer_context


def test_user_option_types_cover_every_serializer_field() -> None:
    """The option types are declared by hand, so keep them in step with the serializer.

    A field present on the serializer but missing from DISPLAY_PREFERENCE_OPTION_KEYS is accepted by
    the API and then silently never written. Type checking cannot see DRF's fields,
    which are declared at runtime, so assert the three agree here instead.
    """
    serializer_fields = set(UserOptionsSerializer().fields)

    assert serializer_fields == set(DisplayPreferencesData.__annotations__)
    assert serializer_fields == set(DISPLAY_PREFERENCE_OPTION_KEYS)


class UserDetailsTest(APITestCase):
    endpoint = "sentry-api-0-user-details"

    def setUp(self) -> None:
        super().setUp()
        self.user = self.create_user(email="a@example.com", is_managed=False, name="example name")
        self.superuser = self.create_user(is_superuser=True)
        self.staff_user = self.create_user(is_staff=True)
        self.login_as(user=self.user)


@control_silo_test
class UserDetailsGetTest(UserDetailsTest):
    # TODO(dcramer): theres currently no way to look up other users
    def test_look_up_other_user(self) -> None:
        user2 = self.create_user(email="b@example.com")
        self.get_error_response(user2.id, status_code=403)

    def test_lookup_self(self) -> None:
        resp = self.get_success_response("me")

        assert resp.data["id"] == str(self.user.id)
        assert resp.data["options"]["theme"] == "system"
        assert resp.data["options"]["themeVariantDark"] == "default"
        assert resp.data["options"]["defaultIssueEvent"] == "recommended"
        assert resp.data["options"]["defaultHomepage"] == "default"
        assert resp.data["options"]["timezone"] == "UTC"
        assert resp.data["options"]["language"] == "en"
        assert resp.data["options"]["stacktraceOrder"] == int(StacktraceOrder.DEFAULT)
        assert not resp.data["options"]["clock24Hours"]
        assert not resp.data["options"]["prefersIssueDetailsStreamlinedUI"]

    @override_options({"staff.ga-rollout": False})
    def test_superuser_simple(self) -> None:
        self.login_as(user=self.superuser, superuser=True)

        resp = self.get_success_response(self.user.id)

        assert resp.data["id"] == str(self.user.id)
        assert "identities" in resp.data
        assert len(resp.data["identities"]) == 0

    @override_options({"staff.ga-rollout": True})
    def test_staff_simple(self) -> None:
        self.login_as(user=self.staff_user, staff=True)

        resp = self.get_success_response(self.user.id)

        assert resp.data["id"] == str(self.user.id)
        assert "identities" in resp.data
        assert len(resp.data["identities"]) == 0

    @override_options({"staff.ga-rollout": False})
    def test_superuser_includes_roles_and_permissions(self) -> None:
        self.add_user_permission(self.superuser, "users.admin")
        self.login_as(user=self.superuser, superuser=True)

        resp = self.get_success_response(self.superuser.id)

        assert resp.data["id"] == str(self.superuser.id)
        assert "permissions" in resp.data
        assert resp.data["permissions"] == ["users.admin"]

        UserPermission.objects.create(user=self.superuser, permission="broadcasts.admin")

        resp = self.get_success_response(self.superuser.id)
        assert resp.data["permissions"] == ["broadcasts.admin", "users.admin"]

    @override_options({"staff.ga-rollout": True})
    def test_staff_includes_permissions(self) -> None:
        self.add_user_permission(self.staff_user, "users.admin")
        self.login_as(user=self.staff_user, staff=True)

        resp = self.get_success_response(self.staff_user.id)

        assert resp.data["id"] == str(self.staff_user.id)
        assert "permissions" in resp.data
        assert resp.data["permissions"] == ["users.admin"]

        UserPermission.objects.create(user=self.staff_user, permission="broadcasts.admin")

        resp = self.get_success_response(self.staff_user.id)
        assert resp.data["permissions"] == ["broadcasts.admin", "users.admin"]


@control_silo_test
@override_settings(SEER_API_SHARED_SECRET="test-secret")
class UserDetailsGetTokenTest(APITestCase):
    """GET with a bearer token and no session, the way the Sentry CLI calls it."""

    def setUp(self) -> None:
        super().setUp()
        self.user = self.create_user(email="a@example.com")
        self.organization = self.create_organization(owner=self.user)
        # No `login_as`: the bearer token must be the only credential on the request.

    def _get(self, token: str, user_id: int | str = "me", method: str = "get") -> Any:
        url = reverse("sentry-api-0-user-details", args=[user_id])
        return getattr(self.client, method)(url, HTTP_AUTHORIZATION=f"Bearer {token}")

    def test_personal_token_without_scopes_reads_self(self) -> None:
        token = self.create_user_auth_token(user=self.user, scope_list=[])

        response = self._get(token.plaintext_token)

        assert response.status_code == 200, response.content
        assert response.data["id"] == str(self.user.id)
        assert response.data["email"] == "a@example.com"
        assert response.data["options"]["theme"] == "system"
        assert response.data["permissions"] == []

    def test_oauth_application_token_reads_self(self) -> None:
        app = self.create_api_application(owner=self.create_user())
        token = self.create_user_auth_token(user=self.user, scope_list=["openid"], application=app)

        response = self._get(token.plaintext_token)

        assert response.status_code == 200, response.content
        assert response.data["id"] == str(self.user.id)

    def test_token_reads_self_by_id(self) -> None:
        token = self.create_user_auth_token(user=self.user, scope_list=["org:read"])

        response = self._get(token.plaintext_token, self.user.id)

        assert response.status_code == 200, response.content
        assert response.data["id"] == str(self.user.id)

    def test_token_cannot_read_another_user(self) -> None:
        other = self.create_user(email="b@example.com")
        token = self.create_user_auth_token(user=self.user, scope_list=["org:admin"])

        response = self._get(token.plaintext_token, other.id)

        assert response.status_code == 403, response.content

    def test_superuser_token_cannot_read_another_user(self) -> None:
        superuser = self.create_user(is_superuser=True)
        token = self.create_user_auth_token(user=superuser, scope_list=["org:admin"])

        response = self._get(token.plaintext_token, self.user.id)

        assert response.status_code == 403, response.content

    def test_agent_token_is_rejected(self) -> None:
        token, _ = agent_token.encode_agent_token(
            user_id=self.user.id,
            organization_id=self.organization.id,
            scopes=["org:read"],
            session_id="s1",
        )

        with self.feature(agent_token.FEATURE_FLAG):
            response = self._get(token)

        assert response.status_code in {401, 403}, response.content

    def test_internal_integration_token_is_rejected(self) -> None:
        internal_app = self.create_internal_integration(
            name="Internal App", organization=self.organization, scopes=["org:read"]
        )
        token = self.create_internal_integration_token(
            user=self.user, internal_integration=internal_app
        )

        response = self._get(token.plaintext_token)

        assert response.status_code == 403, response.content

    def test_token_cannot_update_or_delete(self) -> None:
        token = self.create_user_auth_token(user=self.user, scope_list=["org:admin"])
        bearer = token.plaintext_token

        assert self._get(bearer, method="put").status_code == 403
        assert self._get(bearer, method="delete").status_code == 403


@control_silo_test
class UserDetailsUpdateTest(UserDetailsTest):
    method = "put"

    def test_simple(self) -> None:
        resp = self.get_success_response(
            "me",
            name="hello world",
            options={
                "theme": "system",
                "defaultIssueEvent": "latest",
                "timezone": "UTC",
                "stacktraceOrder": StacktraceOrder.MOST_RECENT_FIRST,
                "language": "fr",
                "clock24Hours": True,
                "extra": True,
                "prefersIssueDetailsStreamlinedUI": True,
            },
        )

        assert resp.data["id"] == str(self.user.id)

        user = User.objects.get(id=self.user.id)
        assert user.name == "hello world"
        # note: email should not change, removed support for email changing from this endpoint
        assert user.email == "a@example.com"
        assert user.username == "a@example.com"
        assert UserOption.objects.get_value(user=self.user, key="theme") == "system"
        assert UserOption.objects.get_value(user=self.user, key="default_issue_event") == "latest"
        assert UserOption.objects.get_value(user=self.user, key="timezone") == "UTC"
        assert (
            UserOption.objects.get_value(user=self.user, key="stacktrace_order")
            == StacktraceOrder.MOST_RECENT_FIRST
        )
        assert UserOption.objects.get_value(user=self.user, key="language") == "fr"
        assert UserOption.objects.get_value(user=self.user, key="clock_24_hours")
        assert UserOption.objects.get_value(
            user=self.user, key="prefers_issue_details_streamlined_ui"
        )

        assert not UserOption.objects.get_value(user=self.user, key="extra")

    def test_default_homepage_round_trip(self) -> None:
        resp = self.get_success_response("me", options={"defaultHomepage": "inbox"})

        assert resp.data["options"]["defaultHomepage"] == "inbox"
        assert UserOption.objects.get_value(user=self.user, key="default_homepage") == "inbox"

        self.get_success_response("me", options={"theme": "dark"})
        resp = self.get_success_response("me", method="get")
        assert resp.data["options"]["defaultHomepage"] == "inbox"

        resp = self.get_success_response("me", options={"defaultHomepage": "default"})
        assert resp.data["options"]["defaultHomepage"] == "default"
        assert UserOption.objects.get_value(user=self.user, key="default_homepage") == "default"

    def test_rejects_null_default_homepage(self) -> None:
        self.get_error_response("me", options={"defaultHomepage": None}, status_code=400)

        assert UserOption.objects.get_value(user=self.user, key="default_homepage") is None

    def test_theme_variant_dark_round_trip(self) -> None:
        resp = self.get_success_response(
            "me",
            options={"theme": "dark", "themeVariantDark": "ash"},
        )

        assert resp.data["options"]["theme"] == "dark"
        assert resp.data["options"]["themeVariantDark"] == "ash"
        assert UserOption.objects.get_value(user=self.user, key="theme_variant_dark") == "ash"

        self.get_success_response("me", options={"themeVariantDark": "midnight"})

        resp = self.get_success_response("me", method="get")
        assert resp.data["options"]["theme"] == "dark"
        assert resp.data["options"]["themeVariantDark"] == "midnight"

    def test_rejects_invalid_theme_variant_dark(self) -> None:
        self.get_error_response("me", options={"themeVariantDark": "chartreuse"}, status_code=400)

        assert UserOption.objects.get_value(user=self.user, key="theme_variant_dark") is None

    def test_saving_changes_value(self) -> None:
        """
        Even when saving on an option directly, we should still be able to use
        `get_value` to retrieve updated options.
        """
        UserOption.objects.set_value(user=self.user, key="language", value="fr")

        uo = UserOption.objects.get(user=self.user, key="language")
        uo.value = "en"
        uo.save()

        assert UserOption.objects.get_value(user=self.user, key="language") == "en"

    def test_managed_fields(self) -> None:
        assert self.user.name == "example name"
        with self.settings(SENTRY_MANAGED_USER_FIELDS=("name",)):
            self.get_success_response("me", name="new name")

            # name remains unchanged
            user = User.objects.get(id=self.user.id)
            assert user

    def test_change_username_with_different_email(self) -> None:
        user = self.create_user(email="c@example.com", username="diff@example.com")
        self.login_as(user=user, superuser=False)

        response = self.get_success_response("me", username="john")
        user = User.objects.get(id=user.id)

        assert user.email == "c@example.com"
        assert response.data["email"] == "c@example.com"
        assert user.username == "john"

    def test_change_username_with_same_email(self) -> None:
        user = self.create_user(email="c@example.com", username="c@example.com")
        self.login_as(user=user)

        self.get_success_response("me", username="new@example.com")

        user = User.objects.get(id=user.id)

        assert user.email == "c@example.com"
        assert user.username == "new@example.com"

    def test_cannot_edit_email_through_this_endpoint(self) -> None:
        user = self.create_user(email="c@example.com", username="diff@example.com")
        self.login_as(user=user)
        self.create_useremail(user, "new@example.com", is_verified=True)

        self.get_success_response("me", email="new@example.com")

        user = User.objects.get(id=user.id)

        assert user.email == "c@example.com"
        assert user.username == "diff@example.com"

    def test_cannot_take_another_users_email_as_username(self) -> None:
        self.create_user(email="user_a@example.com", username="sso-abc123")
        user_b = self.create_user(email="b_user@example.com", username="user_b@example.com")
        self.login_as(user=user_b)

        resp = self.get_error_response("me", username="user_a@example.com", status_code=400)
        assert resp.data["username"] == ["That username is already in use."]

        user_b = User.objects.get(id=user_b.id)
        assert user_b.username == "user_b@example.com"

    def test_change_username_to_own_secondary_email(self) -> None:
        user = self.create_user(email="c@example.com", username="c@example.com")
        self.create_useremail(user, "secondary@example.com", is_verified=True)
        self.login_as(user=user)

        self.get_success_response("me", username="secondary@example.com")

        user = User.objects.get(id=user.id)
        assert user.username == "secondary@example.com"
        assert user.email == "c@example.com"

    def test_cannot_take_another_users_verified_secondary_email_as_username(self) -> None:
        other = self.create_user(email="other@example.com", username="other@example.com")
        self.create_useremail(other, "shared@example.com", is_verified=True)
        user = self.create_user(email="c@example.com", username="c@example.com")
        self.login_as(user=user)

        resp = self.get_error_response("me", username="shared@example.com", status_code=400)
        assert resp.data["username"] == ["That username is already in use."]

        user = User.objects.get(id=user.id)
        assert user.username == "c@example.com"

    @override_settings(SENTRY_MODE=SentryMode.SAAS)
    def test_user_cannot_elevate_when_superuser_org_not_configured(self) -> None:
        """Verify users cannot elevate when SUPERUSER_ORG_ID is None (not configured)"""
        from sentry.users.api.endpoints.user_details import user_can_elevate

        # SUPERUSER_ORG_ID defaults to None, don't override it
        # Even if user is in an org, they can't elevate without SUPERUSER_ORG_ID configured
        with assume_test_silo_mode(SiloMode.CELL):
            org = self.create_organization(name="Default Org")
            self.create_member(user=self.user, organization=org)

        # user_can_elevate should return False when SUPERUSER_ORG_ID is None
        assert not user_can_elevate(self.user)

    @override_settings(SENTRY_MODE=SentryMode.SAAS)
    def test_superuser_and_staff_revoked_when_target_user_not_in_default_org(self) -> None:
        """When updating superuser for a user not in the default org,
        existing superuser and staff privileges should be revoked."""
        self.user.update(is_superuser=True, is_staff=True)
        UserPermission.objects.create(user=self.superuser, permission="users.admin")
        self.login_as(user=self.superuser, superuser=True)

        resp = self.get_error_response(
            self.user.id,
            isSuperuser="true",
            status_code=403,
        )
        assert (
            resp.data["detail"]
            == "User must be a member to the default organization to enable SuperUser mode. Superuser/staff privileges have been revoked."
        )

        user = User.objects.get(id=self.user.id)
        assert not user.is_superuser
        assert not user.is_staff

    @override_settings(SENTRY_MODE=SentryMode.SAAS)
    def test_superuser_and_staff_revoked_when_updating_staff_and_target_not_in_default_org(
        self,
    ) -> None:
        """When updating staff for a user not in the default org,
        existing superuser and staff should both be revoked."""
        self.user.update(is_superuser=True, is_staff=True)
        UserPermission.objects.create(user=self.superuser, permission="users.admin")
        self.login_as(user=self.superuser, superuser=True)

        resp = self.get_error_response(
            self.user.id,
            isStaff="true",
            status_code=403,
        )
        assert (
            resp.data["detail"]
            == "User must be a member to the default organization to enable SuperUser mode. Superuser/staff privileges have been revoked."
        )

        user = User.objects.get(id=self.user.id)
        assert not user.is_superuser
        assert not user.is_staff

    @override_settings(SENTRY_MODE=SentryMode.SAAS)
    @override_options({"staff.ga-rollout": True})
    def test_staff_actor_revokes_privileges_when_target_not_in_default_org(self) -> None:
        """When a staff user updates superuser for a user not in the default org,
        existing privileges should be revoked."""
        self.user.update(is_superuser=True, is_staff=True)
        UserPermission.objects.create(user=self.staff_user, permission="users.admin")
        self.login_as(user=self.staff_user, staff=True)

        resp = self.get_error_response(
            self.user.id,
            isSuperuser="true",
            status_code=403,
        )
        assert (
            resp.data["detail"]
            == "User must be a member to the default organization to enable SuperUser mode. Superuser/staff privileges have been revoked."
        )

        user = User.objects.get(id=self.user.id)
        assert not user.is_superuser
        assert not user.is_staff

    @override_settings(SENTRY_MODE=SentryMode.SAAS)
    def test_revocation_does_not_persist_other_fields_from_rejected_request(self) -> None:
        """A 403 revocation must only update is_superuser/is_staff. Other fields
        in the request (e.g. isActive) must not be written to the database."""
        self.user.update(is_superuser=True, is_staff=True, is_active=True)
        UserPermission.objects.create(user=self.superuser, permission="users.admin")
        self.login_as(user=self.superuser, superuser=True)

        resp = self.get_error_response(
            self.user.id,
            isSuperuser="true",
            isActive="false",
            status_code=403,
        )
        assert resp.status_code == 403

        user = User.objects.get(id=self.user.id)
        assert not user.is_superuser
        assert not user.is_staff
        # is_active must remain unchanged — the request was rejected
        assert user.is_active


@control_silo_test
class UserDetailsSuperuserUpdateTest(UserDetailsTest):
    method = "put"

    @fixture(autouse=True)
    def _deactivate_staff_mode(self) -> Generator[None]:
        with override_options({"staff.ga-rollout": False}):
            yield

    def test_superuser_can_change_is_active(self) -> None:
        self.user.update(is_active=True)
        self.login_as(user=self.superuser, superuser=True)

        resp = self.get_success_response(
            self.user.id,
            isActive="false",
        )
        assert resp.data["id"] == str(self.user.id)

        user = User.objects.get(id=self.user.id)
        assert not user.is_active

    def test_superuser_with_permission_can_change_is_active(self) -> None:
        self.user.update(is_active=True)
        UserPermission.objects.create(user=self.superuser, permission="users.admin")
        self.login_as(user=self.superuser, superuser=True)

        resp = self.get_success_response(
            self.user.id,
            isActive="false",
        )
        assert resp.data["id"] == str(self.user.id)

        user = User.objects.get(id=self.user.id)
        assert not user.is_active

    @override_settings(SENTRY_SELF_HOSTED=False)
    @override_options({"superuser.read-write.ga-rollout": True})
    def test_superuser_read_cannot_change_is_active(self) -> None:
        self.user.update(is_active=True)
        superuser = self.create_user(email="b@example.com", is_superuser=True)
        self.login_as(user=superuser, superuser=True)

        self.get_error_response(
            self.user.id,
            isActive="false",
            status_code=403,
        )

        self.user.refresh_from_db()
        assert self.user.is_active

    @override_settings(SENTRY_SELF_HOSTED=False)
    @override_options({"superuser.read-write.ga-rollout": True})
    def test_superuser_write_can_change_is_active(self) -> None:
        self.user.update(is_active=True)
        superuser = self.create_user(email="b@example.com", is_superuser=True)
        self.add_user_permission(superuser, "superuser.write")
        self.login_as(user=superuser, superuser=True)

        resp = self.get_success_response(
            self.user.id,
            isActive="false",
        )
        assert resp.data["id"] == str(self.user.id)

        self.user.refresh_from_db()
        assert not self.user.is_active

    def test_superuser_cannot_add_superuser(self) -> None:
        self.user.update(is_superuser=False)
        self.login_as(user=self.superuser, superuser=True)

        resp = self.get_error_response(
            self.user.id,
            isSuperuser="true",
            status_code=403,
        )
        assert resp.data["detail"] == "Missing required permission to add superuser."

        user = User.objects.get(id=self.user.id)
        assert not user.is_superuser

    def test_superuser_cannot_add_staff(self) -> None:
        self.user.update(is_staff=False)
        self.login_as(user=self.superuser, superuser=True)

        resp = self.get_error_response(
            self.user.id,
            isStaff="true",
            status_code=403,
        )
        assert resp.data["detail"] == "Missing required permission to add admin."

        user = User.objects.get(id=self.user.id)
        assert not user.is_staff

    @override_settings(SENTRY_MODE=SentryMode.SAAS)
    def test_superuser_with_permission_can_add_superuser(self) -> None:
        self.user.update(is_superuser=False)
        UserPermission.objects.create(user=self.superuser, permission="users.admin")
        self.login_as(user=self.superuser, superuser=True)

        # Create org and add user as member
        with assume_test_silo_mode(SiloMode.CELL):
            org = self.create_organization(name="Default Org")
            self.create_member(user=self.user, organization=org)

        with self.settings(SUPERUSER_ORG_ID=org.id):
            resp = self.get_success_response(
                self.user.id,
                isSuperuser="true",
            )
            assert resp.data["id"] == str(self.user.id)

            user = User.objects.get(id=self.user.id)
            assert user.is_superuser

    @override_settings(SENTRY_MODE=SentryMode.SAAS)
    def test_superuser_with_permission_cannot_add_superuser_without_org_1_membership(self) -> None:
        self.user.update(is_superuser=False)
        UserPermission.objects.create(user=self.superuser, permission="users.admin")
        self.login_as(user=self.superuser, superuser=True)

        # User is not a member of org 1
        resp = self.get_error_response(
            self.user.id,
            isSuperuser="true",
            status_code=403,
        )
        assert (
            resp.data["detail"]
            == "User must be a member to the default organization to enable SuperUser mode. Superuser/staff privileges have been revoked."
        )

        user = User.objects.get(id=self.user.id)
        assert not user.is_superuser

    def test_superuser_with_permission_can_add_staff(self) -> None:
        with assume_test_silo_mode(SiloMode.CELL):
            org = self.create_organization(name="Default Org")
            self.create_member(user=self.user, organization=org)

        self.user.update(is_staff=False)
        UserPermission.objects.create(user=self.superuser, permission="users.admin")
        self.login_as(user=self.superuser, superuser=True)

        resp = self.get_success_response(
            self.user.id,
            isStaff="true",
        )
        assert resp.data["id"] == str(self.user.id)

        user = User.objects.get(id=self.user.id)
        assert user.is_staff

    @patch("sentry.users.api.endpoints.user_details.audit_logger")
    def test_audit_log_emitted_when_is_active_changed(self, mock_audit_logger: MagicMock) -> None:
        self.user.update(is_active=True)
        self.login_as(user=self.superuser, superuser=True)

        self.get_success_response(
            self.user.id,
            isActive="false",
        )

        mock_audit_logger.info.assert_called_once_with(
            "user.edit",
            extra={
                "user_id": self.user.id,
                "actor_id": self.superuser.id,
                "ip_address": "127.0.0.1",
                "form_data": {"isActive": "false"},
                "changed_fields": {"is_active"},
            },
        )

    @patch("sentry.users.api.endpoints.user_details.audit_logger")
    def test_audit_log_emitted_when_is_staff_changed(self, mock_audit_logger: MagicMock) -> None:
        self.user.update(is_staff=False)
        UserPermission.objects.create(user=self.superuser, permission="users.admin")
        self.login_as(user=self.superuser, superuser=True)

        self.get_success_response(
            self.user.id,
            isStaff="true",
        )

        mock_audit_logger.info.assert_called_once_with(
            "user.edit",
            extra={
                "user_id": self.user.id,
                "actor_id": self.superuser.id,
                "ip_address": "127.0.0.1",
                "form_data": {"isStaff": "true"},
                "changed_fields": {"is_staff"},
            },
        )

    @patch("sentry.users.api.endpoints.user_details.audit_logger")
    def test_audit_log_emitted_when_is_superuser_changed(
        self, mock_audit_logger: MagicMock
    ) -> None:
        self.user.update(is_superuser=False)
        UserPermission.objects.create(user=self.superuser, permission="users.admin")
        self.login_as(user=self.superuser, superuser=True)

        self.get_success_response(
            self.user.id,
            isSuperuser="true",
        )

        mock_audit_logger.info.assert_called_once_with(
            "user.edit",
            extra={
                "user_id": self.user.id,
                "actor_id": self.superuser.id,
                "ip_address": "127.0.0.1",
                "form_data": {"isSuperuser": "true"},
                "changed_fields": {"is_superuser"},
            },
        )

    @patch("sentry.users.api.endpoints.user_details.audit_logger")
    def test_audit_log_not_emitted_when_is_active_unchanged(
        self, mock_audit_logger: MagicMock
    ) -> None:
        self.user.update(is_active=True)
        self.login_as(user=self.superuser, superuser=True)

        self.get_success_response(
            self.user.id,
            isActive="true",  # Same as current value
        )

        mock_audit_logger.info.assert_not_called()

    @patch("sentry.users.api.endpoints.user_details.audit_logger")
    def test_audit_log_not_emitted_for_non_privileged_fields(
        self, mock_audit_logger: MagicMock
    ) -> None:
        self.login_as(user=self.superuser, superuser=True)

        # Only change name, not any privileged fields
        self.get_success_response(
            self.user.id,
            name="New Name",
        )

        # Verify name was updated
        user = User.objects.get(id=self.user.id)
        assert user.name == "New Name"

        # Audit log should NOT be called for non-privileged field changes
        mock_audit_logger.info.assert_not_called()

    @patch("sentry.users.api.endpoints.user_details.audit_logger")
    def test_audit_log_emitted_when_multiple_privileged_fields_changed(
        self, mock_audit_logger: MagicMock
    ) -> None:
        self.user.update(is_active=True, is_staff=False)
        UserPermission.objects.create(user=self.superuser, permission="users.admin")
        self.login_as(user=self.superuser, superuser=True)

        self.get_success_response(
            self.user.id,
            isActive="false",
            isStaff="true",
        )

        mock_audit_logger.info.assert_called_once_with(
            "user.edit",
            extra={
                "user_id": self.user.id,
                "actor_id": self.superuser.id,
                "ip_address": "127.0.0.1",
                "form_data": {"isActive": "false", "isStaff": "true"},
                "changed_fields": {"is_active", "is_staff"},
            },
        )

    def test_superuser_can_update_non_privileged_fields_without_permission(self) -> None:
        """Test that superuser can update non-privileged fields even without users.admin permission"""
        self.login_as(user=self.superuser, superuser=True)

        resp = self.get_success_response(
            self.user.id,
            name="New Name",
            username="newemail@example.com",
        )
        assert resp.data["id"] == str(self.user.id)
        assert resp.data["name"] == "New Name"
        assert resp.data["username"] == "newemail@example.com"

        user = User.objects.get(id=self.user.id)
        assert user.name == "New Name"
        assert user.username == "newemail@example.com"

    @override_settings(SENTRY_MODE=SentryMode.SAAS)
    def test_superuser_with_permission_can_remove_superuser(self) -> None:
        """Test that superuser with permission can remove superuser status"""
        # Add user to org so they pass the user_can_elevate check
        with assume_test_silo_mode(SiloMode.CELL):
            org = self.create_organization(name="Default Org")
            self.create_member(user=self.user, organization=org)

        self.user.update(is_superuser=True)
        UserPermission.objects.create(user=self.superuser, permission="users.admin")
        self.login_as(user=self.superuser, superuser=True)

        with self.settings(SUPERUSER_ORG_ID=org.id):
            resp = self.get_success_response(
                self.user.id,
                isSuperuser="false",
            )
            assert resp.data["id"] == str(self.user.id)

            user = User.objects.get(id=self.user.id)
            assert not user.is_superuser

    @override_settings(SENTRY_MODE=SentryMode.SAAS)
    def test_superuser_with_permission_can_remove_staff(self) -> None:
        """Test that superuser with permission can remove staff status"""
        # Add user to org so they pass the user_can_elevate check
        with assume_test_silo_mode(SiloMode.CELL):
            org = self.create_organization(name="Default Org")
            self.create_member(user=self.user, organization=org)

        self.user.update(is_staff=True)
        UserPermission.objects.create(user=self.superuser, permission="users.admin")
        self.login_as(user=self.superuser, superuser=True)

        with self.settings(SUPERUSER_ORG_ID=org.id):
            resp = self.get_success_response(
                self.user.id,
                isStaff="false",
            )
            assert resp.data["id"] == str(self.user.id)

            user = User.objects.get(id=self.user.id)
            assert not user.is_staff


@control_silo_test
class UserDetailsSuspensionTest(UserDetailsTest):
    method = "put"

    def test_superuser_can_suspend_user(self) -> None:
        self.login_as(user=self.superuser, superuser=True)
        resp = self.get_success_response(self.user.id, isSuspended="true")
        assert resp.data["isSuspended"] is True
        user = User.objects.get(id=self.user.id)
        assert user.is_suspended is True

    def test_superuser_can_unsuspend_user(self) -> None:
        self.user.update(is_suspended=True)
        self.login_as(user=self.superuser, superuser=True)
        resp = self.get_success_response(self.user.id, isSuspended="false")
        assert resp.data["isSuspended"] is False
        user = User.objects.get(id=self.user.id)
        assert user.is_suspended is False

    def test_suspend_invalidates_sessions(self) -> None:
        old_nonce = self.user.session_nonce
        self.login_as(user=self.superuser, superuser=True)
        self.get_success_response(self.user.id, isSuspended="true")
        user = User.objects.get(id=self.user.id)
        assert user.session_nonce != old_nonce

    def test_unsuspend_does_not_invalidate_sessions(self) -> None:
        self.user.update(is_suspended=True)
        old_nonce = self.user.session_nonce
        self.login_as(user=self.superuser, superuser=True)
        self.get_success_response(self.user.id, isSuspended="false")
        user = User.objects.get(id=self.user.id)
        assert user.session_nonce == old_nonce

    def test_suspend_already_suspended_does_not_invalidate_sessions(self) -> None:
        self.user.update(is_suspended=True)
        old_nonce = self.user.session_nonce
        self.login_as(user=self.superuser, superuser=True)
        self.get_success_response(self.user.id, isSuspended="true")
        user = User.objects.get(id=self.user.id)
        assert user.session_nonce == old_nonce

    def test_regular_user_cannot_suspend(self) -> None:
        user2 = self.create_user(email="target@example.com")
        self.login_as(user=self.user)
        self.get_error_response(user2.id, isSuspended="true", status_code=403)

    def test_superuser_cannot_suspend_self(self) -> None:
        self.login_as(user=self.superuser, superuser=True)
        resp = self.get_error_response(self.superuser.id, isSuspended="true", status_code=400)
        assert "suspend your own account" in str(resp.data).lower()

    def test_superuser_cannot_suspend_sentry_app_user(self) -> None:
        sentry_app = self.create_sentry_app(name="test-app", organization=self.organization)
        self.login_as(user=self.superuser, superuser=True)
        assert sentry_app.proxy_user is not None
        resp = self.get_error_response(
            sentry_app.proxy_user.id, isSuspended="true", status_code=400
        )
        assert "sentry app" in str(resp.data).lower()

    def test_get_includes_is_suspended(self) -> None:
        self.login_as(user=self.superuser, superuser=True)
        resp = self.get_success_response(self.user.id, method="get")
        assert "isSuspended" in resp.data
        assert resp.data["isSuspended"] is False


@control_silo_test
class UserDetailsStaffUpdateTest(UserDetailsTest):
    method = "put"

    @fixture(autouse=True)
    def _activate_staff_mode(self) -> Generator[None]:
        with override_options({"staff.ga-rollout": True}):
            yield

    def test_staff_can_change_is_active(self) -> None:
        self.user.update(is_active=True)
        self.login_as(user=self.staff_user, staff=True)

        resp = self.get_success_response(
            self.user.id,
            isActive="false",
        )
        assert resp.data["id"] == str(self.user.id)

        user = User.objects.get(id=self.user.id)
        assert not user.is_active

    def test_staff_with_permission_can_change_is_active(self) -> None:
        self.user.update(is_active=True)
        UserPermission.objects.create(user=self.staff_user, permission="users.admin")
        self.login_as(user=self.staff_user, staff=True)

        resp = self.get_success_response(
            self.user.id,
            isActive="false",
        )
        assert resp.data["id"] == str(self.user.id)

        user = User.objects.get(id=self.user.id)
        assert not user.is_active

    def test_staff_cannot_add_superuser(self) -> None:
        self.user.update(is_superuser=False)
        self.login_as(user=self.staff_user, staff=True)

        resp = self.get_error_response(
            self.user.id,
            isSuperuser="true",
            status_code=403,
        )
        assert resp.data["detail"] == "Missing required permission to add superuser."

        user = User.objects.get(id=self.user.id)
        assert not user.is_superuser

    def test_staff_cannot_add_staff(self) -> None:
        self.user.update(is_staff=False)

        self.login_as(user=self.staff_user, staff=True)

        resp = self.get_error_response(
            self.user.id,
            isStaff="true",
            status_code=403,
        )
        assert resp.data["detail"] == "Missing required permission to add admin."

        user = User.objects.get(id=self.user.id)
        assert not user.is_staff

    def test_superuser_cannot_add_superuser_or_staff_with_feature_flag(self) -> None:
        self.user.update(is_staff=False)

        self.login_as(user=self.superuser, superuser=True)

        resp = self.get_error_response(
            self.user.id,
            isStaff="true",
            status_code=403,
        )
        assert resp.data["detail"] == "Missing required permission to add admin."

        resp = self.get_error_response(
            self.user.id,
            isSuperuser="true",
            status_code=403,
        )
        assert resp.data["detail"] == "Missing required permission to add superuser."

        user = User.objects.get(id=self.user.id)
        assert not user.is_staff
        assert not user.is_superuser

    @override_settings(SENTRY_MODE=SentryMode.SAAS)
    def test_staff_with_permission_can_add_superuser(self) -> None:
        self.user.update(is_superuser=False)

        UserPermission.objects.create(user=self.staff_user, permission="users.admin")
        self.login_as(user=self.staff_user, staff=True)

        # Create org and add user as member
        with assume_test_silo_mode(SiloMode.CELL):
            org = self.create_organization(name="Default Org")
            self.create_member(user=self.user, organization=org)

        with self.settings(SUPERUSER_ORG_ID=org.id):
            resp = self.get_success_response(
                self.user.id,
                isSuperuser="true",
            )
            assert resp.data["id"] == str(self.user.id)

            user = User.objects.get(id=self.user.id)
            assert user.is_superuser

    @override_settings(SENTRY_MODE=SentryMode.SAAS)
    def test_staff_with_permission_cannot_add_superuser_without_default_organization_membership(
        self,
    ) -> None:
        self.user.update(is_superuser=False)

        UserPermission.objects.create(user=self.staff_user, permission="users.admin")
        self.login_as(user=self.staff_user, staff=True)

        # User is not a member of org 1
        resp = self.get_error_response(
            self.user.id,
            isSuperuser="true",
            status_code=403,
        )
        assert (
            resp.data["detail"]
            == "User must be a member to the default organization to enable SuperUser mode. Superuser/staff privileges have been revoked."
        )

        user = User.objects.get(id=self.user.id)
        assert not user.is_superuser

    def test_staff_with_permission_can_add_staff(self) -> None:
        UserPermission.objects.create(user=self.staff_user, permission="users.admin")
        self.login_as(user=self.staff_user, staff=True)

        resp = self.get_success_response(
            self.user.id,
            isStaff="true",
        )
        assert resp.data["id"] == str(self.user.id)

        user = User.objects.get(id=self.user.id)
        assert user.is_staff

    @patch("sentry.users.api.endpoints.user_details.audit_logger")
    def test_audit_log_emitted_when_staff_changes_is_active(
        self, mock_audit_logger: MagicMock
    ) -> None:
        self.user.update(is_active=True)
        self.login_as(user=self.staff_user, staff=True)

        self.get_success_response(
            self.user.id,
            isActive="false",
        )

        mock_audit_logger.info.assert_called_once_with(
            "user.edit",
            extra={
                "user_id": self.user.id,
                "actor_id": self.staff_user.id,
                "ip_address": "127.0.0.1",
                "form_data": {"isActive": "false"},
                "changed_fields": {"is_active"},
            },
        )

    @patch("sentry.users.api.endpoints.user_details.audit_logger")
    def test_audit_log_emitted_when_staff_changes_is_staff(
        self, mock_audit_logger: MagicMock
    ) -> None:
        self.user.update(is_staff=False)
        UserPermission.objects.create(user=self.staff_user, permission="users.admin")
        self.login_as(user=self.staff_user, staff=True)

        self.get_success_response(
            self.user.id,
            isStaff="true",
        )

        mock_audit_logger.info.assert_called_once_with(
            "user.edit",
            extra={
                "user_id": self.user.id,
                "actor_id": self.staff_user.id,
                "ip_address": "127.0.0.1",
                "form_data": {"isStaff": "true"},
                "changed_fields": {"is_staff"},
            },
        )

    @patch("sentry.users.api.endpoints.user_details.audit_logger")
    def test_audit_log_emitted_when_staff_changes_is_superuser(
        self, mock_audit_logger: MagicMock
    ) -> None:
        self.user.update(is_superuser=False)
        UserPermission.objects.create(user=self.staff_user, permission="users.admin")
        self.login_as(user=self.staff_user, staff=True)

        self.get_success_response(
            self.user.id,
            isSuperuser="true",
        )

        mock_audit_logger.info.assert_called_once_with(
            "user.edit",
            extra={
                "user_id": self.user.id,
                "actor_id": self.staff_user.id,
                "ip_address": "127.0.0.1",
                "form_data": {"isSuperuser": "true"},
                "changed_fields": {"is_superuser"},
            },
        )


@control_silo_test
class UserDetailsDeleteTest(UserDetailsTest, HybridCloudTestMixin):
    method = "delete"

    @override_options({"staff.ga-rollout": True})
    def test_close_account(self) -> None:
        org_single_owner = self.create_organization(name="A", owner=self.user)
        user2 = self.create_user(email="user2@example.com")
        org_with_other_owner = self.create_organization(name="B", owner=self.user)
        org_as_other_owner = self.create_organization(name="C", owner=user2)
        not_owned_org = self.create_organization(name="D", owner=user2)

        self.create_member(user=user2, organization=org_with_other_owner, role="owner")
        self.create_member(user=self.user, organization=org_as_other_owner, role="owner")

        # test validations
        self.get_error_response(self.user.id, status_code=400)
        self.get_error_response(self.user.id, organizations=None, status_code=400)

        with assume_test_silo_mode(SiloMode.CELL):
            assert DeletedOrganization.objects.count() == 0

        # test actual delete
        self.get_success_response(
            self.user.id,
            organizations=[
                org_with_other_owner.slug,
                org_as_other_owner.slug,
                not_owned_org.slug,
            ],
            status_code=204,
        )

        with assume_test_silo_mode(SiloMode.CELL):
            # deletes org_single_owner even though it wasn't specified in array
            # because it has a single owner
            assert (
                Organization.objects.get(id=org_single_owner.id).status
                == OrganizationStatus.PENDING_DELETION
            )
            # should delete org_with_other_owner, and org_as_other_owner
            assert (
                Organization.objects.get(id=org_with_other_owner.id).status
                == OrganizationStatus.PENDING_DELETION
            )
            assert (
                Organization.objects.get(id=org_as_other_owner.id).status
                == OrganizationStatus.PENDING_DELETION
            )
            # should NOT delete `not_owned_org`
            assert Organization.objects.get(id=not_owned_org.id).status == OrganizationStatus.ACTIVE
            assert DeletedOrganization.objects.count() == 3

        user = User.objects.get(id=self.user.id)
        assert not user.is_active

    @override_options({"staff.ga-rollout": True})
    def test_close_account_no_orgs(self) -> None:
        org_single_owner = self.create_organization(name="A", owner=self.user)
        user2 = self.create_user(email="user2@example.com")
        org_with_other_owner = self.create_organization(name="B", owner=self.user)
        org_as_other_owner = self.create_organization(name="C", owner=user2)
        not_owned_org = self.create_organization(name="D", owner=user2)

        self.create_member(user=user2, organization=org_with_other_owner, role="owner")
        self.create_member(user=self.user, organization=org_as_other_owner, role="owner")

        with assume_test_silo_mode(SiloMode.CELL):
            member_records = list(
                OrganizationMember.objects.filter(
                    organization__in=[org_with_other_owner.id, org_as_other_owner.id],
                    user_id=self.user.id,
                )
            )
            assert DeletedOrganization.objects.count() == 0

        for member in member_records:
            self.assert_org_member_mapping(org_member=member)

        with self.tasks(), outbox_runner():
            self.get_success_response(self.user.id, organizations=[], status_code=204)

        # Assume monolith silo mode to ensure all tasks are run correctly
        with self.tasks(), assume_test_silo_mode(SiloMode.MONOLITH):
            schedule_hybrid_cloud_foreign_key_jobs()

        for member in member_records:
            self.assert_org_member_mapping_not_exists(org_member=member)

        with assume_test_silo_mode(SiloMode.CELL):
            # deletes org_single_owner even though it wasn't specified in array
            # because it has a single owner
            assert (
                Organization.objects.get(id=org_single_owner.id).status
                == OrganizationStatus.PENDING_DELETION
            )
            # should NOT delete `not_owned_org`
            assert Organization.objects.get(id=not_owned_org.id).status == OrganizationStatus.ACTIVE
            assert DeletedOrganization.objects.count() == 1

        member_remove_entries = AuditLogEntry.objects.filter(
            event=audit_log.get_event_id("MEMBER_REMOVE"),
            target_user_id=self.user.id,
        )
        removed_org_ids = {e.organization_id for e in member_remove_entries}
        assert org_with_other_owner.id in removed_org_ids
        assert org_as_other_owner.id in removed_org_ids

        user = User.objects.get(id=self.user.id)
        assert not user.is_active

    @override_options({"staff.ga-rollout": True})
    def test_cannot_hard_delete_self(self) -> None:
        # Cannot hard delete your own account
        self.get_error_response(self.user.id, hardDelete=True, organizations=[], status_code=403)

    @override_options({"staff.ga-rollout": False})
    def test_superuser_hard_delete_account_without_permission(self) -> None:
        self.login_as(user=self.superuser, superuser=True)
        user2 = self.create_user(email="user2@example.com")

        # failed authorization, user does not have users.admin permission to hard delete another user
        response = self.get_error_response(
            user2.id, hardDelete=True, organizations=[], status_code=403
        )

        assert response.data["detail"] == "Missing required permission to hard delete account."
        assert User.objects.filter(id=user2.id).exists()

    @override_options({"staff.ga-rollout": True})
    def test_staff_hard_delete_account_without_permission(self) -> None:
        self.login_as(user=self.staff_user, staff=True)
        user2 = self.create_user(email="user2@example.com")

        # failed authorization, user does not have users.admin permission to hard delete another user
        response = self.get_error_response(
            user2.id, hardDelete=True, organizations=[], status_code=403
        )

        assert response.data["detail"] == "Missing required permission to hard delete account."
        assert User.objects.filter(id=user2.id).exists()

    @override_options({"staff.ga-rollout": False})
    def test_superuser_hard_delete_account_with_permission(self) -> None:
        self.login_as(user=self.superuser, superuser=True)
        user2 = self.create_user(email="user2@example.com")

        # Add users.admin permission to superuser
        UserPermission.objects.create(user=self.superuser, permission="users.admin")

        self.get_success_response(user2.id, hardDelete=True, organizations=[], status_code=204)
        assert not User.objects.filter(id=user2.id).exists()

    @override_options({"staff.ga-rollout": True})
    def test_staff_hard_delete_account_with_permission(self) -> None:
        self.login_as(user=self.staff_user, staff=True)
        user2 = self.create_user(email="user2@example.com")

        # Add users.admin permission to staff
        UserPermission.objects.create(user=self.staff_user, permission="users.admin")

        self.get_success_response(user2.id, hardDelete=True, organizations=[], status_code=204)
        assert not User.objects.filter(id=user2.id).exists()

    @override_options({"staff.ga-rollout": True})
    def test_staff_cannot_hard_delete_with_active_option(self) -> None:
        self.login_as(user=self.staff_user, staff=True)
        user2 = self.create_user(email="user2@example.com")

        # Add users.admin permission to superuser
        UserPermission.objects.create(user=self.superuser, permission="users.admin")

        # Superusers will eventually be prevented from hard deleting accounts
        # once the feature flag is removed
        response = self.get_error_response(
            user2.id, hardDelete=True, organizations=[], status_code=403
        )

        assert response.data["detail"] == "Missing required permission to hard delete account."
        assert User.objects.filter(id=user2.id).exists()

    @override_options({"staff.ga-rollout": True})
    def test_deactivation_deletes_auth_identities(self) -> None:
        from sentry.models.authidentity import AuthIdentity
        from sentry.models.authprovider import AuthProvider

        auth_provider = AuthProvider.objects.create(
            organization_id=self.organization.id, provider="dummy"
        )
        auth_identity = AuthIdentity.objects.create(
            user=self.user,
            auth_provider=auth_provider,
            ident="test-ident",
        )
        # The owner has a valid SSO link, so closing the account requires a session that
        # has completed the org's SSO, matching the organization delete endpoint.
        with assume_test_silo_mode(SiloMode.CELL):
            member = OrganizationMember.objects.get(
                user_id=self.user.id, organization=self.organization
            )
            member.flags["sso:linked"] = True
            member.save()
        self.login_as(self.user, organization_id=self.organization.id)

        self.get_success_response(self.user.id, organizations=[], status_code=204)

        user = User.objects.get(id=self.user.id)
        assert not user.is_active
        assert not AuthIdentity.objects.filter(id=auth_identity.id).exists()

    @override_options({"staff.ga-rollout": True})
    def test_close_account_requires_sso_for_sso_required_org(self) -> None:
        from sentry.models.authidentity import AuthIdentity
        from sentry.models.authprovider import AuthProvider

        org = self.create_organization(name="sso-required", owner=self.user)
        auth_provider = AuthProvider.objects.create(organization_id=org.id, provider="dummy")
        assert not auth_provider.flags.allow_unlinked

        # A second owner who has completed SSO linking, so the acting owner is not the
        # sole owner and is still subject to the organization's SSO requirement.
        other_owner = self.create_user(email="other-owner@example.com")
        self.create_member(user=other_owner, organization=org, role="owner")
        AuthIdentity.objects.create(
            user=other_owner, auth_provider=auth_provider, ident="other-owner-ident"
        )
        with assume_test_silo_mode(SiloMode.CELL):
            other_member = OrganizationMember.objects.get(user_id=other_owner.id, organization=org)
            other_member.flags["sso:linked"] = True
            other_member.save()

        # Acting owner is signed in with a session that has not completed the org's SSO.
        self.login_as(self.user)

        self.get_error_response(self.user.id, organizations=[org.slug], status_code=401)

        with assume_test_silo_mode(SiloMode.CELL):
            assert Organization.objects.get(id=org.id).status == OrganizationStatus.ACTIVE
        assert User.objects.get(id=self.user.id).is_active

    @override_options({"staff.ga-rollout": True})
    def test_close_account_requires_sso_for_linked_sole_owner(self) -> None:
        from sentry.models.authidentity import AuthIdentity
        from sentry.models.authprovider import AuthProvider

        # A sole owner who has a valid SSO link must complete SSO before the org can be
        # deleted, exactly as the organization delete endpoint requires. They are not
        # locked out: completing SSO this session lets the deletion proceed.
        org = self.create_organization(name="sso-linked-sole-owner", owner=self.user)
        auth_provider = AuthProvider.objects.create(organization_id=org.id, provider="dummy")
        AuthIdentity.objects.create(
            user=self.user, auth_provider=auth_provider, ident="sole-owner-ident"
        )
        with assume_test_silo_mode(SiloMode.CELL):
            member = OrganizationMember.objects.get(user_id=self.user.id, organization=org)
            member.flags["sso:linked"] = True
            member.save()

        self.login_as(self.user)

        self.get_error_response(self.user.id, organizations=[org.slug], status_code=401)

        with assume_test_silo_mode(SiloMode.CELL):
            assert Organization.objects.get(id=org.id).status == OrganizationStatus.ACTIVE
        assert User.objects.get(id=self.user.id).is_active

    @override_options({"staff.ga-rollout": True})
    def test_close_account_allows_unlinked_sole_owner_of_sso_org(self) -> None:
        from sentry.models.authprovider import AuthProvider

        # A sole owner who is not SSO-linked may override SSO
        # (can_override_sso_as_owner), so they must still be able to close their account;
        # otherwise they could never leave the org.
        org = self.create_organization(name="sso-sole-owner", owner=self.user)
        AuthProvider.objects.create(organization_id=org.id, provider="dummy")

        self.login_as(self.user)

        self.get_success_response(self.user.id, organizations=[org.slug], status_code=204)

        with assume_test_silo_mode(SiloMode.CELL):
            assert Organization.objects.get(id=org.id).status == OrganizationStatus.PENDING_DELETION

    @override_options({"staff.ga-rollout": True})
    def test_close_account_allows_when_no_other_owner_has_sso(self) -> None:
        from sentry.models.authprovider import AuthProvider

        # A multi-owner SSO-required org where no other owner has linked SSO: this owner
        # may override SSO (can_override_sso_as_owner) and can still close their account.
        org = self.create_organization(name="sso-no-other-linked", owner=self.user)
        AuthProvider.objects.create(organization_id=org.id, provider="dummy")
        other_owner = self.create_user(email="other-owner@example.com")
        self.create_member(user=other_owner, organization=org, role="owner")

        self.login_as(self.user)

        self.get_success_response(self.user.id, organizations=[org.slug], status_code=204)

        with assume_test_silo_mode(SiloMode.CELL):
            assert Organization.objects.get(id=org.id).status == OrganizationStatus.PENDING_DELETION

    @override_options({"staff.ga-rollout": True})
    def test_close_account_refuses_when_org_access_cannot_be_resolved(self) -> None:
        # Fail closed: if an organization's access context cannot be resolved, the
        # account-close path must refuse rather than delete it without an SSO check.
        org = self.create_organization(name="unresolvable", owner=self.user)
        other_owner = self.create_user(email="other-owner@example.com")
        self.create_member(user=other_owner, organization=org, role="owner")

        self.login_as(self.user)

        with patch(
            "sentry.users.api.endpoints.user_details.access.get_organization_access_context",
            return_value=None,
        ):
            self.get_error_response(self.user.id, organizations=[org.slug], status_code=403)

        with assume_test_silo_mode(SiloMode.CELL):
            assert Organization.objects.get(id=org.id).status == OrganizationStatus.ACTIVE

    @override_options({"staff.ga-rollout": True})
    def test_close_account_allows_sso_org_when_sso_completed(self) -> None:
        from sentry.models.authidentity import AuthIdentity
        from sentry.models.authprovider import AuthProvider

        org = self.create_organization(name="sso-completed", owner=self.user)
        auth_provider = AuthProvider.objects.create(organization_id=org.id, provider="dummy")

        other_owner = self.create_user(email="other-owner@example.com")
        self.create_member(user=other_owner, organization=org, role="owner")
        AuthIdentity.objects.create(
            user=other_owner, auth_provider=auth_provider, ident="other-owner-ident"
        )
        AuthIdentity.objects.create(
            user=self.user, auth_provider=auth_provider, ident="acting-owner-ident"
        )
        with assume_test_silo_mode(SiloMode.CELL):
            for owner in (other_owner, self.user):
                member = OrganizationMember.objects.get(user_id=owner.id, organization=org)
                member.flags["sso:linked"] = True
                member.save()

        # Acting owner is linked and has completed the org's SSO in this session.
        self.login_as(self.user, organization_id=org.id)

        self.get_success_response(self.user.id, organizations=[org.slug], status_code=204)

        with assume_test_silo_mode(SiloMode.CELL):
            assert Organization.objects.get(id=org.id).status == OrganizationStatus.PENDING_DELETION


@control_silo_test(cells=create_test_cells("na", "eu"))
class UserDetailsDeactivationCellsTest(UserDetailsTest):
    method = "delete"

    @override_options({"staff.ga-rollout": True})
    def test_deactivation_reaches_every_cell(self) -> None:
        org = self.create_organization(cell="na")
        member = self.create_member(user=self.user, organization=org)
        self.login_as(user=self.staff_user, staff=True)
        # drain outboxes queued by setup, or their cells count as cleared by the deactivation
        with outbox_runner():
            pass

        with patch.object(caching_module, "cell_caching_service") as mock_caching_service:
            with outbox_runner():
                self.get_success_response(self.user.id, organizations=[], status_code=204)

        cache_key = f"user_service.get_user:{self.user.id}"
        calls = mock_caching_service.clear_key.call_args_list
        cleared_cells = {
            call.kwargs["cell_name"] for call in calls if call.kwargs["key"] == cache_key
        }
        assert cleared_cells == {"na", "eu"}
        with assume_test_silo_mode(SiloMode.CELL):
            member.refresh_from_db()
        assert not member.user_is_active


@control_silo_test
@override_settings(SEER_API_SHARED_SECRET="secret")
class UserDetailsViewerContextTest(APITestCase):
    endpoint = "sentry-api-0-user-details"

    def test_service_can_read_but_not_change_the_account(self) -> None:
        # Without a password, deleting the account needs no confirmation.
        self.user.set_unusable_password()
        self.user.save()
        viewer_context = encode_viewer_context(
            ViewerContext(
                actor=Actor(type=ActorType.USER, actor_id=self.user.id),
                organization_id=self.organization.id,
            ),
            key="secret",
        )
        url = reverse(self.endpoint, args=["me"])

        response = self.client.get(url, HTTP_X_VIEWER_CONTEXT=viewer_context)
        assert response.status_code == 200

        response = self.client.delete(
            url, {"organizations": []}, format="json", HTTP_X_VIEWER_CONTEXT=viewer_context
        )
        assert response.status_code == 403
        self.user.refresh_from_db()
        assert self.user.is_active
