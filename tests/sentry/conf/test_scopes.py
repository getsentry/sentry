import re
from collections.abc import Mapping, Sequence

from django.conf import settings

from sentry.conf.server import (
    GRANULAR_SCOPES,
    SENTRY_READONLY_SCOPES,
    SENTRY_SCOPE_BUNDLES,
    SENTRY_SCOPE_HIERARCHY_MAPPING,
    SENTRY_SCOPES,
)
from sentry.models.apiscopes import ApiScopes
from sentry.service_accounts.models import GRANTABLE_SCOPES
from sentry.testutils.cases import TestCase

SERVICE_ACCOUNT_SCOPES = {"service_account:read", "service_account:write"}
# Resources whose scopes are explicit, so write does not imply read.
EXPLICIT_SCOPE_RESOURCES = {
    "attachment",
    "inbox",
    "replay",
    "saved_query",
    "service_account",
    "user_preference",
}

# Scopes are `<resource>:<action>`, see src/AGENTS.md. Adding a verb here should be a
# deliberate choice made in review, not a way to name a resource.
SCOPE_ACTIONS = {"read", "write", "admin", "create", "invite", "publish"}
SCOPE_RESOURCE_RE = re.compile(r"[a-z]+(_[a-z]+)*")
BUNDLE_NAME_RE = re.compile(r"bundle:[a-z]+(_[a-z]+)*")
# OIDC requires these exact names.
OIDC_SCOPES = {"openid", "profile", "email"}
# Older scopes that name a resource or capability in the action slot. Do not add to this.
LEGACY_SCOPE_NAMES = {
    "org:integrations",
    "org:ci",
    "org:tokens",
    "project:releases",
    "project:distribution",
}


class ScopesTest(TestCase):
    def test_scope_hierarchy_maintained(self) -> None:
        assert "org:superuser" not in SENTRY_SCOPES
        for scope in SENTRY_SCOPES:
            assert scope in SENTRY_SCOPE_HIERARCHY_MAPPING

            # exclude special OAuth scopes
            if ":" not in scope:
                continue
            resource, access_level = scope.split(":")

            # check that scope is in its own mapping
            assert scope in SENTRY_SCOPE_HIERARCHY_MAPPING[scope]

            # granular and service account scopes are explicit and imply nothing else
            if scope in GRANULAR_SCOPES or resource in EXPLICIT_SCOPE_RESOURCES:
                assert SENTRY_SCOPE_HIERARCHY_MAPPING[scope] == {scope}
                continue

            # check that write grants read
            if access_level == "write":
                assert resource + ":read" in SENTRY_SCOPE_HIERARCHY_MAPPING[scope]

            # # check that admin grants read+write
            if access_level == "admin":
                assert resource + ":read" in SENTRY_SCOPE_HIERARCHY_MAPPING[scope]
                assert resource + ":write" in SENTRY_SCOPE_HIERARCHY_MAPPING[scope]

    def test_scope_names_follow_resource_action(self) -> None:
        for scope in SENTRY_SCOPES - OIDC_SCOPES - LEGACY_SCOPE_NAMES - SENTRY_SCOPE_BUNDLES.keys():
            resource, _, action = scope.partition(":")
            assert SCOPE_RESOURCE_RE.fullmatch(resource) and action in SCOPE_ACTIONS, (
                f"{scope!r} must be <resource>:<action>, with a snake_case resource "
                f"(e.g. project_key) and an action in {sorted(SCOPE_ACTIONS)}. See src/AGENTS.md."
            )

    def test_bundle_names(self) -> None:
        # A bundle names a set of scopes, not an action on a resource.
        for bundle in SENTRY_SCOPE_BUNDLES:
            assert BUNDLE_NAME_RE.fullmatch(bundle), f"{bundle!r} must be bundle:<snake_case>"

    def test_legacy_scope_names_still_exist(self) -> None:
        # Drop an entry here once its scope is removed or renamed.
        assert LEGACY_SCOPE_NAMES <= SENTRY_SCOPES

    def test_scope_sets_group_one_resource(self) -> None:
        # Each set gets one consent description, so mixing resources hides one of them.
        for scope_set in settings.SENTRY_SCOPE_SETS:
            resources = {scope.partition(":")[0] for scope, _ in scope_set}
            assert len(resources) == 1, resources

    def test_readonly_scopes(self) -> None:
        for scope in SENTRY_SCOPES:
            if ":read" in scope:
                assert scope in SENTRY_READONLY_SCOPES

    def test_service_account_write_requires_global_role(self) -> None:
        # A role that can set allProjects must already see every project.
        for role in (*settings.SENTRY_ROLES, *settings.SENTRY_GRANULAR_ROLES):
            if "service_account:write" in role["scopes"]:
                assert role.get("is_global"), role["id"]

    def test_service_account_scopes_granted_to_manager_and_owner(self) -> None:
        for roles in (settings.SENTRY_ROLES, settings.SENTRY_GRANULAR_ROLES):
            granted = {role["id"] for role in roles if SERVICE_ACCOUNT_SCOPES <= role["scopes"]}
            assert granted == {"manager", "owner"}

    def test_service_account_read_granted_to_org_readers(self) -> None:
        for roles in (settings.SENTRY_ROLES, settings.SENTRY_GRANULAR_ROLES):
            granted = {role["id"] for role in roles if "service_account:read" in role["scopes"]}
            assert granted == {"member", "admin", "manager", "owner"}

    def test_replay_scopes_granted_to_roles(self) -> None:
        # replay:write matches project:write, which deleting a replay required before it.
        for roles in (settings.SENTRY_ROLES, settings.SENTRY_GRANULAR_ROLES):
            readers = {role["id"] for role in roles if "replay:read" in role["scopes"]}
            writers = {role["id"] for role in roles if "replay:write" in role["scopes"]}
            assert readers == {"member", "admin", "manager", "owner"}
            assert writers == {"admin", "manager", "owner"}

        team_readers = {r["id"] for r in settings.SENTRY_TEAM_ROLES if "replay:read" in r["scopes"]}
        team_writers = {
            r["id"] for r in settings.SENTRY_TEAM_ROLES if "replay:write" in r["scopes"]
        }
        assert team_readers == {"contributor", "admin"}
        assert team_writers == {"admin"}

    def test_telemetry_read_granted_to_org_readers(self) -> None:
        for roles in (settings.SENTRY_ROLES, settings.SENTRY_GRANULAR_ROLES):
            granted = {role["id"] for role in roles if "telemetry:read" in role["scopes"]}
            assert granted == {"member", "admin", "manager", "owner"}

    def test_release_scopes_granted_where_roles_had_access(self) -> None:
        # A role holds each release scope only when it could already read, write or delete
        # releases with another scope, so no member gains access.
        from sentry.api.bases.organization import OrganizationReleasePermission

        scope_map = OrganizationReleasePermission.scope_map
        for scope, method in (
            ("release:read", "GET"),
            ("release:write", "POST"),
            ("release:write", "DELETE"),
        ):
            other_scopes = set(scope_map[method]) - {scope}
            for roles in (settings.SENTRY_ROLES, settings.SENTRY_GRANULAR_ROLES):
                granted = {role["id"] for role in roles if scope in role["scopes"]}
                assert granted == {"member", "admin", "manager", "owner"}, scope
                for role in roles:
                    if scope in role["scopes"]:
                        assert other_scopes & role["scopes"], (scope, role["id"])

    def test_member_directory_read_granted_where_roles_had_access(self) -> None:
        # A role holds member_directory:read only when it could already make each read it
        # allows with another scope, so no member gains access.
        from sentry.api.bases.organizationmember import MemberPermission
        from sentry.core.endpoints.organization_member_requests_invite_details import (
            InviteRequestPermissions,
        )
        from sentry.core.endpoints.organization_member_team_details import (
            OrganizationTeamMemberPermission,
        )
        from sentry.core.endpoints.organization_member_utils import RelaxedMemberPermission
        from sentry.core.endpoints.organization_users import OrganizationUsersPermission

        for scope_map in (
            MemberPermission.scope_map,
            RelaxedMemberPermission.scope_map,
            InviteRequestPermissions.scope_map,
            OrganizationTeamMemberPermission.scope_map,
            OrganizationUsersPermission.scope_map,
        ):
            other_scopes = set(scope_map["GET"]) - {"member_directory:read"}
            for roles in (settings.SENTRY_ROLES, settings.SENTRY_GRANULAR_ROLES):
                granted = {
                    role["id"] for role in roles if "member_directory:read" in role["scopes"]
                }
                assert granted == {"member", "admin", "manager", "owner"}
                for role in roles:
                    if "member_directory:read" in role["scopes"]:
                        assert other_scopes & role["scopes"], role["id"]

    def test_organization_meta_read_granted_where_roles_had_access(self) -> None:
        # A role holds organization_meta:read only when it could already read the organization
        # with another scope, so no member gains access.
        from sentry.api.bases.organization import OrganizationMetaPermission

        other_scopes = set(OrganizationMetaPermission.scope_map["GET"]) - {"organization_meta:read"}
        for roles in (settings.SENTRY_ROLES, settings.SENTRY_GRANULAR_ROLES):
            granted = {role["id"] for role in roles if "organization_meta:read" in role["scopes"]}
            assert granted == {"member", "admin", "manager", "owner"}
            for role in roles:
                if "organization_meta:read" in role["scopes"]:
                    assert other_scopes & role["scopes"], role["id"]

    def test_project_meta_read_granted_where_roles_had_access(self) -> None:
        # A role holds project_meta:read only when it could already make each read it allows
        # with another scope, so no member gains access.
        from sentry.api.bases.organization import OrganizationProjectMetaPermission
        from sentry.core.endpoints.project_details import RelaxedProjectPermission

        for scope_map in (
            OrganizationProjectMetaPermission.scope_map,
            RelaxedProjectPermission.scope_map,
        ):
            other_scopes = set(scope_map["GET"]) - {"project_meta:read"}
            for roles in (settings.SENTRY_ROLES, settings.SENTRY_GRANULAR_ROLES):
                granted = {role["id"] for role in roles if "project_meta:read" in role["scopes"]}
                assert granted == {"member", "admin", "manager", "owner"}
                for role in roles:
                    if "project_meta:read" in role["scopes"]:
                        assert other_scopes & role["scopes"], role["id"]

    def test_project_create_granted_where_roles_could_create(self) -> None:
        # Both project creation endpoints accept project:read, so every role holding
        # project:create could already create projects where the organization allows it.
        for roles in (settings.SENTRY_ROLES, settings.SENTRY_GRANULAR_ROLES):
            granted = {role["id"] for role in roles if "project:create" in role["scopes"]}
            assert granted == {"member", "admin", "manager", "owner"}
        team_granted = {
            r["id"] for r in settings.SENTRY_TEAM_ROLES if "project:create" in r["scopes"]
        }
        assert team_granted == {"contributor", "admin"}
        for role in (
            *settings.SENTRY_ROLES,
            *settings.SENTRY_GRANULAR_ROLES,
            *settings.SENTRY_TEAM_ROLES,
        ):
            if "project:create" in role["scopes"]:
                assert "project:read" in role["scopes"], role["id"]

    def test_integration_scopes_granted_where_roles_had_access(self) -> None:
        # A role holds the integration scope of a method exactly when it already held another
        # scope that the method accepts, so no role gains or loses access.
        from sentry.api.bases.organization import OrganizationIntegrationsPermission

        for roles in (settings.SENTRY_ROLES, settings.SENTRY_GRANULAR_ROLES):
            for role in roles:
                for method, scopes in OrganizationIntegrationsPermission.scope_map.items():
                    integration_scopes = {s for s in scopes if s.startswith("integration:")}
                    other_scopes = set(scopes) - integration_scopes
                    assert bool(integration_scopes & role["scopes"]) == bool(
                        other_scopes & role["scopes"]
                    ), (role["id"], method)

    def test_sentry_app_scopes_granted_where_roles_had_access(self) -> None:
        # A role holds the sentry_app scope of a method exactly when it already held another
        # scope that the method accepts, so no role gains or loses access.
        from sentry.sentry_apps.api.bases.sentryapps import (
            SentryAppPermission,
            SentryAppsPermission,
            SentryAppStatsPermission,
            SentryAppWebhookRequestsPermission,
            SentryInternalAppTokenPermission,
        )
        from sentry.sentry_apps.api.endpoints.organization_sentry_apps import (
            OrganizationSentryAppsPermission,
        )
        from sentry.sentry_apps.api.endpoints.sentry_app_rotate_secret import (
            SentryAppRotateSecretPermission,
        )

        scope_maps: list[Mapping[str, Sequence[str]]] = [
            SentryAppsPermission.scope_map,
            SentryAppPermission.unpublished_scope_map,
            SentryAppPermission.published_scope_map,
            SentryInternalAppTokenPermission.scope_map,
            SentryAppStatsPermission.scope_map,
            SentryAppWebhookRequestsPermission.scope_map,
            SentryAppRotateSecretPermission.scope_map,
            OrganizationSentryAppsPermission.scope_map,
        ]
        for roles in (settings.SENTRY_ROLES, settings.SENTRY_GRANULAR_ROLES):
            for role in roles:
                for scope_map in scope_maps:
                    for method, scopes in scope_map.items():
                        sentry_app_scopes = {s for s in scopes if s.startswith("sentry_app:")}
                        other_scopes = set(scopes) - sentry_app_scopes
                        assert sentry_app_scopes
                        assert bool(sentry_app_scopes & role["scopes"]) == bool(
                            other_scopes & role["scopes"]
                        ), (role["id"], method)

    def test_attachment_read_granted_to_org_roles(self) -> None:
        # Organization.get_scopes withdraws it from roles below sentry:attachments_role.
        for roles in (settings.SENTRY_ROLES, settings.SENTRY_GRANULAR_ROLES):
            readers = {role["id"] for role in roles if "attachment:read" in role["scopes"]}
            assert readers == {"member", "admin", "manager", "owner"}

        # The attachments role is an organization role, so team roles don't grant the scope.
        assert not any("attachment:read" in r["scopes"] for r in settings.SENTRY_TEAM_ROLES)

    def test_attachment_write_granted_to_roles(self) -> None:
        # attachment:write matches project:admin, which deleting an attachment required before it.
        for roles in (settings.SENTRY_ROLES, settings.SENTRY_GRANULAR_ROLES):
            writers = {role["id"] for role in roles if "attachment:write" in role["scopes"]}
            assert writers == {"admin", "manager", "owner"}

        team_writers = {
            r["id"] for r in settings.SENTRY_TEAM_ROLES if "attachment:write" in r["scopes"]
        }
        assert team_writers == {"admin"}

    def test_service_account_scopes_not_grantable_to_non_humans(self) -> None:
        assert SERVICE_ACCOUNT_SCOPES <= SENTRY_SCOPES
        assert SERVICE_ACCOUNT_SCOPES.isdisjoint(GRANTABLE_SCOPES)
        assert SERVICE_ACCOUNT_SCOPES.isdisjoint(ApiScopes())

    def test_inbox_scopes_are_granted_to_member_roles(self) -> None:
        inbox_scopes = {"inbox:read", "inbox:write"}
        for roles in (settings.SENTRY_ROLES, settings.SENTRY_GRANULAR_ROLES):
            assert all(
                inbox_scopes <= role["scopes"] for role in roles if "org:read" in role["scopes"]
            )
        assert inbox_scopes.isdisjoint(GRANTABLE_SCOPES)
        assert inbox_scopes.isdisjoint(ApiScopes())
