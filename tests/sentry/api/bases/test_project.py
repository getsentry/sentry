from collections.abc import Generator
from unittest.mock import patch

import pytest
from django.contrib.sessions.backends.base import SessionBase
from django.test import RequestFactory
from rest_framework.views import APIView

from sentry.api.bases.project import (
    ProjectAndStaffPermission,
    ProjectArtifactPermission,
    ProjectDoesNotExist,
    ProjectEndpoint,
    ProjectPermission,
    ProjectReleasePermission,
    ProjectTraceItemPermission,
)
from sentry.auth.access import from_request
from sentry.db.models.fields.bounded import BoundedBigAutoField
from sentry.models.apikey import ApiKey
from sentry.models.apitoken import ApiToken
from sentry.models.organizationmember import OrganizationMember
from sentry.models.project import Project
from sentry.preprod.api.endpoints.project_preprod_upload_options import SnapshotUploadPermission
from sentry.silo.base import SiloMode
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers import with_feature
from sentry.testutils.helpers.options import override_options
from sentry.testutils.requests import drf_request_from_request
from sentry.testutils.silo import assume_test_silo_mode
from sentry.users.models.user import User
from sentry.users.services.user.serial import serialize_rpc_user
from sentry.viewer_context import (
    Actor,
    ActorType,
    ViewerContext,
    get_viewer_context,
    viewer_context_scope,
)


class ProjectPermissionBase(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.permission_cls = ProjectPermission

    def has_object_perm(
        self,
        method: str,
        obj: Project,
        auth: ApiToken | ApiKey | None = None,
        user: User | None = None,
        is_superuser: bool | None = None,
        is_staff: bool | None = None,
    ) -> bool:
        perm = self.permission_cls()
        request = self.make_request(
            user=user, auth=auth, method=method, is_superuser=is_superuser, is_staff=is_staff
        )
        drf_request = drf_request_from_request(request)
        return perm.has_permission(drf_request, APIView()) and perm.has_object_permission(
            drf_request, APIView(), obj
        )


class ProjectTraceItemPermissionTest(TestCase):
    @pytest.fixture(autouse=True)
    def granular_scopes(self) -> Generator[None]:
        with (
            with_feature("organizations:granular-permission-scopes"),
            override_options({"auth.deprecated-scope-translation.enabled": True}),
        ):
            yield

    def has_perm(self, scope_list: list[str], item_type: str) -> bool:
        with assume_test_silo_mode(SiloMode.CONTROL):
            token = self.create_user_auth_token(user=self.user, scope_list=scope_list)
        request = drf_request_from_request(
            self.make_request(
                user=self.user, auth=token, method="GET", GET={"item_type": item_type}
            )
        )
        permission = ProjectTraceItemPermission()
        return permission.has_permission(request, APIView()) and permission.has_object_permission(
            request, APIView(), self.project
        )

    def test_reads_item_type_with_its_scope_or_project_read(self) -> None:
        assert self.has_perm(["telemetry:read"], "spans")
        assert not self.has_perm(["telemetry:read"], "replays")
        assert not self.has_perm(["telemetry:read"], "attachments")
        assert self.has_perm(["replay:read"], "replays")
        assert not self.has_perm(["replay:read"], "spans")
        assert self.has_perm(["attachment:read"], "attachments")
        for item_type in ("spans", "replays", "attachments"):
            assert self.has_perm(["project:read"], item_type), item_type

    def test_member_project_scopes_must_read_item_type(self) -> None:
        # Without a token, the member's own scopes must read the item type, including on the
        # project-scope fallback of `ProjectPermission`. Creating `self.project` first keeps the
        # member off its team, so no team role grants the project scopes.
        project = self.project
        user = self.create_user()
        self.create_member(user=user, organization=self.organization, role="member")
        permission = ProjectTraceItemPermission()
        with patch.object(
            OrganizationMember, "get_scopes", return_value=frozenset({"telemetry:read"})
        ):
            for item_type, expected in (("spans", True), ("attachments", False)):
                request = drf_request_from_request(
                    self.make_request(user=user, method="GET", GET={"item_type": item_type})
                )
                assert permission.has_permission(request, APIView())
                assert permission.has_object_permission(request, APIView(), project) is expected, (
                    item_type
                )


class ProjectTraceItemPermissionWithoutGranularScopesTest(TestCase):
    def has_perm(self, scope_list: list[str], item_type: str) -> bool:
        with assume_test_silo_mode(SiloMode.CONTROL):
            token = self.create_user_auth_token(user=self.user, scope_list=scope_list)
        request = drf_request_from_request(
            self.make_request(
                user=self.user, auth=token, method="GET", GET={"item_type": item_type}
            )
        )
        permission = ProjectTraceItemPermission()
        return permission.has_permission(request, APIView()) and permission.has_object_permission(
            request, APIView(), self.project
        )

    @override_options({"auth.deprecated-scope-translation.enabled": True})
    def test_only_project_scopes_read_trace_items(self) -> None:
        # Without the granular scopes flag, the same as before the item type scopes existed.
        assert not self.has_perm(["telemetry:read"], "spans")
        assert not self.has_perm(["replay:read"], "replays")
        assert not self.has_perm(["attachment:read"], "attachments")
        for item_type in ("spans", "replays", "attachments"):
            assert self.has_perm(["project:read"], item_type), item_type


class ProjectReleasePermissionTest(ProjectPermissionBase):
    def setUp(self) -> None:
        super().setUp()
        self.permission_cls = ProjectReleasePermission

    def has_token_perm(self, scope_list: list[str], method: str = "GET") -> bool:
        with assume_test_silo_mode(SiloMode.CONTROL):
            token = self.create_user_auth_token(user=self.user, scope_list=scope_list)
        return self.has_object_perm(method, self.project, auth=token, user=self.user)

    def test_release_scopes_by_method(self) -> None:
        for scope, allowed in (
            ("release:read", {"GET"}),
            ("release:write", {"POST", "PUT", "DELETE"}),
        ):
            for method in ("GET", "POST", "PUT", "DELETE"):
                assert self.has_token_perm([scope], method) == (method in allowed), (scope, method)

    def test_release_scopes_do_not_reach_artifacts(self) -> None:
        self.permission_cls = ProjectArtifactPermission
        for scope in ("release:read", "release:write"):
            for method in ("GET", "POST", "PUT", "DELETE"):
                assert not self.has_token_perm([scope], method), (scope, method)


class ProjectArtifactPermissionTest(ProjectPermissionBase):
    def setUp(self) -> None:
        super().setUp()
        self.permission_cls = ProjectArtifactPermission

    def has_token_perm(self, scope_list: list[str], method: str = "GET") -> bool:
        with assume_test_silo_mode(SiloMode.CONTROL):
            token = self.create_user_auth_token(user=self.user, scope_list=scope_list)
        return self.has_object_perm(method, self.project, auth=token, user=self.user)

    def test_artifact_scopes_by_method(self) -> None:
        for scope, allowed in (
            ("artifact:read", {"GET"}),
            ("artifact:write", {"POST", "PUT"}),
            ("artifact:admin", {"DELETE"}),
        ):
            for method in ("GET", "POST", "PUT", "DELETE"):
                assert self.has_token_perm([scope], method) == (method in allowed), (scope, method)

    def test_artifact_scopes_do_not_reach_releases(self) -> None:
        self.permission_cls = ProjectReleasePermission
        for scope in ("artifact:read", "artifact:write", "artifact:admin"):
            for method in ("GET", "POST", "PUT", "DELETE"):
                assert not self.has_token_perm([scope], method), (scope, method)

    def test_snapshot_upload_options_need_artifact_write(self) -> None:
        self.permission_cls = SnapshotUploadPermission
        assert self.has_token_perm(["artifact:write"])
        assert not self.has_token_perm(["artifact:read"])


class ProjectEndpointViewerContextTest(TestCase):
    def test_convert_args_enriches_viewer_context_with_organization(self) -> None:
        endpoint = ProjectEndpoint()
        raw_request = RequestFactory().get("/")
        raw_request.session = SessionBase()
        raw_request.user = self.user
        raw_request.auth = None
        raw_request.access = from_request(drf_request_from_request(raw_request), self.organization)
        request = drf_request_from_request(raw_request)
        request._request.organization = None

        with viewer_context_scope(
            ViewerContext(actor=Actor(type=ActorType.USER, actor_id=self.user.id))
        ):
            endpoint.convert_args(request, self.organization.slug, self.project.slug)
            ctx = get_viewer_context()

        assert ctx is not None
        assert ctx.actor.actor_id == self.user.id
        assert ctx.organization_id == self.organization.id

    def test_convert_args_with_out_of_range_project_id(self) -> None:
        endpoint = ProjectEndpoint()
        request = drf_request_from_request(RequestFactory().get("/"))

        with pytest.raises(ProjectDoesNotExist):
            endpoint.convert_args(
                request, self.organization.slug, str(BoundedBigAutoField.MAX_VALUE + 1)
            )


class ProjectPermissionTest(ProjectPermissionBase):
    def test_regular_user(self) -> None:
        user = self.create_user(is_superuser=False)
        assert not self.has_object_perm("GET", self.project, user=user)
        assert not self.has_object_perm("POST", self.project, user=user)
        assert not self.has_object_perm("PUT", self.project, user=user)
        assert not self.has_object_perm("DELETE", self.project, user=user)

    def test_superuser(self) -> None:
        user = self.create_user(is_superuser=True)
        assert self.has_object_perm("GET", self.project, user=user, is_superuser=True)
        assert self.has_object_perm("POST", self.project, user=user, is_superuser=True)
        assert self.has_object_perm("PUT", self.project, user=user, is_superuser=True)
        assert self.has_object_perm("DELETE", self.project, user=user, is_superuser=True)

    def test_member_without_team_membership(self) -> None:
        team = self.create_team(organization=self.organization)
        user = self.create_user(is_superuser=False)
        self.create_member(user=user, organization=self.organization, role="member", teams=[team])
        # if `allow_joinleave` is True, members should be able to GET a project even if
        # it has no teams
        assert self.has_object_perm("GET", self.project, user=user)
        assert not self.has_object_perm("POST", self.project, user=user)
        assert not self.has_object_perm("PUT", self.project, user=user)
        assert not self.has_object_perm("DELETE", self.project, user=user)

    def test_member_with_team_membership(self) -> None:
        user = self.create_user(is_superuser=False)
        self.create_member(
            user=user, organization=self.organization, role="member", teams=[self.team]
        )
        assert self.has_object_perm("GET", self.project, user=user)
        assert not self.has_object_perm("POST", self.project, user=user)
        assert not self.has_object_perm("PUT", self.project, user=user)
        assert not self.has_object_perm("DELETE", self.project, user=user)

    @with_feature("organizations:team-roles")
    def test_member_with_team_membership_and_team_role_admin(self) -> None:
        team = self.create_team(organization=self.organization)
        project = self.create_project(organization=self.organization, teams=[team])
        user = self.create_user(is_superuser=False)
        member = self.create_member(user=user, organization=self.organization, role="member")
        self.create_team_membership(team, member, role="admin")
        assert self.has_object_perm("GET", project, user=user)
        assert self.has_object_perm("POST", project, user=user)
        assert self.has_object_perm("PUT", project, user=user)
        assert self.has_object_perm("DELETE", project, user=user)

    def test_admin_without_team_membership(self) -> None:
        team = self.create_team(organization=self.organization)
        user = self.create_user(is_superuser=False)
        self.create_member(user=user, organization=self.organization, role="admin", teams=[team])
        # if `allow_joinleave` is True, admins can act on teams
        # they don't have access to
        assert self.has_object_perm("GET", self.project, user=user)
        assert self.has_object_perm("POST", self.project, user=user)
        assert self.has_object_perm("PUT", self.project, user=user)
        assert self.has_object_perm("DELETE", self.project, user=user)

    def test_admin_with_team_membership(self) -> None:
        user = self.create_user(is_superuser=False)
        self.create_member(
            user=user, organization=self.organization, role="admin", teams=[self.team]
        )
        assert self.has_object_perm("GET", self.project, user=user)
        assert self.has_object_perm("POST", self.project, user=user)
        assert self.has_object_perm("PUT", self.project, user=user)
        assert self.has_object_perm("DELETE", self.project, user=user)

    def test_manager_without_team_membership(self) -> None:
        team = self.create_team(organization=self.organization)
        user = self.create_user(is_superuser=False)
        self.create_member(user=user, organization=self.organization, role="manager", teams=[team])
        assert self.has_object_perm("GET", self.project, user=user)
        assert self.has_object_perm("POST", self.project, user=user)
        assert self.has_object_perm("PUT", self.project, user=user)
        assert self.has_object_perm("DELETE", self.project, user=user)

    def test_manager_with_team_membership(self) -> None:
        user = self.create_user(is_superuser=False)
        self.create_member(
            user=user, organization=self.organization, role="manager", teams=[self.team]
        )
        assert self.has_object_perm("GET", self.project, user=user)
        assert self.has_object_perm("POST", self.project, user=user)
        assert self.has_object_perm("PUT", self.project, user=user)
        assert self.has_object_perm("DELETE", self.project, user=user)

    def test_manager_if_project_has_no_teams(self) -> None:
        project = self.create_project(organization=self.organization, teams=[])
        user = self.create_user(is_superuser=False)
        self.create_member(user=user, organization=self.organization, role="manager")
        assert self.has_object_perm("GET", project, user=user)
        assert self.has_object_perm("POST", project, user=user)
        assert self.has_object_perm("PUT", project, user=user)
        assert self.has_object_perm("DELETE", project, user=user)

    def test_owner_without_team_membership(self) -> None:
        team = self.create_team(organization=self.organization)
        user = self.create_user(is_superuser=False)
        self.create_member(user=user, organization=self.organization, role="owner", teams=[team])
        assert self.has_object_perm("GET", self.project, user=user)
        assert self.has_object_perm("POST", self.project, user=user)
        assert self.has_object_perm("PUT", self.project, user=user)
        assert self.has_object_perm("DELETE", self.project, user=user)

    def test_owner_with_team_membership(self) -> None:
        user = self.create_user(is_superuser=False)
        self.create_member(
            user=user, organization=self.organization, role="owner", teams=[self.team]
        )
        assert self.has_object_perm("GET", self.project, user=user)
        assert self.has_object_perm("POST", self.project, user=user)
        assert self.has_object_perm("PUT", self.project, user=user)
        assert self.has_object_perm("DELETE", self.project, user=user)

    def test_owner_if_project_has_no_teams(self) -> None:
        project = self.create_project(organization=self.organization, teams=[])
        user = self.create_user(is_superuser=False)
        self.create_member(user=user, organization=self.organization, role="owner")
        assert self.has_object_perm("GET", project, user=user)
        assert self.has_object_perm("POST", project, user=user)
        assert self.has_object_perm("PUT", project, user=user)
        assert self.has_object_perm("DELETE", project, user=user)

    def test_api_key_with_org_access(self) -> None:
        key = self.create_api_key(organization=self.organization, scope_list=["project:read"])
        assert self.has_object_perm("GET", self.project, auth=key)
        assert not self.has_object_perm("POST", self.project, auth=key)
        assert not self.has_object_perm("PUT", self.project, auth=key)
        assert not self.has_object_perm("DELETE", self.project, auth=key)

    def test_api_key_without_org_access(self) -> None:
        key = self.create_api_key(
            organization=self.create_organization(), scope_list=["project:read"]
        )
        assert not self.has_object_perm("GET", self.project, auth=key)
        assert not self.has_object_perm("POST", self.project, auth=key)
        assert not self.has_object_perm("PUT", self.project, auth=key)
        assert not self.has_object_perm("DELETE", self.project, auth=key)

    def test_api_key_without_access(self) -> None:
        key = self.create_api_key(organization=self.organization)
        assert not self.has_object_perm("GET", self.project, auth=key)
        assert not self.has_object_perm("POST", self.project, auth=key)
        assert not self.has_object_perm("PUT", self.project, auth=key)
        assert not self.has_object_perm("DELETE", self.project, auth=key)

    def test_api_key_with_wrong_access(self) -> None:
        key = self.create_api_key(organization=self.organization, scope_list=["team:read"])
        assert not self.has_object_perm("GET", self.project, auth=key)
        assert not self.has_object_perm("POST", self.project, auth=key)
        assert not self.has_object_perm("PUT", self.project, auth=key)
        assert not self.has_object_perm("DELETE", self.project, auth=key)

    def test_api_key_with_wrong_access_for_method(self) -> None:
        key = self.create_api_key(organization=self.organization, scope_list=["project:write"])
        assert self.has_object_perm("GET", self.project, auth=key)
        assert self.has_object_perm("POST", self.project, auth=key)
        assert self.has_object_perm("PUT", self.project, auth=key)
        assert not self.has_object_perm("DELETE", self.project, auth=key)

    def test_project_no_team_sentry_app_installed(self) -> None:
        project = self.create_project(teams=[self.team])
        self.team.delete()
        other_org = self.create_organization()
        sentry_app = self.create_sentry_app(
            name="my_app",
            organization=other_org,
            scopes=("project:write",),
            webhook_url="http://example.com",
        )
        self.create_sentry_app_installation(
            slug=sentry_app.slug, organization=self.organization, user=self.user
        )

        assert self.has_object_perm("GET", project, user=sentry_app.proxy_user)
        assert self.has_object_perm("POST", project, user=sentry_app.proxy_user)
        assert self.has_object_perm("PUT", project, user=sentry_app.proxy_user)
        assert not self.has_object_perm("DELETE", project, user=sentry_app.proxy_user)

    def test_project_no_team_sentry_app_not_installed(self) -> None:
        project = self.create_project(teams=[self.team])
        self.team.delete()
        other_org = self.create_organization()
        sentry_app = self.create_sentry_app(
            name="my_app",
            organization=other_org,
            scopes=("project:write",),
            webhook_url="http://example.com",
        )
        # install on other org
        self.create_sentry_app_installation(
            slug=sentry_app.slug, organization=other_org, user=self.user
        )

        assert not self.has_object_perm("GET", project, user=sentry_app.proxy_user)
        assert not self.has_object_perm("POST", project, user=sentry_app.proxy_user)
        assert not self.has_object_perm("PUT", project, user=sentry_app.proxy_user)
        assert not self.has_object_perm("DELETE", project, user=sentry_app.proxy_user)


class ProjectPermissionNoJoinLeaveTest(ProjectPermissionBase):
    def setUp(self) -> None:
        super().setUp()
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        self.team = self.create_team(organization=self.organization)
        self.project = self.create_project(organization=self.organization)

    def test_regular_user(self) -> None:
        user = self.create_user(is_superuser=False)
        assert not self.has_object_perm("GET", self.project, user=user)
        assert not self.has_object_perm("POST", self.project, user=user)
        assert not self.has_object_perm("PUT", self.project, user=user)
        assert not self.has_object_perm("DELETE", self.project, user=user)

    def test_superuser(self) -> None:
        user = self.create_user(is_superuser=True)
        assert self.has_object_perm("GET", self.project, user=user, is_superuser=True)
        assert self.has_object_perm("POST", self.project, user=user, is_superuser=True)
        assert self.has_object_perm("PUT", self.project, user=user, is_superuser=True)
        assert self.has_object_perm("DELETE", self.project, user=user, is_superuser=True)

    def test_member_without_team_membership(self) -> None:
        team = self.create_team(organization=self.organization)
        user = self.create_user(is_superuser=False)
        self.create_member(user=user, organization=self.organization, role="member", teams=[team])
        assert not self.has_object_perm("GET", self.project, user=user)
        assert not self.has_object_perm("POST", self.project, user=user)
        assert not self.has_object_perm("PUT", self.project, user=user)
        assert not self.has_object_perm("DELETE", self.project, user=user)

    def test_member_with_team_membership(self) -> None:
        user = self.create_user(is_superuser=False)
        self.create_member(
            user=user, organization=self.organization, role="member", teams=[self.team]
        )
        assert self.has_object_perm("GET", self.project, user=user)
        assert not self.has_object_perm("POST", self.project, user=user)
        assert not self.has_object_perm("PUT", self.project, user=user)
        assert not self.has_object_perm("DELETE", self.project, user=user)

    @with_feature("organizations:team-roles")
    def test_member_with_team_membership_and_team_role(self) -> None:
        team = self.create_team(organization=self.organization)
        project = self.create_project(organization=self.organization, teams=[team])
        user = self.create_user(is_superuser=False)
        member = self.create_member(user=user, organization=self.organization, role="member")
        self.create_team_membership(team, member, role="admin")
        assert self.has_object_perm("GET", project, user=user)
        assert self.has_object_perm("POST", project, user=user)
        assert self.has_object_perm("PUT", project, user=user)
        assert self.has_object_perm("DELETE", project, user=user)

    def test_admin_without_team_membership(self) -> None:
        team = self.create_team(organization=self.organization)
        user = self.create_user(is_superuser=False)
        self.create_member(user=user, organization=self.organization, role="admin", teams=[team])
        # if `allow_joinleave` is False, admins can't act on teams that
        # they don't have access to
        assert not self.has_object_perm("GET", self.project, user=user)
        assert not self.has_object_perm("POST", self.project, user=user)
        assert not self.has_object_perm("PUT", self.project, user=user)
        assert not self.has_object_perm("DELETE", self.project, user=user)

    def test_admin_with_team_membership(self) -> None:
        user = self.create_user(is_superuser=False)
        self.create_member(
            user=user, organization=self.organization, role="admin", teams=[self.team]
        )
        assert self.has_object_perm("POST", self.project, user=user)
        assert self.has_object_perm("POST", self.project, user=user)
        assert self.has_object_perm("PUT", self.project, user=user)
        assert self.has_object_perm("DELETE", self.project, user=user)

    def test_manager_without_team_membership(self) -> None:
        team = self.create_team(organization=self.organization)
        user = self.create_user(is_superuser=False)
        self.create_member(user=user, organization=self.organization, role="manager", teams=[team])
        assert self.has_object_perm("GET", self.project, user=user)
        assert self.has_object_perm("POST", self.project, user=user)
        assert self.has_object_perm("PUT", self.project, user=user)
        assert self.has_object_perm("DELETE", self.project, user=user)

    def test_manager_with_team_membership(self) -> None:
        user = self.create_user(is_superuser=False)
        self.create_member(
            user=user, organization=self.organization, role="manager", teams=[self.team]
        )
        assert self.has_object_perm("GET", self.project, user=user)
        assert self.has_object_perm("POST", self.project, user=user)
        assert self.has_object_perm("PUT", self.project, user=user)
        assert self.has_object_perm("DELETE", self.project, user=user)

    def test_manager_if_project_has_no_teams(self) -> None:
        project = self.create_project(organization=self.organization, teams=[])
        user = self.create_user(is_superuser=False)
        self.create_member(user=user, organization=self.organization, role="manager")
        assert self.has_object_perm("GET", project, user=user)
        assert self.has_object_perm("POST", project, user=user)
        assert self.has_object_perm("PUT", project, user=user)
        assert self.has_object_perm("DELETE", project, user=user)

    def test_owner_without_team_membership(self) -> None:
        team = self.create_team(organization=self.organization)
        user = self.create_user(is_superuser=False)
        self.create_member(user=user, organization=self.organization, role="owner", teams=[team])
        assert self.has_object_perm("GET", self.project, user=user)
        assert self.has_object_perm("POST", self.project, user=user)
        assert self.has_object_perm("PUT", self.project, user=user)
        assert self.has_object_perm("DELETE", self.project, user=user)

    def test_owner_with_team_membership(self) -> None:
        user = self.create_user(is_superuser=False)
        self.create_member(
            user=user, organization=self.organization, role="owner", teams=[self.team]
        )
        assert self.has_object_perm("GET", self.project, user=user)
        assert self.has_object_perm("POST", self.project, user=user)
        assert self.has_object_perm("PUT", self.project, user=user)
        assert self.has_object_perm("DELETE", self.project, user=user)

    def test_owner_if_project_has_no_teams(self) -> None:
        project = self.create_project(organization=self.organization, teams=[])
        user = self.create_user(is_superuser=False)
        self.create_member(user=user, organization=self.organization, role="owner")
        assert self.has_object_perm("GET", project, user=user)
        assert self.has_object_perm("POST", project, user=user)
        assert self.has_object_perm("PUT", project, user=user)
        assert self.has_object_perm("DELETE", project, user=user)

    def test_api_key_with_org_access(self) -> None:
        key = self.create_api_key(organization=self.organization, scope_list=["project:read"])
        assert self.has_object_perm("GET", self.project, auth=key)
        assert not self.has_object_perm("POST", self.project, auth=key)
        assert not self.has_object_perm("PUT", self.project, auth=key)
        assert not self.has_object_perm("DELETE", self.project, auth=key)

    def test_api_key_without_org_access(self) -> None:
        key = self.create_api_key(
            organization=self.create_organization(), scope_list=["project:read"]
        )
        assert not self.has_object_perm("GET", self.project, auth=key)
        assert not self.has_object_perm("POST", self.project, auth=key)
        assert not self.has_object_perm("PUT", self.project, auth=key)
        assert not self.has_object_perm("DELETE", self.project, auth=key)

    def test_api_key_without_access(self) -> None:
        key = self.create_api_key(organization=self.organization)
        assert not self.has_object_perm("GET", self.project, auth=key)
        assert not self.has_object_perm("POST", self.project, auth=key)
        assert not self.has_object_perm("PUT", self.project, auth=key)
        assert not self.has_object_perm("DELETE", self.project, auth=key)

    def test_api_key_with_wrong_access(self) -> None:
        key = self.create_api_key(organization=self.organization, scope_list=["team:read"])
        assert not self.has_object_perm("GET", self.project, auth=key)
        assert not self.has_object_perm("POST", self.project, auth=key)
        assert not self.has_object_perm("PUT", self.project, auth=key)
        assert not self.has_object_perm("DELETE", self.project, auth=key)

    def test_api_key_with_wrong_access_for_method(self) -> None:
        key = self.create_api_key(organization=self.organization, scope_list=["project:write"])
        assert self.has_object_perm("GET", self.project, auth=key)
        assert self.has_object_perm("POST", self.project, auth=key)
        assert self.has_object_perm("PUT", self.project, auth=key)
        assert not self.has_object_perm("DELETE", self.project, auth=key)


class ProjectAndStaffPermissionTest(ProjectPermissionBase):
    def setUp(self) -> None:
        super().setUp()
        self.permission_cls = ProjectAndStaffPermission

    def test_member_without_team_membership(self) -> None:
        user = self.create_user(is_superuser=False)
        self.create_member(user=user, organization=self.organization, role="member")
        # if `allow_joinleave` is True, members should be able to GET a project even if it has no teams
        assert self.has_object_perm("GET", self.project, user=user)
        assert not self.has_object_perm("POST", self.project, user=user)
        assert not self.has_object_perm("PUT", self.project, user=user)
        assert not self.has_object_perm("DELETE", self.project, user=user)

    def test_superuser(self) -> None:
        superuser = self.create_user(is_superuser=True)
        self.login_as(user=superuser, superuser=True)

        assert self.has_object_perm("GET", self.project, user=superuser, is_superuser=True)
        assert self.has_object_perm("POST", self.project, user=superuser, is_superuser=True)
        assert self.has_object_perm("PUT", self.project, user=superuser, is_superuser=True)
        assert self.has_object_perm("DELETE", self.project, user=superuser, is_superuser=True)

    def test_staff(self) -> None:
        staff_user = self.create_user(is_staff=True)
        self.login_as(user=staff_user, staff=True)

        assert self.has_object_perm("GET", self.project, user=staff_user, is_staff=True)
        assert self.has_object_perm("POST", self.project, user=staff_user, is_staff=True)
        assert self.has_object_perm("PUT", self.project, user=staff_user, is_staff=True)
        assert self.has_object_perm("DELETE", self.project, user=staff_user, is_staff=True)

    def test_staff_passes_2FA(self) -> None:
        staff_user = self.create_user(is_staff=True)
        self.login_as(user=staff_user, staff=True)
        request = self.make_request(user=serialize_rpc_user(staff_user), is_staff=True)
        drf_request = drf_request_from_request(request)
        permission = self.permission_cls()

        self.organization.flags.require_2fa = True
        self.organization.save()

        assert not permission.is_not_2fa_compliant(
            request=drf_request, organization=self.organization
        )
