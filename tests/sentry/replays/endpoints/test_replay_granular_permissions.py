from rest_framework.response import Response

from sentry.models.apikey import ApiKey
from sentry.models.apitoken import ApiToken
from sentry.models.options.organization_option import OrganizationOption
from sentry.models.organizationmemberteam import OrganizationMemberTeam
from sentry.models.orgauthtoken import OrgAuthToken
from sentry.models.team import TeamStatus
from sentry.organizations.services.organization import organization_service
from sentry.replays.models import OrganizationMemberReplayAccess, TeamReplayAccess
from sentry.silo.base import SiloMode
from sentry.testutils.cases import APITestCase
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import assume_test_silo_mode, cell_silo_test
from sentry.utils.security.orgauthtoken_token import generate_token, hash_token


@cell_silo_test
class TestReplayGranularPermissions(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.organization = self.create_organization()
        self.project = self.create_project(organization=self.organization)
        self.user_with_access = self.create_user()
        self.user_without_access = self.create_user()

        self.member_with_access = self.create_member(
            organization=self.organization, user=self.user_with_access
        )
        self.member_without_access = self.create_member(
            organization=self.organization, user=self.user_without_access
        )

    def _enable_granular_permissions(self) -> None:
        """Enable the organization option for granular replay permissions"""
        OrganizationOption.objects.set_value(
            organization=self.organization,
            key="sentry:granular-replay-permissions",
            value=True,
        )

    def test_organization_replay_index_with_permission(self) -> None:
        """User with replay permission can access org replay index"""
        with self.feature("organizations:session-replay"):
            self._enable_granular_permissions()
            OrganizationMemberReplayAccess.objects.create(
                organizationmember=self.member_with_access
            )
            self.login_as(self.user_with_access)
            url = f"/api/0/organizations/{self.organization.slug}/replays/"
            response = self.client.get(url)
            assert response.status_code == 200

    def test_organization_replay_index_without_permission(self) -> None:
        """User without replay permission cannot access org replay index"""
        with self.feature("organizations:session-replay"):
            self._enable_granular_permissions()
            OrganizationMemberReplayAccess.objects.create(
                organizationmember=self.member_with_access
            )
            self.login_as(self.user_without_access)
            url = f"/api/0/organizations/{self.organization.slug}/replays/"
            response = self.client.get(url)
            assert response.status_code == 403

    def test_organization_replay_details_with_permission(self) -> None:
        """User with replay permission can access org replay details (gets 404 for non-existent replay, not 403)"""
        with self.feature("organizations:session-replay"):
            self._enable_granular_permissions()
            OrganizationMemberReplayAccess.objects.create(
                organizationmember=self.member_with_access
            )
            self.login_as(self.user_with_access)
            url = f"/api/0/organizations/{self.organization.slug}/replays/123e4567-e89b-12d3-a456-426614174000/"
            response = self.client.get(url)
            # Should get 404 for non-existent replay, NOT 403 Forbidden (which would indicate permission denial)
            assert response.status_code == 404

    def test_organization_replay_details_without_permission(self) -> None:
        """User without replay permission cannot access org replay details"""
        with self.feature("organizations:session-replay"):
            self._enable_granular_permissions()
            OrganizationMemberReplayAccess.objects.create(
                organizationmember=self.member_with_access
            )
            self.login_as(self.user_without_access)
            url = f"/api/0/organizations/{self.organization.slug}/replays/123e4567-e89b-12d3-a456-426614174000/"
            response = self.client.get(url)
            assert response.status_code == 403

    def test_organization_replay_count_without_permission(self) -> None:
        """User without replay permission cannot access org replay count"""
        with self.feature("organizations:session-replay"):
            self._enable_granular_permissions()
            OrganizationMemberReplayAccess.objects.create(
                organizationmember=self.member_with_access
            )
            self.login_as(self.user_without_access)
            url = f"/api/0/organizations/{self.organization.slug}/replay-count/"
            response = self.client.get(url, {"query": "issue.id:1"})
            assert response.status_code == 403

    def test_project_replay_details_without_permission(self) -> None:
        """User without replay permission cannot access project replay details"""
        with self.feature("organizations:session-replay"):
            self._enable_granular_permissions()
            OrganizationMemberReplayAccess.objects.create(
                organizationmember=self.member_with_access
            )
            self.login_as(self.user_without_access)
            url = f"/api/0/projects/{self.organization.slug}/{self.project.slug}/replays/123e4567-e89b-12d3-a456-426614174000/"
            response = self.client.get(url)
            assert response.status_code == 403

    def test_empty_allowlist_denies_all_users(self) -> None:
        """When allowlist is empty and org option is enabled, no org members have access"""
        with self.feature("organizations:session-replay"):
            self._enable_granular_permissions()
            self.login_as(self.user_without_access)
            url = f"/api/0/organizations/{self.organization.slug}/replays/"
            response = self.client.get(url)
            assert response.status_code == 403

    def test_org_option_disabled_allows_all_users(self) -> None:
        """When org option is disabled, all org members have access even with allowlist"""
        with self.feature("organizations:session-replay"):
            OrganizationMemberReplayAccess.objects.create(
                organizationmember=self.member_with_access
            )
            self.login_as(self.user_without_access)
            url = f"/api/0/organizations/{self.organization.slug}/replays/"
            response = self.client.get(url)
            assert response.status_code == 200

    def test_removing_last_user_from_allowlist_keeps_access_denied(self) -> None:
        """When the last user is removed from allowlist, access remains denied (empty allowlist = no access)"""
        with self.feature("organizations:session-replay"):
            self._enable_granular_permissions()
            access_record = OrganizationMemberReplayAccess.objects.create(
                organizationmember=self.member_with_access
            )

            self.login_as(self.user_without_access)
            url = f"/api/0/organizations/{self.organization.slug}/replays/"
            response = self.client.get(url)
            assert response.status_code == 403

            access_record.delete()

            assert not OrganizationMemberReplayAccess.objects.filter(
                organizationmember__organization=self.organization
            ).exists()

            response = self.client.get(url)
            assert response.status_code == 403

    def test_disabling_org_option_reopens_access(self) -> None:
        """When org option is disabled, all org members regain access"""
        with self.feature("organizations:session-replay"):
            self._enable_granular_permissions()
            OrganizationMemberReplayAccess.objects.create(
                organizationmember=self.member_with_access
            )

            self.login_as(self.user_without_access)
            url = f"/api/0/organizations/{self.organization.slug}/replays/"
            response = self.client.get(url)
            assert response.status_code == 403

            OrganizationOption.objects.set_value(
                organization=self.organization,
                key="sentry:granular-replay-permissions",
                value=False,
            )

            response = self.client.get(url)
            assert response.status_code == 200

    def test_inactive_superuser_does_not_have_access(self) -> None:
        """Superuser without active superuser session cannot bypass granular permissions"""
        superuser = self.create_user(is_superuser=True)
        self.create_member(organization=self.organization, user=superuser)

        with self.feature("organizations:session-replay"):
            self._enable_granular_permissions()
            OrganizationMemberReplayAccess.objects.create(
                organizationmember=self.member_with_access
            )

            self.login_as(superuser)
            url = f"/api/0/organizations/{self.organization.slug}/replays/"
            response = self.client.get(url)
            assert response.status_code == 403

    def test_staff_does_not_have_access(self) -> None:
        """Staff cannot bypass granular replay permissions"""
        staff_user = self.create_user(is_staff=True)
        self.create_member(organization=self.organization, user=staff_user)

        with self.feature("organizations:session-replay"):
            self._enable_granular_permissions()
            OrganizationMemberReplayAccess.objects.create(
                organizationmember=self.member_with_access
            )

            self.login_as(staff_user, staff=True)
            url = f"/api/0/organizations/{self.organization.slug}/replays/"
            response = self.client.get(url)
            assert response.status_code == 403

    def test_active_superuser_with_membership_has_access(self) -> None:
        """Active superuser can access replay data even when not in allowlist"""
        superuser = self.create_user(is_superuser=True)
        self.create_member(organization=self.organization, user=superuser)

        with self.feature("organizations:session-replay"):
            self._enable_granular_permissions()
            OrganizationMemberReplayAccess.objects.create(
                organizationmember=self.member_with_access
            )

            self.login_as(superuser, superuser=True)
            url = f"/api/0/organizations/{self.organization.slug}/replays/"
            response = self.client.get(url)
            assert response.status_code == 200

    def test_staff_denied_with_empty_allowlist(self) -> None:
        """Staff cannot bypass granular replay permissions even when allowlist is empty"""
        staff_user = self.create_user(is_staff=True)
        self.create_member(organization=self.organization, user=staff_user)

        with self.feature("organizations:session-replay"):
            self._enable_granular_permissions()

            self.login_as(staff_user, staff=True)
            url = f"/api/0/organizations/{self.organization.slug}/replays/"
            response = self.client.get(url)
            assert response.status_code == 403

    def test_active_superuser_without_membership_has_access(self) -> None:
        """Active superuser can access replay data even when not an org member"""
        superuser = self.create_user(is_superuser=True)
        # Note: superuser is NOT added as org member

        with self.feature("organizations:session-replay"):
            self._enable_granular_permissions()
            OrganizationMemberReplayAccess.objects.create(
                organizationmember=self.member_with_access
            )

            self.login_as(superuser, superuser=True)
            url = f"/api/0/organizations/{self.organization.slug}/replays/"
            response = self.client.get(url)
            assert response.status_code == 200

    def test_active_superuser_without_membership_empty_allowlist(self) -> None:
        """Active superuser can access replay data even with empty allowlist and no org membership"""
        superuser = self.create_user(is_superuser=True)
        # Note: superuser is NOT added as org member

        with self.feature("organizations:session-replay"):
            self._enable_granular_permissions()
            # No allowlist records created

            self.login_as(superuser, superuser=True)
            url = f"/api/0/organizations/{self.organization.slug}/replays/"
            response = self.client.get(url)
            assert response.status_code == 200

    def test_org_auth_token_with_event_read_has_access(self) -> None:
        """Org auth tokens with event:read scope should have access to replays"""
        with self.feature("organizations:session-replay"):
            self._enable_granular_permissions()
            OrganizationMemberReplayAccess.objects.create(
                organizationmember=self.member_with_access
            )

            with assume_test_silo_mode(SiloMode.CONTROL), outbox_runner():
                token_str = generate_token(self.organization.slug, "")
                OrgAuthToken.objects.create(
                    organization_id=self.organization.id,
                    name="test token",
                    token_hashed=hash_token(token_str),
                    token_last_characters="ABCD",
                    scope_list=["org:read", "event:read"],
                    date_last_used=None,
                )

            url = f"/api/0/organizations/{self.organization.slug}/replays/"
            response = self.client.get(url, HTTP_AUTHORIZATION=f"Bearer {token_str}")
            assert response.status_code == 200

    def test_org_auth_token_without_event_read_denied(self) -> None:
        """Org auth tokens without event:read scope should be denied replay access"""
        with self.feature("organizations:session-replay"):
            self._enable_granular_permissions()
            OrganizationMemberReplayAccess.objects.create(
                organizationmember=self.member_with_access
            )

            with assume_test_silo_mode(SiloMode.CONTROL), outbox_runner():
                token_str = generate_token(self.organization.slug, "")
                OrgAuthToken.objects.create(
                    organization_id=self.organization.id,
                    name="test token",
                    token_hashed=hash_token(token_str),
                    token_last_characters="ABCD",
                    scope_list=["org:read"],  # No event:read scope
                    date_last_used=None,
                )

            url = f"/api/0/organizations/{self.organization.slug}/replays/"
            response = self.client.get(url, HTTP_AUTHORIZATION=f"Bearer {token_str}")
            assert response.status_code == 403

    def test_org_auth_token_with_event_read_empty_allowlist_has_access(self) -> None:
        """Org auth tokens with event:read scope should have access even when allowlist is empty"""
        with self.feature("organizations:session-replay"):
            self._enable_granular_permissions()
            # No OrganizationMemberReplayAccess records created - empty allowlist

            with assume_test_silo_mode(SiloMode.CONTROL), outbox_runner():
                token_str = generate_token(self.organization.slug, "")
                OrgAuthToken.objects.create(
                    organization_id=self.organization.id,
                    name="test token",
                    token_hashed=hash_token(token_str),
                    token_last_characters="ABCD",
                    scope_list=["org:read", "event:read"],
                    date_last_used=None,
                )

            url = f"/api/0/organizations/{self.organization.slug}/replays/"
            response = self.client.get(url, HTTP_AUTHORIZATION=f"Bearer {token_str}")
            assert response.status_code == 200

    def test_personal_token_with_replay_permission(self) -> None:
        """Personal tokens should have granular permissions applied - user with access can access"""
        with self.feature("organizations:session-replay"):
            self._enable_granular_permissions()
            OrganizationMemberReplayAccess.objects.create(
                organizationmember=self.member_with_access
            )

            with assume_test_silo_mode(SiloMode.CONTROL):
                api_token = ApiToken.objects.create(
                    user=self.user_with_access, scope_list=["org:read"]
                )

            url = f"/api/0/organizations/{self.organization.slug}/replays/"
            response = self.client.get(url, HTTP_AUTHORIZATION=f"Bearer {api_token.token}")
            assert response.status_code == 200

    def test_personal_token_without_replay_permission(self) -> None:
        """Personal tokens should have granular permissions applied - user without access cannot access"""
        with self.feature("organizations:session-replay"):
            self._enable_granular_permissions()
            OrganizationMemberReplayAccess.objects.create(
                organizationmember=self.member_with_access
            )

            with assume_test_silo_mode(SiloMode.CONTROL):
                api_token = ApiToken.objects.create(
                    user=self.user_without_access, scope_list=["org:read"]
                )

            url = f"/api/0/organizations/{self.organization.slug}/replays/"
            response = self.client.get(url, HTTP_AUTHORIZATION=f"Bearer {api_token.token}")
            assert response.status_code == 403

    def test_personal_token_with_replay_read_scope(self) -> None:
        with self.feature("organizations:session-replay"):
            with assume_test_silo_mode(SiloMode.CONTROL):
                api_token = ApiToken.objects.create(
                    user=self.user_with_access, scope_list=["replay:read"]
                )

            url = f"/api/0/organizations/{self.organization.slug}/replays/"
            response = self.client.get(url, HTTP_AUTHORIZATION=f"Bearer {api_token.token}")
            assert response.status_code == 200

    def test_personal_token_with_replay_read_scope_still_needs_allowlist(self) -> None:
        with self.feature("organizations:session-replay"):
            self._enable_granular_permissions()
            OrganizationMemberReplayAccess.objects.create(
                organizationmember=self.member_with_access
            )

            with assume_test_silo_mode(SiloMode.CONTROL):
                api_token = ApiToken.objects.create(
                    user=self.user_without_access, scope_list=["replay:read"]
                )

            url = f"/api/0/organizations/{self.organization.slug}/replays/"
            response = self.client.get(url, HTTP_AUTHORIZATION=f"Bearer {api_token.token}")
            assert response.status_code == 403

    def test_personal_token_without_replay_or_org_scope_denied(self) -> None:
        with self.feature("organizations:session-replay"):
            with assume_test_silo_mode(SiloMode.CONTROL):
                api_token = ApiToken.objects.create(
                    user=self.user_with_access, scope_list=["dashboard:read"]
                )

            url = f"/api/0/organizations/{self.organization.slug}/replays/"
            response = self.client.get(url, HTTP_AUTHORIZATION=f"Bearer {api_token.token}")
            assert response.status_code == 403

    def test_sentry_app_with_event_read_scope_has_access(self) -> None:
        """SentryApp with event:read scope should have access to replays"""
        with self.feature("organizations:session-replay"):
            self._enable_granular_permissions()
            OrganizationMemberReplayAccess.objects.create(
                organizationmember=self.member_with_access
            )

            sentry_app = self.create_sentry_app(
                organization=self.organization,
                scopes=["org:read", "event:read"],  # org:read needed for org endpoint access
                published=False,
                verify_install=False,
            )
            installation = self.create_sentry_app_installation(
                slug=sentry_app.slug,
                organization=self.organization,
                user=self.user_with_access,
            )

            assert installation.api_token is not None
            url = f"/api/0/organizations/{self.organization.slug}/replays/"
            response = self.client.get(
                url,
                HTTP_AUTHORIZATION=f"Bearer {installation.api_token.token}",
            )
            # SentryApp with event:read bypasses member allowlist
            assert response.status_code == 200

    def test_sentry_app_without_event_read_scope_denied(self) -> None:
        """SentryApp without event:read scope should be denied replay access"""
        with self.feature("organizations:session-replay"):
            self._enable_granular_permissions()
            OrganizationMemberReplayAccess.objects.create(
                organizationmember=self.member_with_access
            )

            sentry_app = self.create_sentry_app(
                organization=self.organization,
                scopes=["org:read"],  # org:read but no event:read scope
                published=False,
                verify_install=False,
            )
            installation = self.create_sentry_app_installation(
                slug=sentry_app.slug,
                organization=self.organization,
                user=self.user_with_access,
            )

            assert installation.api_token is not None
            url = f"/api/0/organizations/{self.organization.slug}/replays/"
            response = self.client.get(
                url,
                HTTP_AUTHORIZATION=f"Bearer {installation.api_token.token}",
            )
            assert response.status_code == 403

    def test_sentry_app_with_event_read_empty_allowlist_has_access(self) -> None:
        """SentryApp with event:read scope should have access even with empty allowlist"""
        with self.feature("organizations:session-replay"):
            self._enable_granular_permissions()
            # No OrganizationMemberReplayAccess records - empty allowlist

            sentry_app = self.create_sentry_app(
                organization=self.organization,
                scopes=["org:read", "event:read"],  # org:read needed for org endpoint access
                published=False,
                verify_install=False,
            )
            installation = self.create_sentry_app_installation(
                slug=sentry_app.slug,
                organization=self.organization,
                user=self.user_with_access,
            )

            assert installation.api_token is not None
            url = f"/api/0/organizations/{self.organization.slug}/replays/"
            response = self.client.get(
                url,
                HTTP_AUTHORIZATION=f"Bearer {installation.api_token.token}",
            )
            # SentryApp with event:read bypasses member allowlist
            assert response.status_code == 200

    def _api_key_get_replays(self) -> Response:
        with assume_test_silo_mode(SiloMode.CONTROL):
            key = ApiKey.objects.create(
                organization_id=self.organization.id, scope_list=["org:read", "event:read"]
            )
        url = f"/api/0/organizations/{self.organization.slug}/replays/"
        return self.client.get(url, HTTP_AUTHORIZATION=self.create_basic_auth_header(key.key))

    def test_api_key_does_not_get_a_pending_invites_access(self) -> None:
        with self.feature("organizations:session-replay"):
            self._enable_granular_permissions()
            OrganizationMemberReplayAccess.objects.create(
                organizationmember=self.member_with_access
            )
            # An org requiring 2FA turns non-compliant members back into pending invites,
            # keeping their allowlist entry.
            self.member_with_access.remove_user()
            self.member_with_access.save()

            response = self._api_key_get_replays()
            assert response.status_code == 403

    def test_api_key_with_several_pending_invites_denied(self) -> None:
        with self.feature("organizations:session-replay"):
            self._enable_granular_permissions()
            OrganizationMemberReplayAccess.objects.create(
                organizationmember=self.member_with_access
            )
            self.create_member(organization=self.organization, email="a@example.com")
            self.create_member(organization=self.organization, email="b@example.com")

            response = self._api_key_get_replays()
            assert response.status_code == 403

    def _get_replays(self) -> Response:
        return self.client.get(f"/api/0/organizations/{self.organization.slug}/replays/")

    def test_team_member_has_access(self) -> None:
        team = self.create_team(organization=self.organization, idp_provisioned=True)
        self.create_team_membership(team=team, member=self.member_with_access)
        TeamReplayAccess.objects.create(team=team)

        with self.feature("organizations:session-replay"):
            self._enable_granular_permissions()
            self.login_as(self.user_with_access)
            assert self._get_replays().status_code == 200

            self.login_as(self.user_without_access)
            assert self._get_replays().status_code == 403

    def test_removing_member_from_team_revokes_access(self) -> None:
        team = self.create_team(organization=self.organization, idp_provisioned=True)
        self.create_team_membership(team=team, member=self.member_with_access)
        TeamReplayAccess.objects.create(team=team)

        with self.feature("organizations:session-replay"):
            self._enable_granular_permissions()
            self.login_as(self.user_with_access)
            assert self._get_replays().status_code == 200

            OrganizationMemberTeam.objects.filter(
                team=team, organizationmember=self.member_with_access
            ).delete()
            assert self._get_replays().status_code == 403

    def test_inactive_team_membership_has_no_access(self) -> None:
        team = self.create_team(organization=self.organization, idp_provisioned=True)
        omt = self.create_team_membership(team=team, member=self.member_with_access)
        omt.update(is_active=False)
        TeamReplayAccess.objects.create(team=team)

        with self.feature("organizations:session-replay"):
            self._enable_granular_permissions()
            self.login_as(self.user_with_access)
            assert self._get_replays().status_code == 403

    def test_team_pending_deletion_has_no_access(self) -> None:
        team = self.create_team(organization=self.organization, idp_provisioned=True)
        self.create_team_membership(team=team, member=self.member_with_access)
        TeamReplayAccess.objects.create(team=team)
        team.update(status=TeamStatus.PENDING_DELETION)

        with self.feature("organizations:session-replay"):
            self._enable_granular_permissions()
            self.login_as(self.user_with_access)
            assert self._get_replays().status_code == 403

    def test_member_allowlist_and_team_grants_combine(self) -> None:
        team = self.create_team(organization=self.organization, idp_provisioned=True)
        self.create_team_membership(team=team, member=self.member_with_access)
        TeamReplayAccess.objects.create(team=team)
        OrganizationMemberReplayAccess.objects.create(organizationmember=self.member_without_access)

        with self.feature("organizations:session-replay"):
            self._enable_granular_permissions()
            self.login_as(self.user_with_access)
            assert self._get_replays().status_code == 200

            self.login_as(self.user_without_access)
            assert self._get_replays().status_code == 200

    def test_team_not_provisioned_by_idp_has_no_access(self) -> None:
        team = self.create_team(organization=self.organization)
        self.create_team_membership(team=team, member=self.member_with_access)
        TeamReplayAccess.objects.create(team=team)

        with self.feature("organizations:session-replay"):
            self._enable_granular_permissions()
            self.login_as(self.user_with_access)
            assert self._get_replays().status_code == 403

    def test_resetting_idp_flags_revokes_team_access(self) -> None:
        team = self.create_team(organization=self.organization, idp_provisioned=True)
        self.create_team_membership(team=team, member=self.member_with_access)
        TeamReplayAccess.objects.create(team=team)

        with self.feature("organizations:session-replay"):
            self._enable_granular_permissions()
            self.login_as(self.user_with_access)
            assert self._get_replays().status_code == 200

            organization_service.reset_idp_flags(organization_id=self.organization.id)

            assert not TeamReplayAccess.objects.filter(team=team).exists()
            assert self._get_replays().status_code == 403
